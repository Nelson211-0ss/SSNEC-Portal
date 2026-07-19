from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.models import Role
from apps.accounts.permissions import role_required
from apps.audit.services import record
from apps.candidates.models import Candidate
from apps.exams.models import ExamSession
from apps.geography.models import State
from apps.guidance.services import recommend_programmes, recommend_scholarships
from apps.results.models import CandidateResult, ResultBatch, SubjectResult
from apps.results.services import (
    ApprovalError,
    approve_batch,
    commit_marks_upload,
    parse_marks_workbook,
    publish_batch,
    reject_batch,
    submit_batch,
)


class MarksUploadForm(forms.Form):
    session = forms.ModelChoiceField(queryset=ExamSession.objects.none())
    workbook = forms.FileField(label="Marks workbook (.xlsx)")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["session"].queryset = ExamSession.objects.exclude(
            status=ExamSession.Status.ARCHIVED
        ).order_by("-year")

    def clean_workbook(self):
        workbook = self.cleaned_data["workbook"]
        if not workbook.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("Upload an .xlsx workbook.")
        return workbook


@role_required(Role.SUPER_ADMIN, Role.EXAMS_OFFICER, Role.RESULTS_APPROVER, Role.MINISTRY_ADMIN)
def batch_list(request):
    batches = ResultBatch.objects.select_related("session", "uploaded_by", "approved_by")
    status = request.GET.get("status", "").strip()
    if status:
        batches = batches.filter(status=status)
    page = Paginator(batches, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "results/batch_list.html",
        {"page_obj": page, "status": status, "statuses": ResultBatch.Status.choices},
    )


@role_required(Role.SUPER_ADMIN, Role.EXAMS_OFFICER)
def marks_upload(request):
    form = MarksUploadForm(request.POST or None, request.FILES or None)
    report = None

    if request.method == "POST" and form.is_valid():
        session = form.cleaned_data["session"]
        upload = form.cleaned_data["workbook"]
        if session.grading_scheme is None:
            messages.error(
                request,
                f"{session.short_label} has no grading scheme attached. Attach one before uploading marks.",
            )
        else:
            report = parse_marks_workbook(upload, session)
            if report.is_valid and request.POST.get("confirm") == "yes":
                batch = commit_marks_upload(report, session, request.user, upload.name)
                messages.success(
                    request,
                    f"{report.saved} marks staged as {batch.reference}. "
                    "They remain invisible to candidates until approved and published.",
                )
                return redirect("results:batch_detail", pk=batch.pk)

    return render(request, "results/marks_upload.html", {"form": form, "report": report})


@role_required(Role.SUPER_ADMIN, Role.EXAMS_OFFICER, Role.RESULTS_APPROVER, Role.MINISTRY_ADMIN)
def batch_detail(request, pk):
    batch = get_object_or_404(
        ResultBatch.objects.select_related("session", "uploaded_by", "approved_by"), pk=pk
    )
    rows = batch.subject_results.select_related("candidate", "subject").order_by(
        "candidate__candidate_number"
    )
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    return render(
        request,
        "results/batch_detail.html",
        {
            "batch": batch,
            "page_obj": page,
            "can_approve": request.user.can_approve_results,
            "is_own_upload": batch.uploaded_by_id == request.user.pk,
            "integrity_ok": batch.verify_integrity() if batch.content_hash else None,
        },
    )


@role_required(Role.SUPER_ADMIN, Role.EXAMS_OFFICER)
def batch_submit(request, pk):
    batch = get_object_or_404(ResultBatch, pk=pk)
    if request.method == "POST" and batch.is_editable:
        submit_batch(batch, request.user)
        messages.success(request, f"{batch.reference} submitted for approval.")
    return redirect("results:batch_detail", pk=pk)


@role_required(Role.SUPER_ADMIN, Role.RESULTS_APPROVER, Role.MINISTRY_ADMIN)
def batch_approve(request, pk):
    batch = get_object_or_404(ResultBatch, pk=pk)
    if request.method == "POST":
        try:
            approve_batch(batch, request.user)
            messages.success(request, f"{batch.reference} approved and ready for publication.")
        except ApprovalError as exc:
            messages.error(request, str(exc))
    return redirect("results:batch_detail", pk=pk)


@role_required(Role.SUPER_ADMIN, Role.RESULTS_APPROVER, Role.MINISTRY_ADMIN)
def batch_reject(request, pk):
    batch = get_object_or_404(ResultBatch, pk=pk)
    if request.method == "POST":
        note = request.POST.get("note", "").strip()
        if not note:
            messages.error(request, "A reason is required when rejecting a batch.")
        else:
            reject_batch(batch, request.user, note)
            messages.success(request, f"{batch.reference} returned to the uploading officer.")
    return redirect("results:batch_detail", pk=pk)


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN)
def batch_publish(request, pk):
    batch = get_object_or_404(ResultBatch, pk=pk)
    if request.method == "POST":
        if request.POST.get("confirm") != batch.reference:
            messages.error(
                request, "Type the batch reference exactly to confirm publication."
            )
        else:
            try:
                count = publish_batch(batch, request.user)
                messages.success(
                    request, f"Published. {count} candidate results are now available."
                )
            except ApprovalError as exc:
                messages.error(request, str(exc))
    return redirect("results:batch_detail", pk=pk)


