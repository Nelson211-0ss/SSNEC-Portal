from django.db import models
from django.utils import timezone


class School(models.Model):
    """An institution registered with the Council.

    A school must be approved before it can register candidates. Approval is a
    ministry action and is recorded with who approved it and when.
    """

    class Level(models.TextChoices):
        PRIMARY = "primary", "Primary (P1-P8)"
        SECONDARY = "secondary", "Secondary (S1-S4)"
        COMBINED = "combined", "Primary and Secondary"

    class Ownership(models.TextChoices):
        GOVERNMENT = "government", "Government"
        PRIVATE = "private", "Private"
        FAITH_BASED = "faith_based", "Faith-based"
        COMMUNITY = "community", "Community"
        NGO = "ngo", "NGO-supported"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending approval"
        APPROVED = "approved", "Approved"
        SUSPENDED = "suspended", "Suspended"

    code = models.CharField(
        max_length=20,
        unique=True,
        help_text="Ministry school code. Unique and permanent.",
    )
    name = models.CharField(max_length=160)
    level = models.CharField(max_length=16, choices=Level.choices)
    ownership = models.CharField(max_length=16, choices=Ownership.choices)
    county = models.ForeignKey(
        "geography.County", on_delete=models.PROTECT, related_name="schools"
    )
    payam = models.ForeignKey(
        "geography.Payam",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="schools",
    )
    address = models.CharField(max_length=255, blank=True)

    head_teacher = models.CharField(max_length=120, blank=True)
    contact_phone = models.CharField(max_length=32, blank=True)
    contact_email = models.EmailField(blank=True)

    is_exam_centre = models.BooleanField(default=False)
    centre_code = models.CharField(max_length=20, blank=True)
    centre_capacity = models.PositiveIntegerField(
        default=0, help_text="Seats available when used as an examination centre."
    )

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    approved_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="schools_approved",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["status"]),
            models.Index(fields=["level"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["centre_code"],
                condition=models.Q(is_exam_centre=True),
                name="unique_centre_code_for_exam_centres",
            )
        ]

    def __str__(self):
        return f"{self.name} [{self.code}]"

    @property
    def state(self):
        return self.county.state

    @property
    def is_approved(self) -> bool:
        return self.status == self.Status.APPROVED

    def offers_level(self, exam_level: str) -> bool:
        """Whether this school may enter candidates for a given exam level."""
        if self.level == self.Level.COMBINED:
            return True
        return self.level == exam_level

    def approve(self, by_user):
        self.status = self.Status.APPROVED
        self.approved_by = by_user
        self.approved_at = timezone.now()
        self.rejection_reason = ""
        self.save(update_fields=["status", "approved_by", "approved_at", "rejection_reason"])

    def suspend(self, reason: str):
        self.status = self.Status.SUSPENDED
        self.rejection_reason = reason
        self.save(update_fields=["status", "rejection_reason"])
