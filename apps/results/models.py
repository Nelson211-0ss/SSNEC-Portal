import hashlib
import secrets

from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class GradingScheme(models.Model):
    """A versioned set of grading rules.

    Bands and division rules are data, not code. The Council revises them, and
    a result graded in one year must keep the bands it was graded under — so a
    scheme is attached to a session and never edited once results are published.
    """

    name = models.CharField(max_length=120)
    level = models.CharField(max_length=16, choices=[("primary", "Primary"), ("secondary", "Secondary")])
    effective_from_year = models.PositiveIntegerField()
    is_locked = models.BooleanField(
        default=False, help_text="Set once results have been published under this scheme."
    )
    requires_official_signoff = models.BooleanField(
        default=True,
        help_text="Flag indicating the bands have not yet been confirmed against an official Council circular.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_from_year", "level"]
        unique_together = [("level", "effective_from_year")]

    def __str__(self):
        return f"{self.name} ({self.get_level_display()}, from {self.effective_from_year})"

    def band_for(self, mark):
        """Return the GradeBand covering `mark`, or None if no band matches."""
        return self.bands.filter(min_mark__lte=mark, max_mark__gte=mark).first()

    def division_for(self, total_points, subjects_counted, subjects_passed=None):
        """Return the DivisionRule matching an aggregate, or None.

        `subjects_passed` matters independently of the point total: under a
        points system where a fail still contributes points, a candidate who
        passed nothing can otherwise land inside a passing band.
        """
        if subjects_passed is None:
            subjects_passed = subjects_counted
        return (
            self.divisions.filter(
                min_points__lte=total_points,
                max_points__gte=total_points,
                min_subjects__lte=subjects_counted,
                min_subjects_passed__lte=subjects_passed,
            )
            .order_by("order")
            .first()
        )


class GradeBand(models.Model):
    """A mark range mapped to a grade letter and its point value."""

    scheme = models.ForeignKey(GradingScheme, on_delete=models.CASCADE, related_name="bands")
    grade = models.CharField(max_length=4)
    min_mark = models.PositiveIntegerField()
    max_mark = models.PositiveIntegerField()
    points = models.PositiveIntegerField(
        help_text="Aggregate points contributed. Lower is better under a division system."
    )
    remark = models.CharField(max_length=40, blank=True)
    is_pass = models.BooleanField(default=True)

    class Meta:
        ordering = ["scheme", "-min_mark"]

    def __str__(self):
        return f"{self.grade} ({self.min_mark}-{self.max_mark})"

    def clean(self):
        if self.min_mark > self.max_mark:
            raise ValidationError({"min_mark": "Minimum mark cannot exceed the maximum."})
        overlapping = GradeBand.objects.filter(
            scheme=self.scheme, min_mark__lte=self.max_mark, max_mark__gte=self.min_mark
        ).exclude(pk=self.pk)
        if overlapping.exists():
            raise ValidationError("This range overlaps another band in the same scheme.")


class DivisionRule(models.Model):
    """Maps an aggregate point total to an overall division/classification."""

    scheme = models.ForeignKey(GradingScheme, on_delete=models.CASCADE, related_name="divisions")
    name = models.CharField(max_length=40)
    min_points = models.PositiveIntegerField()
    max_points = models.PositiveIntegerField()
    min_subjects = models.PositiveIntegerField(
        default=0, help_text="Minimum subjects that must be counted for this division."
    )
    min_subjects_passed = models.PositiveIntegerField(
        default=0,
        help_text="Minimum subjects that must be passed. Guards against a candidate "
        "reaching a passing division on points alone without passing anything.",
    )
    is_pass = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["scheme", "order"]

    def __str__(self):
        return f"{self.name} ({self.min_points}-{self.max_points} pts)"


