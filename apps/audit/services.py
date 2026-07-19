"""Helpers for writing audit entries."""

from apps.audit.middleware import get_current_request
from apps.audit.models import AuditLog


def client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        # Left-most entry is the originating client when behind a trusted proxy.
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def record(action, target=None, *, actor=None, note="", changes=None, request=None):
    """Write an audit entry.

    Falls back to the request in context when actor/request are not passed, so
    service functions deep in the stack can log without threading arguments.
    """
    request = request or get_current_request()
    if actor is None and request is not None:
        candidate = getattr(request, "user", None)
        if candidate is not None and candidate.is_authenticated:
            actor = candidate

    entry = AuditLog(
        actor=actor,
        actor_label=str(actor) if actor else "anonymous",
        action=action,
        note=note,
        changes=changes or {},
        ip_address=client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:300] if request else ""),
    )
    if target is not None:
        entry.target_model = target._meta.label
        entry.target_id = str(target.pk)
        entry.target_label = str(target)[:255]
    entry.save()
    return entry


def diff(before: dict, after: dict) -> dict:
    """Field-level before/after for changed keys only."""
    changed = {}
    for key, new_value in after.items():
        old_value = before.get(key)
        if old_value != new_value:
            changed[key] = {"from": old_value, "to": new_value}
    return changed
