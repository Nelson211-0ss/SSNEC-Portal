from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.models import Role
from apps.accounts.permissions import role_required
from apps.audit.services import record
from apps.candidates.models import Candidate
from apps.exams.models import ExamCentre, ExamSession, MalpracticeCase, Subject
from apps.schools.models import School


class ExamSessionForm(forms.ModelForm):
    class Meta:
        model = ExamSession
        fields = [
            "year",
            "level",
            "name",
            "registration_opens",
            "registration_closes",
            "late_registration_closes",
            "exam_starts",
            "exam_ends",
            "registration_fee",
            "late_registration_fee",
            "grading_scheme",
            "status",
        ]
        widgets = {
            field: forms.DateInput(attrs={"type": "date"})
            for field in [
                "registration_opens",
                "registration_closes",
                "late_registration_closes",
                "exam_starts",
                "exam_ends",
            ]
        }


@login_required
def session_list(request):
    sessions = ExamSession.objects.annotate(candidate_count=Count("candidates")).order_by("-year")
    return render(request, "exams/session_list.html", {"sessions": sessions})


@login_required
def session_detail(request, pk):
    session = get_object_or_404(
        ExamSession.objects.select_related("grading_scheme"), pk=pk
    )
    candidates = request.user.scope_candidates(Candidate.objects.filter(session=session))
    return render(
        request,
        "exams/session_detail.html",
        {
            "session": session,
            "centres": session.centres.select_related("school").annotate(
                allocated=Count("allocated_candidates")
            ),
            "candidate_count": candidates.count(),
            "registration_state": session.registration_state(),
            "subjects": Subject.objects.filter(level=session.level, is_active=True),
        },
    )


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN, Role.EXAMS_OFFICER)
def session_create(request):
    form = ExamSessionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        session = form.save()
        record("create", target=session, note="Examination session created")
        messages.success(request, f"{session} created.")
        return redirect("exams:session_detail", pk=session.pk)
    return render(request, "exams/session_form.html", {"form": form})


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN, Role.EXAMS_OFFICER)
def session_edit(request, pk):
    session = get_object_or_404(ExamSession, pk=pk)
    form = ExamSessionForm(request.POST or None, instance=session)
    if request.method == "POST" and form.is_valid():
        form.save()
        record("update", target=session, note="Examination session updated")
        messages.success(request, "Session updated.")
        return redirect("exams:session_detail", pk=session.pk)
    return render(request, "exams/session_form.html", {"form": form, "session": session})


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN, Role.EXAMS_OFFICER)
def centre_manage(request, pk):
    """Designate schools as centres and allocate candidates to seats."""
    session = get_object_or_404(ExamSession, pk=pk)

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_centre":
            school = get_object_or_404(School, pk=request.POST.get("school"))
            capacity = int(request.POST.get("capacity") or school.centre_capacity or 0)
            centre, created = ExamCentre.objects.get_or_create(
                session=session, school=school, defaults={"capacity": capacity}
            )
            if created:
                record("create", target=centre, note="Examination centre designated")
                messages.success(request, f"{school.name} designated as a centre.")
            else:
                messages.info(request, f"{school.name} is already a centre for this session.")
        elif action == "allocate":
            allocated = _allocate_candidates(session)
            messages.success(request, f"{allocated} candidates allocated to centres.")

    centres = session.centres.select_related("school").annotate(
        allocated=Count("allocated_candidates")
    )
    unallocated = request.user.scope_candidates(
        Candidate.objects.filter(session=session, centre__isnull=True, status=Candidate.Status.REGISTERED)
    ).count()

    return render(
        request,
        "exams/centre_manage.html",
        {
            "session": session,
            "centres": centres,
            "unallocated": unallocated,
            "eligible_schools": School.objects.filter(
                status=School.Status.APPROVED, is_exam_centre=True
            ).order_by("name"),
        },
    )


def _allocate_candidates(session) -> int:
    """Seat unallocated candidates, preferring their own school's centre.

    Overflow goes to the nearest centre with room in the same county, which is
    what centres do in practice when a school's hall cannot hold its entry.
    """
    centres = list(session.centres.select_related("school__county"))
    if not centres:
        return 0

    by_school = {c.school_id: c for c in centres}
    allocated = 0

    pending = Candidate.objects.filter(
        session=session, centre__isnull=True, status=Candidate.Status.REGISTERED
    ).select_related("school")

    for candidate in pending:
        centre = by_school.get(candidate.school_id)
        if centre is None or centre.seats_remaining <= 0:
            centre = next(
                (
                    c
                    for c in centres
                    if c.school.county_id == candidate.school.county_id and c.seats_remaining > 0
                ),
                None,
            )
        if centre is None:
            centre = next((c for c in centres if c.seats_remaining > 0), None)
        if centre is None:
            break
        candidate.centre = centre
        candidate.save(update_fields=["centre"])
        allocated += 1

    return allocated


@login_required
def attendance_register(request, pk):
    """Printable attendance register for a centre."""
    centre = get_object_or_404(ExamCentre.objects.select_related("session", "school"), pk=pk)
    candidates = request.user.scope_candidates(
        centre.allocated_candidates.filter(status=Candidate.Status.REGISTERED)
    ).order_by("candidate_number")
    return render(
        request,
        "exams/attendance_register.html",
        {"centre": centre, "candidates": candidates},
    )


@login_required
def candidate_slips(request, pk):
    """Printable examination slips for every candidate at a centre."""
    centre = get_object_or_404(ExamCentre.objects.select_related("session", "school"), pk=pk)
    candidates = (
        request.user.scope_candidates(centre.allocated_candidates.all())
        .prefetch_related("subject_entries__subject")
        .order_by("candidate_number")
    )
    return render(request, "exams/candidate_slips.html", {"centre": centre, "candidates": candidates})


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN, Role.EXAMS_OFFICER)
def malpractice_list(request):
    cases = MalpracticeCase.objects.select_related("candidate", "centre", "session")
    return render(request, "exams/malpractice_list.html", {"cases": cases})
