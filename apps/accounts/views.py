from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.crypto import get_random_string

from apps.accounts.forms import PortalLoginForm, UserForm
from apps.accounts.models import Role, User
from apps.accounts.permissions import role_required
from apps.audit.services import client_ip, record


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    form = PortalLoginForm(request, data=request.POST or None)
    if request.method == "POST":
        username = request.POST.get("username", "")
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is None:
            record("login_failed", note=f"Failed sign-in for '{username}'", request=request)
            messages.error(request, "Those credentials were not recognised.")
        elif not user.is_active:
            messages.error(request, "This account has been deactivated. Contact the Council.")
        else:
            _complete_login(request, user)
            return redirect("dashboard")

    return render(request, "accounts/login.html", {"form": form})


def _complete_login(request, user):
    login(request, user)
    user.last_login_ip = client_ip(request)
    user.save(update_fields=["last_login_ip"])
    record("login", target=user, actor=user, request=request)


@login_required
def logout_view(request):
    if request.method == "POST":
        record("logout", target=request.user, actor=request.user, request=request)
        logout(request)
        messages.success(request, "You have been signed out.")
    return redirect("public:home")


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN)
def user_list(request):
    users = User.objects.select_related("school", "county", "state").order_by("role", "username")
    query = request.GET.get("q", "").strip()
    if query:
        users = users.filter(username__icontains=query)
    return render(request, "accounts/user_list.html", {"users": users, "query": query})


@role_required(Role.SUPER_ADMIN, Role.MINISTRY_ADMIN)
def user_create(request):
    form = UserForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        # A one-time password is set and must be changed at first sign-in.
        temporary = get_random_string(
            14, "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
        )
        user.set_password(temporary)
        user.must_change_password = True
        user.save()
        record("create", target=user, note=f"Account created with role {user.get_role_display()}")
        messages.success(
            request,
            f"Account created. Temporary password for {user.username}: {temporary} "
            "— share it over a trusted channel; it must be changed at first sign-in.",
        )
        return redirect("accounts:user_list")
    return render(request, "accounts/user_form.html", {"form": form})


@login_required
def profile_view(request):
    entries = request.user.audit_entries.all()[:25]
    return render(
        request, "accounts/profile.html", {"entries": entries, "now": timezone.now()}
    )
