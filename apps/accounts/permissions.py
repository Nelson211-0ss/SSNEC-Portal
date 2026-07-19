"""Authorisation helpers.

Role checks gate whole views; object scoping (see `User.scope_*`) gates rows.
Both are needed — a role check alone still lets a school administrator open
another school's candidate by changing the identifier in the URL.
"""

from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

from apps.accounts.models import Role


def role_required(*roles):
    """Restrict a view to the given roles."""
    allowed = {getattr(r, "value", r) for r in roles}

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if request.user.role not in allowed and request.user.role != Role.SUPER_ADMIN:
                raise PermissionDenied("Your role does not permit this action.")
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def get_scoped_or_404(queryset, user, scope_method="scope_candidates", **lookup):
    """Fetch an object only if it falls inside the user's authority.

    Returns 404 rather than 403 for out-of-scope rows so that identifiers
    cannot be probed for existence.
    """
    from django.http import Http404

    scoped = getattr(user, scope_method)(queryset)
    try:
        return scoped.get(**lookup)
    except queryset.model.DoesNotExist:
        raise Http404("Not found.")
