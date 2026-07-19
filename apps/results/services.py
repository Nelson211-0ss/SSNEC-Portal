"""Grading, batch review, and publication services."""

from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.audit.services import record
from apps.candidates.models import Candidate
from apps.exams.models import Subject
from apps.results.models import (
    CandidateResult,
    ResultBatch,
    SubjectResult,
)

MARKS_COLUMNS = ["candidate_number", "subject_code", "mark"]


@dataclass
class MarksIssue:
    row_number: int
    message: str


@dataclass
class MarksReport:
    total_rows: int = 0
    valid_rows: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    saved: int = 0

    @property
    def is_valid(self) -> bool:
        return not self.issues and bool(self.valid_rows)


def parse_marks_workbook(file_obj, session) -> MarksReport:
    """Validate a marks upload against registered candidates and their entries."""
    from openpyxl import load_workbook

    report = MarksReport()
    workbook = load_workbook(file_obj, read_only=True, data_only=True)
    sheet = workbook.active
    rows = sheet.iter_rows(values_only=True)

    header = next(rows, None)
    if header is None:
        report.issues.append(MarksIssue(0, "The workbook is empty."))
        return report
    normalised = [str(h or "").strip().lower().replace(" ", "_") for h in header]
    if normalised[: len(MARKS_COLUMNS)] != MARKS_COLUMNS:
        report.issues.append(
            MarksIssue(1, f"Unexpected columns. Expected: {', '.join(MARKS_COLUMNS)}.")
        )
        return report

    candidates = {
        c.candidate_number: c
        for c in Candidate.objects.filter(session=session).only("id", "candidate_number", "status")
    }
    subjects = {s.code: s for s in Subject.objects.filter(level=session.level)}
    entries = set(
        Candidate.objects.filter(session=session)
        .values_list("candidate_number", "subject_entries__subject__code")
    )
    seen = set()

    for index, raw in enumerate(rows, start=2):
        if raw is None or all(cell in (None, "") for cell in raw):
            continue
        report.total_rows += 1
        number = str(raw[0] or "").strip().upper()
        code = str(raw[1] or "").strip().upper()
        mark_value = raw[2]

        candidate = candidates.get(number)
        if candidate is None:
            report.issues.append(
                MarksIssue(index, f"No candidate '{number}' is registered for this session.")
            )
            continue
        subject = subjects.get(code)
        if subject is None:
            report.issues.append(MarksIssue(index, f"Unknown subject code '{code}'."))
            continue
        if (number, code) not in entries:
            report.issues.append(
                MarksIssue(index, f"{number} was not entered for {code}.")
            )
            continue
        if (number, code) in seen:
            report.issues.append(MarksIssue(index, f"Duplicate row for {number} / {code}."))
            continue
        seen.add((number, code))

        try:
            mark = Decimal(str(mark_value))
        except Exception:
            report.issues.append(MarksIssue(index, f"Mark '{mark_value}' is not a number."))
            continue
        if mark < 0 or mark > subject.max_mark:
            report.issues.append(
                MarksIssue(index, f"Mark {mark} is outside 0-{subject.max_mark} for {code}.")
            )
            continue

        report.valid_rows.append({"candidate": candidate, "subject": subject, "mark": mark})

    return report


@transaction.atomic
def commit_marks_upload(report: MarksReport, session, user, filename="") -> ResultBatch:
    """Stage validated marks into a draft batch awaiting approval."""
    if not report.is_valid:
        raise ValueError("Refusing to commit a marks upload that still has issues.")

    reference = f"{session.short_label.replace(' ', '-')}-{timezone.now():%Y%m%d%H%M%S}"
    batch = ResultBatch.objects.create(
        session=session,
        reference=reference,
        source_filename=filename[:255],
        row_count=len(report.valid_rows),
        uploaded_by=user,
        status=ResultBatch.Status.DRAFT,
    )

    scheme = session.grading_scheme
    for row in report.valid_rows:
        band = scheme.band_for(row["mark"]) if scheme else None
        SubjectResult.objects.update_or_create(
            candidate=row["candidate"],
            subject=row["subject"],
            defaults={
                "batch": batch,
                "raw_mark": row["mark"],
                "grade": band.grade if band else "",
                "points": band.points if band else None,
                "is_pass": band.is_pass if band else False,
            },
        )
        report.saved += 1

    record(
        "upload",
        target=batch,
        actor=user,
        note=f"Marks staged for {session.short_label}",
        changes={"file": filename, "rows": report.saved},
    )
    return batch


