from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.models import Role
from apps.accounts.permissions import role_required
from apps.audit.services import record
from apps.schools.models import School


class SchoolForm(forms.ModelForm):
    class Meta:
        model = School
        fields = [
            "code",
            "name",
            "level",
            "ownership",
            "county",
            "payam",
            "address",
            "head_teacher",
            "contact_phone",
            "contact_email",
            "is_exam_centre",
            "centre_code",
            "centre_capacity",
        ]


@login_required
def school_list(request):
    schools = request.user.scope_schools(
        School.objects.select_related("county", "county__state").annotate(
            candidate_count=Count("candidates", distinct=True)
        )
    )

    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    if query:
        schools = schools.filter(Q(name__icontains=query) | Q(code__icontains=query))
    if status:
        schools = schools.filter(status=status)

    page = Paginator(schools.order_by("name"), 25).get_page(request.GET.get("page"))
    context = {
        "page_obj": page,
        "query": query,
        "status": status,
        "statuses": School.Status.choices,
        "pending_count": request.user.scope_schools(School.objects.all())
        .filter(status=School.Status.PENDING)
        .count(),
    }
    if request.headers.get("HX-Request"):
        return render(request, "schools/_school_rows.html", context)
    return render(request, "schools/school_list.html", context)


@login_required
def school_detail(request, pk):
    school = get_object_or_404(request.user.scope_schools(School.objects.select_related("county")), pk=pk)
    candidates = school.candidates.select_related("session").order_by("-session__year")[:20]
    return render(
        request,
        "schools/school_detail.html",
        {"school": school, "candidates": candidates},
    )


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN)
def school_create(request):
    form = SchoolForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        school = form.save()
        record("create", target=school, note="School registered")
        messages.success(request, f"{school.name} registered and awaiting approval.")
        return redirect("schools:detail", pk=school.pk)
    return render(request, "schools/school_form.html", {"form": form})


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN)
def school_approve(request, pk):
    school = get_object_or_404(School, pk=pk)
    if request.method == "POST":
        school.approve(request.user)
        record("approve", target=school, note="School approved for candidate registration")
        messages.success(request, f"{school.name} approved.")
    return redirect("schools:detail", pk=school.pk)


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN)
def school_suspend(request, pk):
    school = get_object_or_404(School, pk=pk)
    if request.method == "POST":
        reason = request.POST.get("reason", "").strip()
        if not reason:
            messages.error(request, "A reason is required when suspending a school.")
        else:
            school.suspend(reason)
            record("update", target=school, note=f"School suspended: {reason}")
            messages.success(request, f"{school.name} suspended.")
    return redirect("schools:detail", pk=school.pk)
