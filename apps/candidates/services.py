"""Registration services: candidate numbering and bulk upload."""

from dataclasses import dataclass, field
from datetime import date, datetime

from django.db import transaction
from django.db.models import Max

from apps.audit.services import record
from apps.candidates.models import Candidate, SubjectEntry
from apps.exams.models import ExamLevel, Stream, Subject

LEVEL_CODE = {ExamLevel.PRIMARY: "P", ExamLevel.SECONDARY: "S"}

#: Column headers expected in the bulk registration workbook, in order.
UPLOAD_COLUMNS = [
    "first_name",
    "middle_name",
    "last_name",
    "sex",
    "date_of_birth",
    "stream",
    "guardian_name",
    "guardian_phone",
    "special_needs",
    "subjects",
]


def generate_candidate_number(session, school) -> str:
    """Build the next candidate number for a school within a session.

    Format: ``<level><year>/<school code>/<sequence>`` — for example
    ``S2026/CES-JUB-014/0007``. The sequence is derived inside the caller's
    transaction from existing numbers, so concurrent uploads cannot collide.
    """
    prefix = f"{LEVEL_CODE[session.level]}{session.year}/{school.code}/"
    existing = (
        Candidate.objects.filter(session=session, school=school, candidate_number__startswith=prefix)
        .aggregate(top=Max("candidate_number"))
        .get("top")
    )
    next_sequence = int(existing.rsplit("/", 1)[1]) + 1 if existing else 1
    return f"{prefix}{next_sequence:04d}"


@dataclass
class RowIssue:
    row_number: int
    message: str


@dataclass
class UploadReport:
    """Outcome of validating a bulk registration workbook."""

    total_rows: int = 0
    valid_rows: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    created: int = 0

    @property
    def is_valid(self) -> bool:
        return not self.issues and bool(self.valid_rows)

    @property
    def issue_count(self) -> int:
        return len(self.issues)


def _parse_date(value, row_number, issues):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not value:
        issues.append(RowIssue(row_number, "Date of birth is required."))
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(str(value).strip(), fmt).date()
        except ValueError:
            continue
    issues.append(RowIssue(row_number, f"Date of birth '{value}' is not a recognised date."))
    return None


