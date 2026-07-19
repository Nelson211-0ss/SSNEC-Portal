from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """Append-only record of every meaningful mutation in the portal.

    Rows are never updated or deleted by application code. For an examinations
    body this log is the evidence trail behind every certificate issued, so it
    is written even when the surrounding transaction is doing routine work.
    """

    class Action(models.TextChoices):
        CREATE = "create", "Created"
        UPDATE = "update", "Updated"
        DELETE = "delete", "Deleted"
        LOGIN = "login", "Signed in"
        LOGIN_FAILED = "login_failed", "Sign-in failed"
        LOGOUT = "logout", "Signed out"
        APPROVE = "approve", "Approved"
        REJECT = "reject", "Rejected"
        PUBLISH = "publish", "Published"
        UPLOAD = "upload", "Uploaded"
        EXPORT = "export", "Exported"
        VIEW_SENSITIVE = "view_sensitive", "Viewed sensitive data"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_entries",
    )
    actor_label = models.CharField(
        max_length=150,
        blank=True,
        help_text="Actor identity captured at write time, retained if the user is later removed.",
    )
    action = models.CharField(max_length=32, choices=Action.choices)
    target_model = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    target_label = models.CharField(max_length=255, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    note = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["target_model", "target_id"]),
            models.Index(fields=["action", "created_at"]),
        ]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.actor_label} {self.action} {self.target_label}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Audit log entries are append-only and cannot be modified.")
        return super().save(*args, **kwargs)
