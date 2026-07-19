from django.db import models


class Institution(models.Model):
    """A destination institution a candidate may progress to."""

    class Kind(models.TextChoices):
        SECONDARY = "secondary", "Secondary school"
        TVET = "tvet", "Technical / Vocational institute"
        TEACHER_TRAINING = "teacher_training", "Teacher training institute"
        UNIVERSITY = "university", "University"

    name = models.CharField(max_length=160)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    county = models.ForeignKey(
        "geography.County", null=True, blank=True, on_delete=models.PROTECT, related_name="institutions"
    )
    website = models.URLField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Programme(models.Model):
    """A course of study with published entry requirements.

    Requirements are stored as data and evaluated transparently, so a candidate
    who does not qualify is told exactly which requirement they missed. This is
    deliberately a rules engine and not a model: a learner denied a place
    deserves a reason they can read and contest.
    """

    institution = models.ForeignKey(
        Institution, on_delete=models.CASCADE, related_name="programmes"
    )
    name = models.CharField(max_length=160)
    entry_level = models.CharField(
        max_length=16,
        choices=[("primary", "After P8"), ("secondary", "After S4")],
        help_text="Which examination result this programme admits on.",
    )
    required_stream = models.CharField(
        max_length=16,
        blank=True,
        help_text="Leave blank if open to all streams.",
    )
    max_points = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Highest aggregate point total accepted (lower points are stronger).",
    )
    min_average_mark = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    accepted_divisions = models.JSONField(
        default=list, blank=True, help_text="List of division names accepted; empty means any pass."
    )
    capacity = models.PositiveIntegerField(default=0)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["institution__name", "name"]

    def __str__(self):
        return f"{self.name} — {self.institution.name}"


class SubjectRequirement(models.Model):
    """A minimum grade in a specific subject, required by a programme."""

    programme = models.ForeignKey(
        Programme, on_delete=models.CASCADE, related_name="subject_requirements"
    )
    subject = models.ForeignKey("exams.Subject", on_delete=models.PROTECT, related_name="+")
    minimum_grade = models.CharField(max_length=4)
    maximum_points = models.PositiveIntegerField(
        help_text="Point value of the minimum grade; the candidate's points must not exceed it."
    )

    class Meta:
        unique_together = [("programme", "subject")]
        ordering = ["subject__code"]

    def __str__(self):
        return f"{self.programme.name}: {self.subject.code} ≥ {self.minimum_grade}"


class Scholarship(models.Model):
    """A funding opportunity matched against candidate results."""

    name = models.CharField(max_length=160)
    provider = models.CharField(max_length=160, blank=True)
    entry_level = models.CharField(
        max_length=16, choices=[("primary", "After P8"), ("secondary", "After S4")]
    )
    max_points = models.PositiveIntegerField(null=True, blank=True)
    restricted_to_sex = models.CharField(
        max_length=1,
        blank=True,
        choices=[("M", "Male"), ("F", "Female")],
        help_text="Leave blank if open to all.",
    )
    restricted_to_states = models.ManyToManyField(
        "geography.State", blank=True, related_name="scholarships"
    )
    details = models.TextField(blank=True)
    closing_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name
