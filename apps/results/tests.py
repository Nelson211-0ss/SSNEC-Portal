"""Grading, approval workflow, and public result-checking tests."""

from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Role, User
from apps.candidates.models import Candidate, SubjectEntry
from apps.exams.models import ExamLevel, ExamSession, Subject
from apps.geography.models import County, State
from apps.results.models import (
    CandidateResult,
    DivisionRule,
    GradeBand,
    GradingScheme,
    ResultBatch,
    SubjectResult,
)
from apps.results.services import (
    ApprovalError,
    approve_batch,
    compute_candidate_result,
    publish_batch,
    submit_batch,
)
from apps.schools.models import School


class ResultsTestData(TestCase):
    @classmethod
    def setUpTestData(cls):
        state = State.objects.create(name="Central Equatoria", code="CES")
        county = County.objects.create(name="Juba", code="CES-01", state=state)
        cls.school = School.objects.create(
            code="CES-001", name="Juba Model Secondary", level=School.Level.SECONDARY,
            ownership=School.Ownership.GOVERNMENT, county=county, status=School.Status.APPROVED,
        )

        cls.scheme = GradingScheme.objects.create(
            name="Test scheme", level="secondary", effective_from_year=2024
        )
        for grade, low, high, points, is_pass in [
            ("A", 80, 100, 1, True), ("B", 70, 79, 2, True), ("C", 60, 69, 3, True),
            ("D", 50, 59, 4, True), ("E", 40, 49, 5, True), ("F", 0, 39, 6, False),
        ]:
            GradeBand.objects.create(
                scheme=cls.scheme, grade=grade, min_mark=low, max_mark=high,
                points=points, is_pass=is_pass,
            )
        for name, low, high, min_passed, is_pass, order in [
            ("Division I", 4, 12, 4, True, 1), ("Division II", 13, 20, 4, True, 2),
            ("Division III", 21, 28, 3, True, 3), ("Fail", 0, 999, 0, False, 4),
        ]:
            DivisionRule.objects.create(
                scheme=cls.scheme, name=name, min_points=low, max_points=high,
                min_subjects=4, min_subjects_passed=min_passed, is_pass=is_pass, order=order,
            )

        today = date.today()
        cls.session = ExamSession.objects.create(
            year=today.year, level=ExamLevel.SECONDARY,
            registration_opens=today - timedelta(days=30),
            registration_closes=today - timedelta(days=10),
            grading_scheme=cls.scheme, status=ExamSession.Status.MARKING,
        )

        cls.subjects = [
            Subject.objects.create(code=code, name=code, level=ExamLevel.SECONDARY)
            for code in ["ENG", "MAT", "BIO", "CHE"]
        ]

        cls.candidate = Candidate.objects.create(
            candidate_number="S2026/CES-001/0001", session=cls.session, school=cls.school,
            first_name="Aluel", last_name="Deng", sex="F", date_of_birth=date(2008, 3, 4),
            status=Candidate.Status.REGISTERED,
        )
        for subject in cls.subjects:
            SubjectEntry.objects.create(candidate=cls.candidate, subject=subject)

        cls.officer = User.objects.create_user(
            username="exams", password="test-password-1234", role=Role.EXAMS_OFFICER
        )
        cls.approver = User.objects.create_user(
            username="approver", password="test-password-1234", role=Role.RESULTS_APPROVER
        )
        cls.ministry = User.objects.create_user(
            username="ministry", password="test-password-1234", role=Role.MINISTRY_ADMIN
        )

    def stage_batch(self, marks=(85, 72, 64, 55)):
        batch = ResultBatch.objects.create(
            session=self.session, reference=f"TEST-{marks[0]}", uploaded_by=self.officer, row_count=4
        )
        for subject, mark in zip(self.subjects, marks):
            band = self.scheme.band_for(mark)
            SubjectResult.objects.create(
                candidate=self.candidate, subject=subject, batch=batch,
                raw_mark=Decimal(mark), grade=band.grade, points=band.points, is_pass=band.is_pass,
            )
        return batch


class GradingEngineTests(ResultsTestData):
    def test_aggregate_and_division_computed_from_bands(self):
        self.stage_batch(marks=(85, 72, 64, 55))  # points 1 + 2 + 3 + 4 = 10
        result = compute_candidate_result(self.candidate)

        self.assertEqual(result.total_points, 10)
        self.assertEqual(result.division, "Division I")
        self.assertTrue(result.is_pass)
        self.assertEqual(result.subjects_counted, 4)
        self.assertEqual(result.average_mark, Decimal("69.00"))

    def test_candidate_who_passed_nothing_cannot_land_in_a_passing_division(self):
        """Points alone must not carry a candidate into a pass.

        Failing every subject scores 6 points each, and 24 points falls inside
        the Division III point range. Only the minimum-passes condition stops
        that candidate being awarded a division.
        """
        self.stage_batch(marks=(30, 35, 20, 38))
        result = compute_candidate_result(self.candidate)

        self.assertEqual(result.total_points, 24)
        self.assertEqual(result.division, "Fail")
        self.assertFalse(result.is_pass)

    def test_partial_passes_reach_the_lower_division(self):
        # Two passes and two fails: 3 + 4 + 6 + 6 = 19 points, 2 subjects passed.
        self.stage_batch(marks=(64, 55, 30, 20))
        result = compute_candidate_result(self.candidate)

        self.assertEqual(result.total_points, 19)
        # Division II needs four passes, so this candidate falls through to Fail.
        self.assertEqual(result.division, "Fail")
        self.assertFalse(result.is_pass)

    def test_cancelled_subject_is_excluded_from_the_aggregate(self):
        self.stage_batch(marks=(85, 72, 64, 55))
        SubjectResult.objects.filter(candidate=self.candidate, subject=self.subjects[3]).update(
            is_cancelled=True
        )
        result = compute_candidate_result(self.candidate)
        self.assertEqual(result.subjects_counted, 3)
        self.assertEqual(result.total_points, 6)

    def test_session_without_a_scheme_refuses_to_grade(self):
        self.session.grading_scheme = None
        self.session.save()
        with self.assertRaises(ValueError):
            compute_candidate_result(self.candidate)


