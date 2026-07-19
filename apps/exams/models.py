from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class ExamLevel(models.TextChoices):
    """The two national examinations administered by the Council."""

    PRIMARY = "primary", "Primary Leaving Examination (P8)"
    SECONDARY = "secondary", "South Sudan Certificate of Secondary Education (S4)"


class Stream(models.TextChoices):
    """Secondary specialisation. Primary candidates take a single common stream."""

    GENERAL = "general", "General"
    SCIENCE = "science", "Science"
    ARTS = "arts", "Arts"


class Subject(models.Model):
    # Codes are unique within a level, not globally: English is ENG at both the
    # primary and secondary examinations, and they are different syllabuses.
    code = models.CharField(max_length=12)
    name = models.CharField(max_length=120)
    level = models.CharField(max_length=16, choices=ExamLevel.choices)
    is_core = models.BooleanField(
        default=False, help_text="Compulsory for every candidate at this level."
    )
    stream = models.CharField(
        max_length=16,
        choices=Stream.choices,
        default=Stream.GENERAL,
        help_text="Stream this subject belongs to; General means available to all.",
    )
    max_mark = models.PositiveIntegerField(default=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["level", "code"]
        unique_together = [("code", "level")]

    def __str__(self):
        return f"{self.code} — {self.name}"


class ExamSession(models.Model):
    """One sitting: a level in a given year, with its own registration window.

    Grading rules are attached per session rather than global, so results keep
    the bands they were graded under when the Council revises them later.
    """

    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        REGISTRATION_OPEN = "registration_open", "Registration open"
        REGISTRATION_CLOSED = "registration_closed", "Registration closed"
        IN_PROGRESS = "in_progress", "Examination in progress"
        MARKING = "marking", "Marking"
        RESULTS_PUBLISHED = "results_published", "Results published"
        ARCHIVED = "archived", "Archived"

    year = models.PositiveIntegerField()
    level = models.CharField(max_length=16, choices=ExamLevel.choices)
    name = models.CharField(max_length=120, blank=True)

    registration_opens = models.DateField()
    registration_closes = models.DateField()
    late_registration_closes = models.DateField(
        null=True, blank=True, help_text="Optional grace window; entries are flagged as late."
    )
    exam_starts = models.DateField(null=True, blank=True)
    exam_ends = models.DateField(null=True, blank=True)

    registration_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    late_registration_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    grading_scheme = models.ForeignKey(
        "results.GradingScheme",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sessions",
    )
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PLANNED)
    results_published_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-year", "level"]
        unique_together = [("year", "level")]

    def __str__(self):
        return self.name or f"{self.year} {self.get_level_display()}"

    def clean(self):
        if self.registration_closes < self.registration_opens:
            raise ValidationError({"registration_closes": "Must fall after registration opens."})
        if self.late_registration_closes and self.late_registration_closes < self.registration_closes:
            raise ValidationError(
                {"late_registration_closes": "Must fall after normal registration closes."}
            )

    @property
    def short_label(self) -> str:
        return f"{self.year} {'PLE' if self.level == ExamLevel.PRIMARY else 'SSCSE'}"

    def registration_state(self, on_date=None):
        """Returns one of: 'open', 'late', 'closed', 'not_yet_open'."""
        today = on_date or timezone.localdate()
        if self.status not in {self.Status.REGISTRATION_OPEN, self.Status.PLANNED}:
            return "closed"
        if today < self.registration_opens:
            return "not_yet_open"
        if today <= self.registration_closes:
            return "open"
        if self.late_registration_closes and today <= self.late_registration_closes:
            return "late"
        return "closed"

    @property
    def accepts_registrations(self) -> bool:
        return self.registration_state() in {"open", "late"}

    @property
    def results_are_published(self) -> bool:
        return self.status == self.Status.RESULTS_PUBLISHED


class ExamCentre(models.Model):
    """A school designated to host candidates for a particular session."""

    session = models.ForeignKey(ExamSession, on_delete=models.CASCADE, related_name="centres")
    school = models.ForeignKey(
        "schools.School", on_delete=models.PROTECT, related_name="centre_assignments"
    )
    capacity = models.PositiveIntegerField(default=0)
    supervisor_name = models.CharField(max_length=120, blank=True)
    supervisor_phone = models.CharField(max_length=32, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        unique_together = [("session", "school")]
        ordering = ["school__name"]

    def __str__(self):
        return f"{self.school.name} — {self.session.short_label}"

    @property
    def allocated_count(self) -> int:
        return self.allocated_candidates.count()

    @property
    def seats_remaining(self) -> int:
        return max(self.capacity - self.allocated_count, 0)


class MalpracticeCase(models.Model):
    """An examination irregularity raised against a candidate or a centre."""

    class Status(models.TextChoices):
        REPORTED = "reported", "Reported"
        UNDER_REVIEW = "under_review", "Under review"
        UPHELD = "upheld", "Upheld"
        DISMISSED = "dismissed", "Dismissed"

    class Outcome(models.TextChoices):
        NONE = "none", "No action"
        SUBJECT_CANCELLED = "subject_cancelled", "Subject result cancelled"
        RESULT_CANCELLED = "result_cancelled", "Entire result cancelled"
        BARRED = "barred", "Barred from future sittings"

    session = models.ForeignKey(
        ExamSession, on_delete=models.PROTECT, related_name="malpractice_cases"
    )
    candidate = models.ForeignKey(
        "candidates.Candidate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="malpractice_cases",
    )
    centre = models.ForeignKey(
        ExamCentre, null=True, blank=True, on_delete=models.PROTECT, related_name="malpractice_cases"
    )
    description = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.REPORTED)
    outcome = models.CharField(max_length=24, choices=Outcome.choices, default=Outcome.NONE)
    reported_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reported_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-reported_at"]

    def __str__(self):
        subject = self.candidate or self.centre or "unassigned"
        return f"Case #{self.pk} — {subject}"
