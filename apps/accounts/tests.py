"""Authorisation tests.

These cover the failure that matters most in a portal like this: one school
reaching another school's candidate data.
"""

from datetime import date, timedelta

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Role, User
from apps.candidates.models import Candidate
from apps.exams.models import ExamLevel, ExamSession
from apps.geography.models import County, State
from apps.schools.models import School


class ScopeTestData(TestCase):
    """Two schools in different counties and states, each with a candidate."""

    @classmethod
    def setUpTestData(cls):
        cls.state_a = State.objects.create(name="Central Equatoria", code="CES")
        cls.state_b = State.objects.create(name="Lakes", code="LAK")
        cls.county_a = County.objects.create(name="Juba", code="CES-01", state=cls.state_a)
        cls.county_b = County.objects.create(name="Rumbek Centre", code="LAK-01", state=cls.state_b)

        cls.school_a = School.objects.create(
            code="CES-001", name="Juba Model Secondary", level=School.Level.SECONDARY,
            ownership=School.Ownership.GOVERNMENT, county=cls.county_a, status=School.Status.APPROVED,
        )
        cls.school_b = School.objects.create(
            code="LAK-001", name="Rumbek Secondary", level=School.Level.SECONDARY,
            ownership=School.Ownership.GOVERNMENT, county=cls.county_b, status=School.Status.APPROVED,
        )

        today = date.today()
        cls.session = ExamSession.objects.create(
            year=today.year, level=ExamLevel.SECONDARY,
            registration_opens=today - timedelta(days=10),
            registration_closes=today + timedelta(days=10),
            status=ExamSession.Status.REGISTRATION_OPEN,
        )

        cls.candidate_a = Candidate.objects.create(
            candidate_number="S2026/CES-001/0001", session=cls.session, school=cls.school_a,
            first_name="Aluel", last_name="Deng", sex="F", date_of_birth=date(2008, 3, 4),
            status=Candidate.Status.REGISTERED,
        )
        cls.candidate_b = Candidate.objects.create(
            candidate_number="S2026/LAK-001/0001", session=cls.session, school=cls.school_b,
            first_name="Majok", last_name="Garang", sex="M", date_of_birth=date(2008, 7, 19),
            status=Candidate.Status.REGISTERED,
        )

        cls.admin_a = User.objects.create_user(
            username="school_a", password="test-password-1234", role=Role.SCHOOL_ADMIN, school=cls.school_a
        )
        cls.officer_state_a = User.objects.create_user(
            username="state_a", password="test-password-1234", role=Role.STATE_OFFICER, state=cls.state_a
        )
        cls.officer_county_b = User.objects.create_user(
            username="county_b", password="test-password-1234", role=Role.COUNTY_OFFICER, county=cls.county_b
        )
        cls.ministry = User.objects.create_user(
            username="ministry", password="test-password-1234", role=Role.MINISTRY_ADMIN
        )


class ScopeQuerysetTests(ScopeTestData):
    def test_school_admin_sees_only_own_candidates(self):
        visible = self.admin_a.scope_candidates(Candidate.objects.all())
        self.assertIn(self.candidate_a, visible)
        self.assertNotIn(self.candidate_b, visible)

    def test_state_officer_sees_only_own_state(self):
        visible = self.officer_state_a.scope_candidates(Candidate.objects.all())
        self.assertEqual(list(visible), [self.candidate_a])

    def test_county_officer_sees_only_own_county(self):
        visible = self.officer_county_b.scope_schools(School.objects.all())
        self.assertEqual(list(visible), [self.school_b])

    def test_ministry_sees_everything(self):
        visible = self.ministry.scope_candidates(Candidate.objects.all())
        self.assertEqual(visible.count(), 2)

    def test_unscoped_officer_sees_nothing(self):
        """A role that requires a scope but has none must not fall back to 'all'."""
        stray = User.objects.create_user(
            username="stray", password="test-password-1234", role=Role.STATE_OFFICER
        )
        self.assertEqual(stray.scope_candidates(Candidate.objects.all()).count(), 0)


class ObjectLevelAccessTests(ScopeTestData):
    def test_school_admin_cannot_open_another_schools_candidate(self):
        """Changing the id in the URL must not expose another school's record."""
        self.client.force_login(self.admin_a)
        response = self.client.get(reverse("candidates:detail", args=[self.candidate_b.pk]))
        self.assertEqual(response.status_code, 404)

    def test_school_admin_can_open_own_candidate(self):
        self.client.force_login(self.admin_a)
        response = self.client.get(reverse("candidates:detail", args=[self.candidate_a.pk]))
        self.assertEqual(response.status_code, 200)

    def test_school_admin_cannot_reach_user_administration(self):
        self.client.force_login(self.admin_a)
        response = self.client.get(reverse("accounts:user_list"))
        self.assertEqual(response.status_code, 403)

    def test_school_admin_cannot_reach_audit_log(self):
        self.client.force_login(self.admin_a)
        self.assertEqual(self.client.get(reverse("audit_log")).status_code, 403)

    def test_anonymous_is_redirected_from_candidate_list(self):
        response = self.client.get(reverse("candidates:list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)


class LoginTests(TestCase):
    def test_correct_credentials_sign_the_user_in(self):
        User.objects.create_user(username="officer", password="test-password-1234")
        response = self.client.post(
            reverse("accounts:login"), {"username": "officer", "password": "test-password-1234"}
        )
        self.assertRedirects(response, reverse("dashboard"))
        self.assertIn("_auth_user_id", self.client.session)

    def test_wrong_password_is_refused_and_logged(self):
        from apps.audit.models import AuditLog

        User.objects.create_user(username="officer", password="test-password-1234")
        self.client.post(
            reverse("accounts:login"), {"username": "officer", "password": "wrong-password"}
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(AuditLog.objects.filter(action="login_failed").exists())

    def test_deactivated_account_cannot_sign_in(self):
        User.objects.create_user(
            username="former", password="test-password-1234", is_active=False
        )
        self.client.post(
            reverse("accounts:login"), {"username": "former", "password": "test-password-1234"}
        )
        self.assertNotIn("_auth_user_id", self.client.session)


class TemplateRenderingTests(TestCase):
    """Guards against template markup leaking into the rendered page.

    Django's ``{# ... #}`` comment is single-line only. Spread one over two
    lines and it is not a comment at all — it renders to the user as literal
    text. That shipped once on the dashboard; this keeps it from returning.
    """

    def test_no_multiline_hash_comments_in_templates(self):
        import pathlib

        offenders = []
        root = pathlib.Path(settings.BASE_DIR) / "templates"
        for path in root.rglob("*.html"):
            for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), start=1
            ):
                if "{#" in line and "#}" not in line.split("{#", 1)[1]:
                    offenders.append(f"{path.relative_to(root)}:{number}")
        self.assertEqual(
            offenders,
            [],
            "Unterminated {# #} comment renders as visible text; "
            f"use {{% comment %}} instead: {offenders}",
        )

    def test_rendered_pages_contain_no_template_syntax(self):
        User.objects.create_superuser(
            username="renderer", password="test-password-1234", role=Role.SUPER_ADMIN
        )
        self.client.login(username="renderer", password="test-password-1234")
        for name in ("dashboard", "public:home", "accounts:login", "accounts:profile"):
            with self.subTest(page=name):
                body = self.client.get(reverse(name), follow=True).content.decode()
                for token in ("{#", "#}", "{%", "%}"):
                    self.assertNotIn(token, body, f"{name} leaked {token!r}")