def submit_batch(batch: ResultBatch, user) -> ResultBatch:
    batch.status = ResultBatch.Status.SUBMITTED
    batch.submitted_at = timezone.now()
    batch.save(update_fields=["status", "submitted_at"])
    record("update", target=batch, actor=user, note="Batch submitted for approval")
    return batch


class ApprovalError(Exception):
    """Raised when an approval would violate separation of duties."""


def approve_batch(batch: ResultBatch, user) -> ResultBatch:
    """Approve a submitted batch.

    The uploader may not approve their own batch. Two people must touch every
    set of national results before they can be published.
    """
    if batch.status != ResultBatch.Status.SUBMITTED:
        raise ApprovalError("Only a submitted batch can be approved.")
    if batch.uploaded_by_id == user.pk:
        raise ApprovalError(
            "The officer who uploaded a batch cannot approve it. A second approver is required."
        )
    batch.status = ResultBatch.Status.APPROVED
    batch.approved_by = user
    batch.approved_at = timezone.now()
    batch.save(update_fields=["status", "approved_by", "approved_at"])
    record("approve", target=batch, actor=user, note="Result batch approved")
    return batch


def reject_batch(batch: ResultBatch, user, note: str) -> ResultBatch:
    batch.status = ResultBatch.Status.REJECTED
    batch.review_note = note
    batch.save(update_fields=["status", "review_note"])
    record("reject", target=batch, actor=user, note=note)
    return batch


@transaction.atomic
def compute_candidate_result(candidate: Candidate) -> CandidateResult:
    """Recompute a candidate's aggregate from their current subject results."""
    scheme = candidate.session.grading_scheme
    if scheme is None:
        raise ValueError(f"{candidate.session} has no grading scheme attached.")

    rows = list(
        SubjectResult.objects.filter(candidate=candidate, is_cancelled=False).select_related("subject")
    )
    result, _ = CandidateResult.objects.get_or_create(
        candidate=candidate, defaults={"scheme": scheme}
    )
    result.scheme = scheme

    if not rows:
        result.subjects_counted = 0
        result.total_marks = 0
        result.total_points = 0
        result.average_mark = 0
        result.division = ""
        result.is_pass = False
        result.save()
        return result

    total_marks = sum((row.raw_mark for row in rows), Decimal("0"))
    total_points = sum(row.points or 0 for row in rows)
    counted = len(rows)
    passed = sum(1 for row in rows if row.is_pass)

    result.subjects_counted = counted
    result.total_marks = total_marks
    result.total_points = total_points
    result.average_mark = (total_marks / counted).quantize(Decimal("0.01"))

    division = scheme.division_for(total_points, counted, subjects_passed=passed)
    result.division = division.name if division else "Ungraded"
    result.is_pass = division.is_pass if division else False

    if candidate.status == Candidate.Status.DISQUALIFIED:
        result.status = CandidateResult.Status.CANCELLED
        result.is_pass = False
    result.save()
    return result


@transaction.atomic
def publish_batch(batch: ResultBatch, user) -> int:
    """Publish an approved batch: grade, chain the hash, release to candidates.

    Returns the number of candidate results published.
    """
    if batch.status != ResultBatch.Status.APPROVED:
        raise ApprovalError("Only an approved batch can be published.")

    previous = (
        ResultBatch.objects.filter(status=ResultBatch.Status.PUBLISHED)
        .exclude(pk=batch.pk)
        .order_by("-published_at")
        .first()
    )
    batch.previous_hash = previous.content_hash if previous else ""
    batch.content_hash = batch.compute_content_hash()
    batch.status = ResultBatch.Status.PUBLISHED
    batch.published_at = timezone.now()
    batch.save(update_fields=["previous_hash", "content_hash", "status", "published_at"])

    affected = (
        Candidate.objects.filter(subject_results__batch=batch).distinct().select_related("session")
    )
    published = 0
    for candidate in affected:
        result = compute_candidate_result(candidate)
        if result.status == CandidateResult.Status.PROVISIONAL:
            result.publish()
            published += 1

    record(
        "publish",
        target=batch,
        actor=user,
        note=f"Published {published} candidate results",
        changes={"content_hash": batch.content_hash, "previous_hash": batch.previous_hash},
    )
    return published
