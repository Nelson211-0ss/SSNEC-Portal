import io

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.models import Role
from apps.accounts.permissions import role_required
from apps.audit.services import record
from apps.candidates.models import AmendmentRequest, Candidate
from apps.candidates.services import (
    UPLOAD_COLUMNS,
    commit_registration_upload,
    parse_registration_workbook,
    register_single_candidate,
)
from apps.exams.models import ExamSession, Subject
from apps.schools.models import School

UPLOAD_SESSION_KEY = "pending_upload"


class CandidateForm(forms.ModelForm):
    subjects = forms.ModelMultipleChoiceField(
        queryset=Subject.objects.none(),
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Candidate
        fields = [
            "first_name",
            "middle_name",
            "last_name",
            "sex",
            "date_of_birth",
            "stream",
            "guardian_name",
            "guardian_phone",
            "photo",
            "has_special_needs",
            "special_needs_detail",
        ]
        widgets = {"date_of_birth": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, session=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.session = session
        if session:
            self.fields["subjects"].queryset = Subject.objects.filter(
                level=session.level, is_active=True
            )


class BulkUploadForm(forms.Form):
    session = forms.ModelChoiceField(queryset=ExamSession.objects.none())
    workbook = forms.FileField(
        label="Registration workbook (.xlsx)",
        help_text="Download the template below, complete it offline, then upload it here.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["session"].queryset = ExamSession.objects.filter(
            status__in=[ExamSession.Status.PLANNED, ExamSession.Status.REGISTRATION_OPEN]
        )

    def clean_workbook(self):
        workbook = self.cleaned_data["workbook"]
        if not workbook.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("Upload an .xlsx workbook produced from the template.")
        return workbook


def _school_for(request):
    """The school the current user is registering on behalf of."""
    if request.user.is_school_user:
        return request.user.school
    school_id = request.GET.get("school") or request.POST.get("school")
    if not school_id:
        return None
    return get_object_or_404(request.user.scope_schools(School.objects.all()), pk=school_id)


@login_required
def candidate_list(request):
    candidates = request.user.scope_candidates(
        Candidate.objects.select_related("school", "session", "school__county")
    )

    query = request.GET.get("q", "").strip()
    session_id = request.GET.get("session", "").strip()
    status = request.GET.get("status", "").strip()

    if query:
        candidates = candidates.filter(
            Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(candidate_number__icontains=query)
        )
    if session_id:
        candidates = candidates.filter(session_id=session_id)
    if status:
        candidates = candidates.filter(status=status)

    page = Paginator(candidates.order_by("candidate_number"), 30).get_page(request.GET.get("page"))
    context = {
        "page_obj": page,
        "query": query,
        "session_id": session_id,
        "status": status,
        "sessions": ExamSession.objects.order_by("-year"),
        "statuses": Candidate.Status.choices,
    }
    if request.headers.get("HX-Request"):
        return render(request, "candidates/_candidate_rows.html", context)
    return render(request, "candidates/candidate_list.html", context)


@login_required
def candidate_detail(request, pk):
    candidate = get_object_or_404(
        request.user.scope_candidates(
            Candidate.objects.select_related("school", "session", "centre")
        ),
        pk=pk,
    )
    record("view_sensitive", target=candidate, note="Candidate record opened")
    return render(
        request,
        "candidates/candidate_detail.html",
        {
            "candidate": candidate,
            "entries": candidate.subject_entries.select_related("subject"),
            "results": candidate.subject_results.select_related("subject"),
            "amendments": candidate.amendment_requests.all(),
        },
    )


@login_required
def candidate_register(request):
    school = _school_for(request)
    if school is None:
        raise Http404("No school selected.")
    if not school.is_approved:
        messages.error(request, "This school is not approved to register candidates.")
        return redirect("schools:detail", pk=school.pk)

    session_id = request.GET.get("session") or request.POST.get("session")
    session = get_object_or_404(ExamSession, pk=session_id) if session_id else None
    open_sessions = [s for s in ExamSession.objects.all() if s.accepts_registrations]

    if session is None:
        return render(
            request,
            "candidates/register_choose_session.html",
            {"school": school, "sessions": open_sessions},
        )
    if not session.accepts_registrations:
        messages.error(request, f"Registration for {session.short_label} is closed.")
        return redirect("candidates:list")
    if not school.offers_level(session.level):
        messages.error(request, f"{school.name} does not offer the {session.get_level_display()}.")
        return redirect("candidates:list")

    form = CandidateForm(request.POST or None, request.FILES or None, session=session)
    if request.method == "POST" and form.is_valid():
        data = {k: v for k, v in form.cleaned_data.items() if k != "subjects"}
        candidate = register_single_candidate(
            session=session,
            school=school,
            user=request.user,
            data=data,
            subject_codes=[s.code for s in form.cleaned_data["subjects"]],
        )
        messages.success(request, f"{candidate.full_name} registered as {candidate.candidate_number}.")
        return redirect("candidates:detail", pk=candidate.pk)

    return render(
        request,
        "candidates/candidate_form.html",
        {"form": form, "school": school, "session": session},
    )


@login_required
def registration_template(request):
    """Generate the offline workbook schools fill in before uploading."""
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Candidates"
    sheet.append(UPLOAD_COLUMNS)
    sheet.append(
        [
            "Nyakuoth",
            "Deng",
            "Majok",
            "F",
            "2009-04-17",
            "science",
            "Deng Majok",
            "+211900000000",
            "",
            "ENG,MAT,BIO,CHE,PHY",
        ]
    )
    for column, width in zip("ABCDEFGHIJ", [16, 16, 16, 6, 16, 12, 22, 18, 24, 34]):
        sheet.column_dimensions[column].width = width

    notes = workbook.create_sheet("Instructions")
    for line in [
        ["Complete the Candidates sheet, one row per candidate."],
        ["sex: M or F."],
        ["date_of_birth: YYYY-MM-DD."],
        ["stream: general for primary; science or arts for secondary."],
        ["subjects: comma-separated subject codes, e.g. ENG,MAT,BIO."],
        ["special_needs: leave blank unless an accommodation is required."],
        ["The file is validated in full before anything is saved."],
    ]:
        notes.append(line)
    notes.column_dimensions["A"].width = 80

    buffer = io.BytesIO()
    workbook.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="ssnec-registration-template.xlsx"'
    return response


@login_required
def bulk_upload(request):
    school = _school_for(request)
    if school is None:
        raise Http404("No school selected.")

    form = BulkUploadForm(request.POST or None, request.FILES or None)
    report = None

    if request.method == "POST" and form.is_valid():
        session = form.cleaned_data["session"]
        upload = form.cleaned_data["workbook"]

        if not session.accepts_registrations:
            messages.error(request, f"Registration for {session.short_label} is closed.")
        elif not school.offers_level(session.level):
            messages.error(request, f"{school.name} does not offer this examination level.")
        else:
            report = parse_registration_workbook(upload, session, school)
            if report.is_valid and request.POST.get("confirm") == "yes":
                commit_registration_upload(report, session, school, request.user, upload.name)
                messages.success(
                    request, f"{report.created} candidates registered for {session.short_label}."
                )
                return redirect("candidates:list")

    return render(
        request,
        "candidates/bulk_upload.html",
        {"form": form, "report": report, "school": school, "columns": UPLOAD_COLUMNS},
    )


@login_required
def amendment_request(request, pk):
    candidate = get_object_or_404(request.user.scope_candidates(Candidate.objects.all()), pk=pk)
    if request.method == "POST":
        field_name = request.POST.get("field_name", "")
        requested = request.POST.get("requested_value", "").strip()
        reason = request.POST.get("reason", "").strip()
        valid_fields = {f for f, _ in AmendmentRequest.AMENDABLE_FIELDS}
        if field_name not in valid_fields:
            messages.error(request, "That field cannot be amended.")
        elif not requested or not reason:
            messages.error(request, "Both the new value and a reason are required.")
        else:
            amendment = AmendmentRequest.objects.create(
                candidate=candidate,
                field_name=field_name,
                current_value=str(getattr(candidate, field_name)),
                requested_value=requested,
                reason=reason,
                requested_by=request.user,
            )
            record("create", target=amendment, note="Amendment requested")
            messages.success(request, "Amendment submitted for ministry review.")
    return redirect("candidates:detail", pk=candidate.pk)


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN, Role.EXAMS_OFFICER)
def amendment_queue(request):
    pending = AmendmentRequest.objects.filter(
        status=AmendmentRequest.Status.PENDING
    ).select_related("candidate", "candidate__school")
    return render(request, "candidates/amendment_queue.html", {"amendments": pending})


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN, Role.EXAMS_OFFICER)
def amendment_review(request, pk):
    from django.utils import timezone

    amendment = get_object_or_404(AmendmentRequest, pk=pk, status=AmendmentRequest.Status.PENDING)
    if request.method == "POST":
        decision = request.POST.get("decision")
        note = request.POST.get("review_note", "").strip()
        if decision == "approve":
            candidate = amendment.candidate
            before = str(getattr(candidate, amendment.field_name))
            setattr(candidate, amendment.field_name, amendment.requested_value)
            candidate.save(update_fields=[amendment.field_name])
            amendment.status = AmendmentRequest.Status.APPROVED
            record(
                "approve",
                target=candidate,
                note=f"Amendment applied to {amendment.field_name}",
                changes={amendment.field_name: {"from": before, "to": amendment.requested_value}},
            )
            messages.success(request, "Amendment applied.")
        else:
            amendment.status = AmendmentRequest.Status.REJECTED
            record("reject", target=amendment, note=note)
            messages.success(request, "Amendment rejected.")
        amendment.reviewed_by = request.user
        amendment.reviewed_at = timezone.now()
        amendment.review_note = note
        amendment.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_note"])
    return redirect("candidates:amendment_queue")
