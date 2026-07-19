from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.TextChoices):
    """Portal roles, ordered from widest authority to narrowest."""

    SUPER_ADMIN = "super_admin", "System Administrator"
    MINISTRY_ADMIN = "ministry_admin", "Ministry Administrator"
    EXAMS_OFFICER = "exams_officer", "Examinations Officer"
    RESULTS_APPROVER = "results_approver", "Results Approver"
    STATE_OFFICER = "state_officer", "State Education Officer"
    COUNTY_OFFICER = "county_officer", "County Education Officer"
    SCHOOL_ADMIN = "school_admin", "School Administrator"


#: Roles whose reach is the whole country.
NATIONAL_ROLES = {
    Role.SUPER_ADMIN,
    Role.MINISTRY_ADMIN,
    Role.EXAMS_OFFICER,
    Role.RESULTS_APPROVER,
}


class User(AbstractUser):
    """Portal user.

    Authority is expressed as a role plus a scope (school, county or state).
    Every queryset that touches candidate or result data is filtered through
    `scope_schools`, so a school administrator cannot reach another school's
    records by editing an identifier in a URL.
    """

    role = models.CharField(max_length=32, choices=Role.choices, default=Role.SCHOOL_ADMIN)
    phone = models.CharField(max_length=32, blank=True)

    school = models.ForeignKey(
        "schools.School",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="users",
        help_text="Required for school administrators.",
    )
    county = models.ForeignKey(
        "geography.County",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="officers",
    )
    state = models.ForeignKey(
        "geography.State",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="officers",
    )

    must_change_password = models.BooleanField(default=False)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["username"]

    def __str__(self):
        full_name = self.get_full_name()
        return f"{full_name} ({self.username})" if full_name else self.username

    # --- Role helpers ------------------------------------------------------

    @property
    def is_national(self) -> bool:
        return self.role in NATIONAL_ROLES

    @property
    def is_school_user(self) -> bool:
        return self.role == Role.SCHOOL_ADMIN

    def has_role(self, *roles) -> bool:
        return self.role in {getattr(r, "value", r) for r in roles}

    @property
    def can_manage_schools(self) -> bool:
        return self.role in {Role.SUPER_ADMIN, Role.MINISTRY_ADMIN}

    @property
    def can_upload_results(self) -> bool:
        return self.role in {Role.SUPER_ADMIN, Role.EXAMS_OFFICER}

    @property
    def can_approve_results(self) -> bool:
        return self.role in {Role.SUPER_ADMIN, Role.RESULTS_APPROVER, Role.MINISTRY_ADMIN}

    # --- Data scoping ------------------------------------------------------

    def scope_schools(self, queryset):
        """Narrow a School queryset to what this user is permitted to see."""
        if self.is_national:
            return queryset
        if self.role == Role.STATE_OFFICER and self.state_id:
            return queryset.filter(county__state_id=self.state_id)
        if self.role == Role.COUNTY_OFFICER and self.county_id:
            return queryset.filter(county_id=self.county_id)
        if self.role == Role.SCHOOL_ADMIN and self.school_id:
            return queryset.filter(pk=self.school_id)
        return queryset.none()

    def scope_candidates(self, queryset):
        """Narrow a Candidate queryset using the same authority rules."""
        if self.is_national:
            return queryset
        if self.role == Role.STATE_OFFICER and self.state_id:
            return queryset.filter(school__county__state_id=self.state_id)
        if self.role == Role.COUNTY_OFFICER and self.county_id:
            return queryset.filter(school__county_id=self.county_id)
        if self.role == Role.SCHOOL_ADMIN and self.school_id:
            return queryset.filter(school_id=self.school_id)
        return queryset.none()

    @property
    def scope_label(self) -> str:
        if self.is_national:
            return "National"
        if self.role == Role.STATE_OFFICER and self.state:
            return self.state.name
        if self.role == Role.COUNTY_OFFICER and self.county:
            return self.county.name
        if self.role == Role.SCHOOL_ADMIN and self.school:
            return self.school.name
        return "Unscoped"