@login_required
def candidate_result(request, pk):
    """Internal view of a candidate's outcome, with progression guidance."""
    candidate = get_object_or_404(
        request.user.scope_candidates(Candidate.objects.select_related("session", "school")), pk=pk
    )
    result = getattr(candidate, "result", None)
    eligible, near_misses = ([], [])
    scholarships = []
    if result:
        record("view_sensitive", target=result, note="Result viewed")
        eligible, near_misses = recommend_programmes(result)
        scholarships = recommend_scholarships(result)

    return render(
        request,
        "results/candidate_result.html",
        {
            "candidate": candidate,
            "result": result,
            "subject_results": candidate.subject_results.select_related("subject"),
            "eligible": eligible,
            "near_misses": near_misses,
            "scholarships": scholarships,
        },
    )


@login_required
def reissue_pin(request, pk):
    """Generate a fresh result-checking PIN and show it once.

    PINs are stored hashed, so a lost PIN cannot be looked up — it can only be
    replaced. Issuing a new one invalidates the old, which is the behaviour you
    want if a PIN has been shared or intercepted.
    """
    candidate = get_object_or_404(request.user.scope_candidates(Candidate.objects.all()), pk=pk)
    result = getattr(candidate, "result", None)

    if request.method == "POST":
        if result is None:
            messages.error(request, "This candidate has no result yet.")
        else:
            pin = result.issue_pin()
            record(
                "update",
                target=result,
                note="Result PIN reissued (any previous PIN is now invalid)",
            )
            messages.success(
                request,
                f"New PIN for {candidate.candidate_number}: {pin} — write it down now. "
                "It is stored hashed and cannot be shown again. Any previous PIN no longer works.",
            )
    return redirect("results:candidate_result", pk=candidate.pk)


@login_required
def analytics(request):
    """Performance analytics, scoped to what the user is permitted to see."""
    session_id = request.GET.get("session")
    sessions = ExamSession.objects.order_by("-year")
    session = (
        sessions.filter(pk=session_id).first() if session_id else sessions.filter(
            status=ExamSession.Status.RESULTS_PUBLISHED
        ).first()
    )

    context = {"sessions": sessions, "session": session}
    if session is None:
        return render(request, "results/analytics.html", context)

    candidates = request.user.scope_candidates(
        Candidate.objects.filter(session=session, result__status=CandidateResult.Status.PUBLISHED)
    )

    totals = candidates.aggregate(
        entered=Count("id"),
        passed=Count("id", filter=Q(result__is_pass=True)),
        female=Count("id", filter=Q(sex="F")),
        female_passed=Count("id", filter=Q(sex="F", result__is_pass=True)),
        average=Avg("result__average_mark"),
    )
    entered = totals["entered"] or 0
    context.update(
        {
            "totals": totals,
            "pass_rate": round(100 * (totals["passed"] or 0) / entered, 1) if entered else 0,
            "female_pass_rate": (
                round(100 * (totals["female_passed"] or 0) / totals["female"], 1)
                if totals["female"]
                else 0
            ),
        }
    )

    by_state = (
        State.objects.filter(counties__schools__candidates__in=candidates)
        .annotate(
            entered=Count("counties__schools__candidates", distinct=True),
            passed=Count(
                "counties__schools__candidates",
                filter=Q(counties__schools__candidates__result__is_pass=True),
                distinct=True,
            ),
        )
        .order_by("name")
    )
    context["by_state"] = [
        {
            "name": state.name,
            "entered": state.entered,
            "passed": state.passed,
            "rate": round(100 * state.passed / state.entered, 1) if state.entered else 0,
        }
        for state in by_state
    ]

    context["by_subject"] = (
        SubjectResult.objects.filter(candidate__in=candidates, is_cancelled=False)
        .values("subject__code", "subject__name")
        .annotate(
            sat=Count("id"),
            passed=Count("id", filter=Q(is_pass=True)),
            average=Avg("raw_mark"),
        )
        .order_by("subject__code")
    )

    context["top_schools"] = (
        candidates.values("school__name", "school__code")
        .annotate(
            entered=Count("id"),
            passed=Count("id", filter=Q(result__is_pass=True)),
            average=Avg("result__average_mark"),
        )
        .filter(entered__gte=5)
        .order_by("-average")[:10]
    )

    context["top_candidates"] = (
        candidates.select_related("school", "result")
        .filter(result__is_pass=True)
        .order_by("result__total_points", "-result__average_mark")[:10]
    )

    # Schools where fewer than half the candidates passed — the intervention list.
    context["flagged_schools"] = [
        row
        for row in candidates.values("school__name", "school__code")
        .annotate(entered=Count("id"), passed=Count("id", filter=Q(result__is_pass=True)))
        .filter(entered__gte=5)
        if row["passed"] / row["entered"] < 0.5
    ]

    return render(request, "results/analytics.html", context)
