"""Cross-cutting views: the role-aware dashboard and the audit log browser."""

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import render

from apps.accounts.models import Role
from apps.accounts.permissions import role_required
from apps.audit.models import AuditLog
from apps.candidates.models import AmendmentRequest, Candidate
from apps.exams.models import ExamSession
from apps.results.models import ResultBatch
from apps.schools.models import School


@login_required
def dashboard(request):
    """One dashboard, different figures depending on the viewer's authority."""
    user = request.user
    schools = user.scope_schools(School.objects.all())
    candidates = user.scope_candidates(Candidate.objects.all())

    open_sessions = [s for s in ExamSession.objects.order_by("-year")[:6] if s.accepts_registrations]

    context = {
        "school_count": schools.count(),
        "candidate_count": candidates.filter(status=Candidate.Status.REGISTERED).count(),
        "open_sessions": open_sessions,
        "recent_candidates": candidates.select_related("school", "session").order_by("-created_at")[:8],
        "my_activity": user.audit_entries.all()[:8],
    }

    if user.can_manage_schools:
        context["pending_schools"] = schools.filter(status=School.Status.PENDING).count()
        context["pending_amendments"] = AmendmentRequest.objects.filter(
            status=AmendmentRequest.Status.PENDING
        ).count()

    if user.can_upload_results or user.can_approve_results:
        context["batches_awaiting"] = ResultBatch.objects.filter(
            status=ResultBatch.Status.SUBMITTED
        ).count()
        context["batches_approved"] = ResultBatch.objects.filter(
            status=ResultBatch.Status.APPROVED
        ).count()

    if user.is_national:
        context["registration_by_session"] = (
            ExamSession.objects.annotate(
                registered=Count("candidates", filter=Q(candidates__status=Candidate.Status.REGISTERED))
            )
            .order_by("-year")[:5]
        )

    return render(request, "dashboard.html", context)


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN)
def audit_log(request):
    entries = AuditLog.objects.select_related("actor")

    action = request.GET.get("action", "").strip()
    query = request.GET.get("q", "").strip()
    if action:
        entries = entries.filter(action=action)
    if query:
        entries = entries.filter(
            Q(actor_label__icontains=query)
            | Q(target_label__icontains=query)
            | Q(note__icontains=query)
        )

    page = Paginator(entries, 50).get_page(request.GET.get("page"))
    return render(
        request,
        "audit_log.html",
        {"page_obj": page, "action": action, "query": query, "actions": AuditLog.Action.choices},
    )