class ResultBatch(models.Model):
    """A staged upload of marks, moving through review before publication.

    Nothing reaches candidates on a single click: the officer who uploads a
    batch cannot be the person who approves it, and publication is a further
    explicit step.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted for approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        PUBLISHED = "published", "Published"

    session = models.ForeignKey(
        "exams.ExamSession", on_delete=models.PROTECT, related_name="result_batches"
    )
    subject = models.ForeignKey(
        "exams.Subject",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="result_batches",
        help_text="Set when the batch covers a single subject.",
    )
    reference = models.CharField(max_length=40, unique=True)
    source_filename = models.CharField(max_length=255, blank=True)
    row_count = models.PositiveIntegerField(default=0)

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    uploaded_by = models.ForeignKey(
        "accounts.User", null=True, on_delete=models.SET_NULL, related_name="result_batches_uploaded"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="result_batches_approved",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)

    # Tamper evidence: each published batch commits to its own contents and to
    # the previously published batch, forming a chain.
    content_hash = models.CharField(max_length=64, blank=True)
    previous_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name_plural = "result batches"

    def __str__(self):
        return f"{self.reference} ({self.get_status_display()})"

    @property
    def is_editable(self) -> bool:
        return self.status in {self.Status.DRAFT, self.Status.REJECTED}

    def compute_content_hash(self) -> str:
        digest = hashlib.sha256()
        rows = self.subject_results.order_by("candidate__candidate_number", "subject__code")
        for row in rows.values_list("candidate__candidate_number", "subject__code", "raw_mark"):
            digest.update("|".join(str(value) for value in row).encode("utf-8"))
        digest.update(self.previous_hash.encode("utf-8"))
        return digest.hexdigest()

    def verify_integrity(self) -> bool:
        """Recompute the hash and compare with what was stored at publication."""
        if not self.content_hash:
            return False
        return self.compute_content_hash() == self.content_hash


class SubjectResult(models.Model):
    """One candidate's mark in one subject."""

    candidate = models.ForeignKey(
        "candidates.Candidate", on_delete=models.PROTECT, related_name="subject_results"
    )
    subject = models.ForeignKey("exams.Subject", on_delete=models.PROTECT, related_name="results")
    batch = models.ForeignKey(ResultBatch, on_delete=models.CASCADE, related_name="subject_results")

    raw_mark = models.DecimalField(max_digits=5, decimal_places=1)
    grade = models.CharField(max_length=4, blank=True)
    points = models.PositiveIntegerField(null=True, blank=True)
    is_pass = models.BooleanField(default=False)
    is_cancelled = models.BooleanField(
        default=False, help_text="Set when an upheld malpractice case voids this subject."
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("candidate", "subject")]
        ordering = ["subject__code"]

    def __str__(self):
        return f"{self.candidate.candidate_number} {self.subject.code}: {self.raw_mark}"


class CandidateResult(models.Model):
    """The computed overall outcome for a candidate in their session.

    Access by the public requires the candidate number together with a PIN,
    which is stored hashed. The separate verification code backs the QR check
    on printed certificates and is safe to expose.
    """

    class Status(models.TextChoices):
        PROVISIONAL = "provisional", "Provisional"
        PUBLISHED = "published", "Published"
        WITHHELD = "withheld", "Withheld"
        CANCELLED = "cancelled", "Cancelled"

    candidate = models.OneToOneField(
        "candidates.Candidate", on_delete=models.PROTECT, related_name="result"
    )
    scheme = models.ForeignKey(GradingScheme, on_delete=models.PROTECT, related_name="results")

    subjects_counted = models.PositiveIntegerField(default=0)
    total_marks = models.DecimalField(max_digits=7, decimal_places=1, default=0)
    total_points = models.PositiveIntegerField(default=0)
    average_mark = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    division = models.CharField(max_length=40, blank=True)
    is_pass = models.BooleanField(default=False)

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PROVISIONAL)
    withheld_reason = models.TextField(blank=True)

    verification_code = models.CharField(max_length=24, unique=True, blank=True)
    pin_hash = models.CharField(max_length=128, blank=True)

    computed_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["candidate__candidate_number"]
        indexes = [models.Index(fields=["status"]), models.Index(fields=["division"])]

    def __str__(self):
        return f"{self.candidate.candidate_number}: {self.division or 'ungraded'}"

    @property
    def is_visible_to_public(self) -> bool:
        return self.status == self.Status.PUBLISHED

    def issue_pin(self) -> str:
        """Generate a fresh PIN, store only its hash, and return the plaintext once."""
        pin = "".join(secrets.choice("0123456789") for _ in range(8))
        self.pin_hash = make_password(pin)
        if not self.verification_code:
            self.verification_code = self.generate_verification_code()
        self.save(update_fields=["pin_hash", "verification_code"])
        return pin

    def check_pin(self, pin: str) -> bool:
        if not self.pin_hash or not pin:
            return False
        return check_password(pin.strip(), self.pin_hash)

    @staticmethod
    def generate_verification_code() -> str:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no ambiguous characters
        while True:
            code = "".join(secrets.choice(alphabet) for _ in range(12))
            if not CandidateResult.objects.filter(verification_code=code).exists():
                return code

    def publish(self):
        self.status = self.Status.PUBLISHED
        self.published_at = timezone.now()
        if not self.verification_code:
            self.verification_code = self.generate_verification_code()
        self.save(update_fields=["status", "published_at", "verification_code"])


class RemarkRequest(models.Model):
    """A candidate's appeal for a subject to be marked again."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Fee paid"
        IN_PROGRESS = "in_progress", "Remarking in progress"
        COMPLETED = "completed", "Completed"
        REJECTED = "rejected", "Rejected"

    candidate = models.ForeignKey(
        "candidates.Candidate", on_delete=models.PROTECT, related_name="remark_requests"
    )
    subject = models.ForeignKey("exams.Subject", on_delete=models.PROTECT, related_name="+")
    reason = models.TextField(blank=True)
    fee_paid = models.BooleanField(default=False)
    fee_reference = models.CharField(max_length=60, blank=True)

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    original_mark = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    revised_mark = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    outcome_note = models.TextField(blank=True)

    requested_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at"]
        unique_together = [("candidate", "subject")]

    def __str__(self):
        return f"Remark: {self.candidate.candidate_number} {self.subject.code}"

    @property
    def mark_changed(self):
        if self.revised_mark is None or self.original_mark is None:
            return None
        return self.revised_mark - self.original_mark
