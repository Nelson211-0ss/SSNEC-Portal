"""Registration tests: candidate numbering, bulk upload validation, audit trail."""

import io
from datetime import date, timedelta

from django.test import TestCase
from openpyxl import Workbook

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.candidates.models import Candidate
from apps.candidates.services import (
    UPLOAD_COLUMNS,
    commit_registration_upload,
    generate_candidate_number,
    parse_registration_workbook,
)
from apps.exams.models import ExamLevel, ExamSession, Subject
from apps.geography.models import County, State
from apps.schools.models import School


def build_workbook(rows):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(UPLOAD_COLUMNS)
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return buffer


class RegistrationTestData(TestCase):
    @classmethod
    def setUpTestData(cls):
        state = State.objects.create(name="Central Equatoria", code="CES")
        county = County.objects.create(name="Juba", code="CES-01", state=state)
        cls.school = School.objects.create(
            code="CES-001", name="Juba Model Secondary", level=School.Level.SECONDARY,
            ownership=School.Ownership.GOVERNMENT, county=county, status=School.Status.APPROVED,
        )
        today = date.today()
        cls.session = ExamSession.objects.create(
            year=today.year, level=ExamLevel.SECONDARY,
            registration_opens=today - timedelta(days=5),
            registration_closes=today + timedelta(days=5),
            status=ExamSession.Status.REGISTRATION_OPEN,
        )
        for code in ["ENG", "MAT", "BIO"]:
            Subject.objects.create(code=code, name=code, level=ExamLevel.SECONDARY)
        cls.user = User.objects.create_user(
            username="school", password="test-password-1234", role=Role.SCHOOL_ADMIN, school=cls.school
        )


class CandidateNumberTests(RegistrationTestData):
    def test_number_encodes_level_year_and_school(self):
        number = generate_candidate_number(self.session, self.school)
        self.assertTrue(number.startswith(f"S{self.session.year}/CES-001/"))
        self.assertTrue(number.endswith("0001"))

    def test_numbers_increment_without_collision(self):
        issued = set()
        for expected in range(1, 6):
            number = generate_candidate_number(self.session, self.school)
            Candidate.objects.create(
                candidate_number=number, session=self.session, school=self.school,
                first_name=f"Name{expected}", last_name="Test", sex="M",
                date_of_birth=date(2008, 1, 1),
            )
            issued.add(number)
        self.assertEqual(len(issued), 5)
        self.assertTrue(any(n.endswith("0005") for n in issued))


class BulkUploadTests(RegistrationTestData):
    def valid_row(self, first="Aluel", last="Deng", dob="2008-03-04"):
        return [first, "", last, "F", dob, "science", "Deng Majok", "+211900000000", "", "ENG,MAT,BIO"]

    def test_valid_workbook_passes_validation(self):
        report = parse_registration_workbook(
            build_workbook([self.valid_row()]), self.session, self.school
        )
        self.assertTrue(report.is_valid)
        self.assertEqual(len(report.valid_rows), 1)

    def test_commit_creates_candidates_with_subject_entries(self):
        report = parse_registration_workbook(
            build_workbook([self.valid_row()]), self.session, self.school
        )
        commit_registration_upload(report, self.session, self.school, self.user, "entries.xlsx")

        candidate = Candidate.objects.get()
        self.assertEqual(candidate.full_name, "Aluel Deng")
        self.assertEqual(candidate.status, Candidate.Status.REGISTERED)
        self.assertEqual(candidate.subject_entries.count(), 3)

    def test_bad_rows_are_reported_and_nothing_is_written(self):
        rows = [
            self.valid_row(),
            ["", "", "Garang", "X", "not-a-date", "science", "", "", "", "PHYSICS"],
        ]
        report = parse_registration_workbook(build_workbook(rows), self.session, self.school)

        self.assertFalse(report.is_valid)
        self.assertGreaterEqual(report.issue_count, 4)  # name, sex, dob, subject code
        with self.assertRaises(ValueError):
            commit_registration_upload(report, self.session, self.school, self.user)
        self.assertEqual(Candidate.objects.count(), 0)

    def test_duplicate_rows_within_one_file_are_caught(self):
        rows = [self.valid_row(), self.valid_row()]
        report = parse_registration_workbook(build_workbook(rows), self.session, self.school)
        self.assertFalse(report.is_valid)
        self.assertTrue(any("Duplicate" in issue.message for issue in report.issues))

    def test_candidate_already_registered_is_caught(self):
        report = parse_registration_workbook(
            build_workbook([self.valid_row()]), self.session, self.school
        )
        commit_registration_upload(report, self.session, self.school, self.user)

        second = parse_registration_workbook(
            build_workbook([self.valid_row()]), self.session, self.school
        )
        self.assertFalse(second.is_valid)
        self.assertTrue(any("already registered" in i.message for i in second.issues))

    def test_wrong_columns_are_rejected_outright(self):
        workbook = Workbook()
        workbook.active.append(["name", "age"])
        buffer = io.BytesIO()
        workbook.save(buffer)
        buffer.seek(0)

        report = parse_registration_workbook(buffer, self.session, self.school)
        self.assertFalse(report.is_valid)
        self.assertIn("Unexpected columns", report.issues[0].message)

    def test_primary_session_rejects_a_specialised_stream(self):
        primary = ExamSession.objects.create(
            year=self.session.year, level=ExamLevel.PRIMARY,
            registration_opens=self.session.registration_opens,
            registration_closes=self.session.registration_closes,
        )
        Subject.objects.create(code="ENG", name="English", level=ExamLevel.PRIMARY)
        report = parse_registration_workbook(
            build_workbook([["Aluel", "", "Deng", "F", "2012-03-04", "science", "", "", "", "ENG"]]),
            primary,
            self.school,
        )
        self.assertFalse(report.is_valid)
        self.assertTrue(any("general" in i.message for i in report.issues))


class AuditTrailTests(RegistrationTestData):
    def test_bulk_upload_is_recorded(self):
        report = parse_registration_workbook(
            build_workbook([["Aluel", "", "Deng", "F", "2008-03-04", "science", "", "", "", "ENG"]]),
            self.session,
            self.school,
        )
        commit_registration_upload(report, self.session, self.school, self.user, "entries.xlsx")

        entry = AuditLog.objects.filter(action="upload").first()
        self.assertIsNotNone(entry)
        self.assertEqual(entry.actor, self.user)
        self.assertEqual(entry.changes["rows"], 1)

    def test_audit_entries_cannot_be_modified(self):
        entry = AuditLog.objects.create(action="create", actor_label="tester", note="original")
        entry.note = "tampered"
        with self.assertRaises(ValueError):
            entry.save()
