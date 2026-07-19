"""Unauthenticated views: the public result checker and certificate verification.

These are the portal's most exposed surface. The result checker is a natural
target for enumeration — candidate numbers are sequential by design — so it is
rate limited per IP, gives identical responses for wrong number and wrong PIN,
and never lists candidates.
"""

import time

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.db.models import Count, Q
from django.shortcuts import render

from apps.audit.services import client_ip, record
from apps.exams.models import ExamSession
from apps.results.models import CandidateResult
from apps.schools.models import School


def _rate_limited(request) -> bool:
    """Sliding-window limit on result-check attempts from one address."""
    ip = client_ip(request) or "unknown"
    key = f"result-check:{ip}"
    window = settings.RESULT_CHECK_RATE_WINDOW_SECONDS
    now = time.time()

    attempts = [t for t in cache.get(key, []) if now - t < window]
    if len(attempts) >= settings.RESULT_CHECK_RATE_LIMIT:
        return True
    attempts.append(now)
    cache.set(key, attempts, window)
    return False


def home(request):
    published = ExamSession.objects.filter(
        status=ExamSession.Status.RESULTS_PUBLISHED
    ).order_by("-year")[:4]
    stats = {
        "schools": School.objects.filter(status=School.Status.APPROVED).count(),
        "sessions": ExamSession.objects.count(),
        "results_published": CandidateResult.objects.filter(
            status=CandidateResult.Status.PUBLISHED
        ).count(),
    }
    return render(request, "public/home.html", {"published_sessions": published, "stats": stats})


def check_result(request):
    """Look up a single result by candidate number plus PIN."""
    result = None
    subject_results = []

    if request.method == "POST":
        number = request.POST.get("candidate_number", "").strip().upper()
        pin = request.POST.get("pin", "").strip()

        if _rate_limited(request):
            messages.error(
                request, "Too many attempts from this connection. Please wait a few minutes."
            )
        elif not number or not pin:
            messages.error(request, "Enter both your candidate number and your PIN.")
        else:
            candidate_result = (
                CandidateResult.objects.filter(
                    candidate__candidate_number=number,
                    status=CandidateResult.Status.PUBLISHED,
                )
                .select_related("candidate", "candidate__school", "candidate__session")
                .first()
            )
            # Identical failure message either way, so a valid candidate number
            # cannot be distinguished from an invalid one.
            if candidate_result and candidate_result.check_pin(pin):
                result = candidate_result
                subject_results = result.candidate.subject_results.select_related("subject").filter(
                    is_cancelled=False
                )
                record(
                    "view_sensitive",
                    target=result,
                    note="Public result check",
                    request=request,
                )
            else:
                record(
                    "login_failed",
                    note=f"Failed public result check for '{number}'",
                    request=request,
                )
                messages.error(request, "That candidate number and PIN combination was not found.")

    return render(
        request,
        "public/check_result.html",
        {"result": result, "subject_results": subject_results},
    )


def verify_certificate(request, code=None):
    """Confirm a printed certificate against the code in its QR panel.

    Deliberately shows only what is needed to confirm authenticity: name,
    school, session and outcome. No marks, no contact details.
    """
    code = (code or request.GET.get("code", "")).strip().upper()
    result = None
    checked = bool(code)

    if code:
        if _rate_limited(request):
            messages.error(request, "Too many verification attempts. Please wait a few minutes.")
            checked = False
        else:
            result = (
                CandidateResult.objects.filter(
                    verification_code=code, status=CandidateResult.Status.PUBLISHED
                )
                .select_related("candidate", "candidate__school", "candidate__session")
                .first()
            )
            record(
                "view_sensitive",
                target=result,
                note=f"Certificate verification: {code} ({'valid' if result else 'not found'})",
                request=request,
            )

    return render(
        request,
        "public/verify.html",
        {"result": result, "code": code, "checked": checked},
    )


def national_statistics(request):
    """Aggregate published figures, safe to show without authentication."""
    sessions = ExamSession.objects.filter(
        status=ExamSession.Status.RESULTS_PUBLISHED
    ).order_by("-year")

    rows = []
    for session in sessions:
        stats = session.candidates.filter(
            result__status=CandidateResult.Status.PUBLISHED
        ).aggregate(
            entered=Count("id"),
            passed=Count("id", filter=Q(result__is_pass=True)),
            female=Count("id", filter=Q(sex="F")),
        )
        entered = stats["entered"] or 0
        rows.append(
            {
                "session": session,
                "entered": entered,
                "passed": stats["passed"] or 0,
                "female": stats["female"] or 0,
                "pass_rate": round(100 * (stats["passed"] or 0) / entered, 1) if entered else 0,
            }
        )

    return render(request, "public/statistics.html", {"rows": rows})
