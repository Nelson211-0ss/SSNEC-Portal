"""Progression guidance: a transparent rules engine over published results.

Every verdict carries the reasons behind it. A candidate told they do not
qualify for a programme can see precisely which requirement they missed, which
is both fairer and far easier for the Council to defend than a score from an
opaque model.
"""

from dataclasses import dataclass, field

from apps.guidance.models import Programme, Scholarship
from apps.results.models import SubjectResult


@dataclass
class Match:
    programme: Programme
    qualifies: bool
    reasons_met: list = field(default_factory=list)
    reasons_failed: list = field(default_factory=list)
    margin: int = 0  # points to spare; negative means points short

    @property
    def is_near_miss(self) -> bool:
        return not self.qualifies and len(self.reasons_failed) == 1


def evaluate_programme(result, subject_points: dict, programme: Programme) -> Match:
    """Check one candidate result against one programme's requirements."""
    match = Match(programme=programme, qualifies=True)
    candidate = result.candidate

    if programme.entry_level != candidate.session.level:
        match.qualifies = False
        match.reasons_failed.append("Programme admits from a different examination level.")
        return match

    if not result.is_pass:
        match.qualifies = False
        match.reasons_failed.append("An overall pass is required.")

    if programme.required_stream and programme.required_stream != candidate.stream:
        match.qualifies = False
        match.reasons_failed.append(
            f"Requires the {programme.required_stream} stream; candidate sat {candidate.stream}."
        )
    elif programme.required_stream:
        match.reasons_met.append(f"Stream requirement ({programme.required_stream}) met.")

    if programme.max_points is not None:
        match.margin = programme.max_points - result.total_points
        if result.total_points > programme.max_points:
            match.qualifies = False
            match.reasons_failed.append(
                f"Requires {programme.max_points} points or better; candidate has {result.total_points}."
            )
        else:
            match.reasons_met.append(
                f"Aggregate {result.total_points} meets the {programme.max_points}-point cut-off."
            )

    if programme.min_average_mark is not None:
        if result.average_mark < programme.min_average_mark:
            match.qualifies = False
            match.reasons_failed.append(
                f"Requires an average of {programme.min_average_mark}%; candidate has {result.average_mark}%."
            )
        else:
            match.reasons_met.append(f"Average mark {result.average_mark}% meets the minimum.")

    if programme.accepted_divisions:
        if result.division not in programme.accepted_divisions:
            match.qualifies = False
            match.reasons_failed.append(
                f"Accepts {', '.join(programme.accepted_divisions)}; candidate achieved {result.division}."
            )
        else:
            match.reasons_met.append(f"{result.division} is accepted.")

    for requirement in programme.subject_requirements.select_related("subject"):
        points = subject_points.get(requirement.subject.code)
        if points is None:
            match.qualifies = False
            match.reasons_failed.append(
                f"{requirement.subject.name} is required but was not sat."
            )
        elif points > requirement.maximum_points:
            match.qualifies = False
            match.reasons_failed.append(
                f"{requirement.subject.name} requires at least {requirement.minimum_grade}."
            )
        else:
            match.reasons_met.append(
                f"{requirement.subject.name} meets the {requirement.minimum_grade} minimum."
            )

    return match


def subject_points_for(result) -> dict:
    """Map subject code → points for a candidate's uncancelled results."""
    rows = SubjectResult.objects.filter(
        candidate=result.candidate, is_cancelled=False
    ).select_related("subject")
    return {row.subject.code: (row.points if row.points is not None else 99) for row in rows}


def recommend_programmes(result, limit=None):
    """Rank programmes for a candidate: eligible first, then near misses.

    Returns (eligible, near_misses). Eligible programmes are ordered by how
    comfortably the candidate clears the cut-off, so the strongest fits lead.
    """
    points = subject_points_for(result)
    programmes = (
        Programme.objects.filter(is_active=True, entry_level=result.candidate.session.level)
        .select_related("institution")
        .prefetch_related("subject_requirements__subject")
    )

    matches = [evaluate_programme(result, points, programme) for programme in programmes]
    eligible = sorted(
        (m for m in matches if m.qualifies), key=lambda m: (-m.margin, m.programme.name)
    )
    near_misses = [m for m in matches if m.is_near_miss]

    if limit:
        eligible = eligible[:limit]
        near_misses = near_misses[:limit]
    return eligible, near_misses


def recommend_scholarships(result):
    """Scholarships whose stated criteria the candidate satisfies."""
    candidate = result.candidate
    if not result.is_pass:
        return []

    qualifying = []
    scholarships = Scholarship.objects.filter(
        is_active=True, entry_level=candidate.session.level
    ).prefetch_related("restricted_to_states")

    for scholarship in scholarships:
        if scholarship.max_points is not None and result.total_points > scholarship.max_points:
            continue
        if scholarship.restricted_to_sex and scholarship.restricted_to_sex != candidate.sex:
            continue
        states = list(scholarship.restricted_to_states.all())
        if states and candidate.school.county.state not in states:
            continue
        qualifying.append(scholarship)
    return qualifying
