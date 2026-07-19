from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

from apps.exams.models import ExamLevel, Stream


class Candidate(models.Model):
    """A candidate registered by a school for one examination session.

    A learner sitting both the primary and secondary examinations has two
    Candidate records — one per sitting — each with its own candidate number.
    That mirrors how the Council issues numbers and keeps historical entries
    immutable when a learner's details change years later.
    """

    class Sex(models.TextChoices):
        MALE = "M", "Male"
        FEMALE = "F", "Female"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        REGISTERED = "registered", "Registered"
        WITHDRAWN = "withdrawn", "Withdrawn"
        ABSENT = "absent", "Absent"
        DISQUALIFIED = "disqualified", "Disqualified"

    candidate_number = models.CharField(
        max_length=24,
        unique=True,
        validators=[RegexValidator(r"^[A-Z0-9/\-]+$", "Use capitals, digits, hyphen or slash only.")],
        help_text="National candidate number. Generated on registration.",
    )
    session = models.ForeignKey(
        "exams.ExamSession", on_delete=models.PROTECT, related_name="candidates"
    )
    school = models.ForeignKey(
        "schools.School", on_delete=models.PROTECT, related_name="candidates"
    )
    centre = models.ForeignKey(
        "exams.ExamCentre",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="allocated_candidates",
    )

    first_name = models.CharField(max_length=60)
    middle_name = models.CharField(max_length=60, blank=True)
    last_name = models.CharField(max_length=60)
    sex = models.CharField(max_length=1, choices=Sex.choices)
    date_of_birth = models.DateField()
    stream = models.CharField(max_length=16, choices=Stream.choices, default=Stream.GENERAL)

    guardian_name = models.CharField(max_length=120, blank=True)
    guardian_phone = models.CharField(max_length=32, blank=True)
    photo = models.ImageField(upload_to="candidates/photos/", null=True, blank=True)

    has_special_needs = models.BooleanField(default=False)
    special_needs_detail = models.CharField(
        max_length=255, blank=True, help_text="Accommodation required, e.g. large print, extra time."
    )

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    is_late_registration = models.BooleanField(default=False)
    fee_paid = models.BooleanField(default=False)
    fee_reference = models.CharField(max_length=60, blank=True)

    registered_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["last_name", "first_name"]
        indexes = [
            models.Index(fields=["session", "school"]),
            models.Index(fields=["status"]),
            models.Index(fields=["last_name", "first_name"]),
        ]
        constraints = [
            # Guards the most common duplicate: the same learner entered twice
            # for one sitting, often via a repeated bulk upload.
            models.UniqueConstraint(
                fields=["session", "school", "first_name", "last_name", "date_of_birth"],
                name="unique_candidate_per_session_school",
            )
        ]

    def __str__(self):
        return f"{self.full_name} ({self.candidate_number})"

    @property
    def full_name(self) -> str:
        parts = [self.first_name, self.middle_name, self.last_name]
        return " ".join(p for p in parts if p)

    @property
    def age_at_exam(self):
        reference = self.session.exam_starts or timezone.localdate()
        years = reference.year - self.date_of_birth.year
        if (reference.month, reference.day) < (self.date_of_birth.month, self.date_of_birth.day):
            years -= 1
        return years

    @property
    def is_active_entry(self) -> bool:
        return self.status == self.Status.REGISTERED

    @property
    def subject_count(self) -> int:
        return self.subject_entries.count()


class SubjectEntry(models.Model):
    """A subject a candidate is entered for in their session."""

    candidate = models.ForeignKey(
        Candidate, on_delete=models.CASCADE, related_name="subject_entries"
    )
    subject = models.ForeignKey("exams.Subject", on_delete=models.PROTECT, related_name="entries")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("candidate", "subject")]
        ordering = ["subject__code"]

    def __str__(self):
        return f"{self.candidate.candidate_number} — {self.subject.code}"


class AmendmentRequest(models.Model):
    """A school-raised correction to registration details, approved by the ministry.

    Candidate identity fields are not editable directly once registered — a
    misspelled name on a national certificate is expensive to fix afterwards,
    so changes go through review and leave a trail.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    AMENDABLE_FIELDS = [
        ("first_name", "First name"),
        ("middle_name", "Middle name"),
        ("last_name", "Last name"),
        ("sex", "Sex"),
        ("date_of_birth", "Date of birth"),
        ("stream", "Stream"),
    ]

    candidate = models.ForeignKey(
        Candidate, on_delete=models.CASCADE, related_name="amendment_requests"
    )
    field_name = models.CharField(max_length=40, choices=AMENDABLE_FIELDS)
    current_value = models.CharField(max_length=120)
    requested_value = models.CharField(max_length=120)
    reason = models.TextField()
    supporting_document = models.FileField(
        upload_to="amendments/", null=True, blank=True
    )

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    requested_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-requested_at"]

    def __str__(self):
        return f"{self.candidate.candidate_number}: {self.field_name} → {self.requested_value}"