class ApprovalWorkflowTests(ResultsTestData):
    def test_uploader_cannot_approve_their_own_batch(self):
        batch = self.stage_batch()
        submit_batch(batch, self.officer)
        with self.assertRaises(ApprovalError):
            approve_batch(batch, self.officer)
        batch.refresh_from_db()
        self.assertEqual(batch.status, ResultBatch.Status.SUBMITTED)

    def test_a_second_officer_can_approve(self):
        batch = self.stage_batch()
        submit_batch(batch, self.officer)
        approve_batch(batch, self.approver)
        batch.refresh_from_db()
        self.assertEqual(batch.status, ResultBatch.Status.APPROVED)
        self.assertEqual(batch.approved_by, self.approver)

    def test_unapproved_batch_cannot_be_published(self):
        batch = self.stage_batch()
        with self.assertRaises(ApprovalError):
            publish_batch(batch, self.ministry)

    def test_publication_grades_and_releases_results(self):
        batch = self.stage_batch()
        submit_batch(batch, self.officer)
        approve_batch(batch, self.approver)
        published = publish_batch(batch, self.ministry)

        self.assertEqual(published, 1)
        result = CandidateResult.objects.get(candidate=self.candidate)
        self.assertEqual(result.status, CandidateResult.Status.PUBLISHED)
        self.assertTrue(result.verification_code)

    def test_published_batch_is_hash_chained_and_detects_tampering(self):
        batch = self.stage_batch()
        submit_batch(batch, self.officer)
        approve_batch(batch, self.approver)
        publish_batch(batch, self.ministry)

        batch.refresh_from_db()
        self.assertTrue(batch.verify_integrity())

        # Alter a mark after publication: the stored hash must no longer match.
        SubjectResult.objects.filter(candidate=self.candidate, subject=self.subjects[0]).update(
            raw_mark=Decimal("99")
        )
        self.assertFalse(batch.verify_integrity())


class PublicResultCheckTests(ResultsTestData):
    def setUp(self):
        # The rate limiter is backed by the cache, which outlives a single test.
        from django.core.cache import cache

        cache.clear()
        batch = self.stage_batch()
        submit_batch(batch, self.officer)
        approve_batch(batch, self.approver)
        publish_batch(batch, self.ministry)
        self.result = CandidateResult.objects.get(candidate=self.candidate)
        self.pin = self.result.issue_pin()

    def test_correct_number_and_pin_returns_the_result(self):
        response = self.client.post(
            reverse("public:check_result"),
            {"candidate_number": self.candidate.candidate_number, "pin": self.pin},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aluel")

    def test_wrong_pin_is_refused(self):
        response = self.client.post(
            reverse("public:check_result"),
            {"candidate_number": self.candidate.candidate_number, "pin": "00000000"},
        )
        self.assertNotContains(response, "Aluel")

    def test_pin_is_never_stored_in_plaintext(self):
        self.result.refresh_from_db()
        self.assertNotEqual(self.result.pin_hash, self.pin)
        self.assertNotIn(self.pin, self.result.pin_hash)
        self.assertTrue(self.result.check_pin(self.pin))

    def test_unknown_candidate_gives_the_same_message_as_a_wrong_pin(self):
        """Responses must not reveal whether a candidate number exists."""
        wrong_pin = self.client.post(
            reverse("public:check_result"),
            {"candidate_number": self.candidate.candidate_number, "pin": "00000000"},
        )
        unknown = self.client.post(
            reverse("public:check_result"),
            {"candidate_number": "S2026/CES-001/9999", "pin": "00000000"},
        )
        message = "was not found"
        self.assertContains(wrong_pin, message)
        self.assertContains(unknown, message)

    def test_repeated_attempts_are_rate_limited(self):
        for _ in range(10):
            self.client.post(
                reverse("public:check_result"),
                {"candidate_number": self.candidate.candidate_number, "pin": "00000000"},
            )
        response = self.client.post(
            reverse("public:check_result"),
            {"candidate_number": self.candidate.candidate_number, "pin": self.pin},
        )
        self.assertContains(response, "Too many attempts")

    def test_certificate_verification_shows_outcome_but_not_marks(self):
        response = self.client.get(
            reverse("public:verify_code", args=[self.result.verification_code])
        )
        self.assertContains(response, "Authentic")
        self.assertContains(response, "Aluel")
        self.assertNotContains(response, "85")  # individual marks stay private

    def test_unknown_verification_code_is_reported_as_not_matching(self):
        response = self.client.get(reverse("public:verify_code", args=["ZZZZZZZZZZZZ"]))
        self.assertContains(response, "No record matches")