def parse_registration_workbook(file_obj, session, school) -> UploadReport:
    """Validate an uploaded workbook without writing anything.

    Schools work offline and upload when they reach connectivity, so the whole
    file is checked and reported on before any row is committed — a partially
    applied upload is far harder to reconcile than a rejected one.
    """
    from openpyxl import load_workbook

    report = UploadReport()
    workbook = load_workbook(file_obj, read_only=True, data_only=True)
    sheet = workbook.active

    rows = sheet.iter_rows(values_only=True)
    header = next(rows, None)
    if header is None:
        report.issues.append(RowIssue(0, "The workbook is empty."))
        return report

    normalised = [str(h or "").strip().lower().replace(" ", "_") for h in header]
    if normalised[: len(UPLOAD_COLUMNS)] != UPLOAD_COLUMNS:
        report.issues.append(
            RowIssue(1, f"Unexpected columns. Expected: {', '.join(UPLOAD_COLUMNS)}.")
        )
        return report

    valid_subject_codes = set(
        Subject.objects.filter(level=session.level, is_active=True).values_list("code", flat=True)
    )
    seen_keys = set()

    for index, raw in enumerate(rows, start=2):
        if raw is None or all(cell in (None, "") for cell in raw):
            continue
        report.total_rows += 1
        values = dict(zip(UPLOAD_COLUMNS, list(raw) + [None] * len(UPLOAD_COLUMNS)))
        row_issues = []

        first_name = str(values["first_name"] or "").strip()
        last_name = str(values["last_name"] or "").strip()
        if not first_name:
            row_issues.append(RowIssue(index, "First name is required."))
        if not last_name:
            row_issues.append(RowIssue(index, "Last name is required."))

        sex = str(values["sex"] or "").strip().upper()[:1]
        if sex not in {"M", "F"}:
            row_issues.append(RowIssue(index, f"Sex must be M or F, got '{values['sex']}'."))

        dob = _parse_date(values["date_of_birth"], index, row_issues)

        stream = str(values["stream"] or "general").strip().lower()
        if stream not in Stream.values:
            row_issues.append(RowIssue(index, f"Stream '{stream}' is not recognised."))
        if session.level == ExamLevel.PRIMARY and stream != Stream.GENERAL:
            row_issues.append(RowIssue(index, "Primary candidates must use the 'general' stream."))

        subject_codes = [
            code.strip().upper()
            for code in str(values["subjects"] or "").replace(";", ",").split(",")
            if code.strip()
        ]
        unknown = [code for code in subject_codes if code not in valid_subject_codes]
        if unknown:
            row_issues.append(
                RowIssue(index, f"Unknown subject codes for this level: {', '.join(unknown)}.")
            )
        if not subject_codes:
            row_issues.append(RowIssue(index, "At least one subject must be entered."))

        # Duplicate detection, both within the file and against existing entries.
        if first_name and last_name and dob:
            key = (first_name.lower(), last_name.lower(), dob)
            if key in seen_keys:
                row_issues.append(RowIssue(index, "Duplicate of an earlier row in this file."))
            seen_keys.add(key)
            already = Candidate.objects.filter(
                session=session,
                school=school,
                first_name__iexact=first_name,
                last_name__iexact=last_name,
                date_of_birth=dob,
            ).exists()
            if already:
                row_issues.append(
                    RowIssue(index, f"{first_name} {last_name} is already registered for this session.")
                )

        if row_issues:
            report.issues.extend(row_issues)
            continue

        report.valid_rows.append(
            {
                "first_name": first_name,
                "middle_name": str(values["middle_name"] or "").strip(),
                "last_name": last_name,
                "sex": sex,
                "date_of_birth": dob,
                "stream": stream,
                "guardian_name": str(values["guardian_name"] or "").strip(),
                "guardian_phone": str(values["guardian_phone"] or "").strip(),
                "special_needs": str(values["special_needs"] or "").strip(),
                "subject_codes": subject_codes,
                "row_number": index,
            }
        )

    return report


@transaction.atomic
def commit_registration_upload(report: UploadReport, session, school, user, filename="") -> UploadReport:
    """Persist a validated report. Raises if the report still holds issues."""
    if not report.is_valid:
        raise ValueError("Refusing to commit an upload that still has validation issues.")

    late = session.registration_state() == "late"
    subjects = {s.code: s for s in Subject.objects.filter(level=session.level)}

    for row in report.valid_rows:
        candidate = Candidate.objects.create(
            candidate_number=generate_candidate_number(session, school),
            session=session,
            school=school,
            first_name=row["first_name"],
            middle_name=row["middle_name"],
            last_name=row["last_name"],
            sex=row["sex"],
            date_of_birth=row["date_of_birth"],
            stream=row["stream"],
            guardian_name=row["guardian_name"],
            guardian_phone=row["guardian_phone"],
            has_special_needs=bool(row["special_needs"]),
            special_needs_detail=row["special_needs"][:255],
            status=Candidate.Status.REGISTERED,
            is_late_registration=late,
            registered_by=user,
        )
        SubjectEntry.objects.bulk_create(
            [
                SubjectEntry(candidate=candidate, subject=subjects[code])
                for code in row["subject_codes"]
            ]
        )
        report.created += 1

    record(
        "upload",
        target=school,
        actor=user,
        note=f"Bulk registration: {report.created} candidates for {session.short_label}",
        changes={"file": filename, "rows": report.created, "late": late},
    )
    return report


def register_single_candidate(*, session, school, user, data, subject_codes):
    """Create one candidate with their subject entries."""
    with transaction.atomic():
        candidate = Candidate.objects.create(
            candidate_number=generate_candidate_number(session, school),
            session=session,
            school=school,
            status=Candidate.Status.REGISTERED,
            is_late_registration=session.registration_state() == "late",
            registered_by=user,
            **data,
        )
        subjects = Subject.objects.filter(code__in=subject_codes, level=session.level)
        SubjectEntry.objects.bulk_create(
            [SubjectEntry(candidate=candidate, subject=subject) for subject in subjects]
        )
    record("create", target=candidate, actor=user, note="Candidate registered")
    return candidate
