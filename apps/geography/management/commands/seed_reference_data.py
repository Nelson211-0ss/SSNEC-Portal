"""Load the reference data the portal cannot function without.

Geography and subjects are stable facts. The grading schemes loaded here are
PROVISIONAL: the band boundaries and division cut-offs must be confirmed
against the Council's own circulars before any result is published under them.
Each scheme is flagged `requires_official_signoff=True` and the portal shows a
warning on every session that uses one, until an officer clears the flag.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.exams.models import ExamLevel, Stream, Subject
from apps.geography.models import County, State
from apps.results.models import DivisionRule, GradeBand, GradingScheme

# The ten states and three administrative areas.
STATES = [
    ("Central Equatoria", "CES", State.Kind.STATE, "Equatoria"),
    ("Eastern Equatoria", "EES", State.Kind.STATE, "Equatoria"),
    ("Western Equatoria", "WES", State.Kind.STATE, "Equatoria"),
    ("Jonglei", "JON", State.Kind.STATE, "Greater Upper Nile"),
    ("Unity", "UNI", State.Kind.STATE, "Greater Upper Nile"),
    ("Upper Nile", "UPN", State.Kind.STATE, "Greater Upper Nile"),
    ("Warrap", "WRP", State.Kind.STATE, "Bahr el Ghazal"),
    ("Northern Bahr el Ghazal", "NBG", State.Kind.STATE, "Bahr el Ghazal"),
    ("Western Bahr el Ghazal", "WBG", State.Kind.STATE, "Bahr el Ghazal"),
    ("Lakes", "LAK", State.Kind.STATE, "Bahr el Ghazal"),
    ("Abyei", "ABY", State.Kind.ADMINISTRATIVE_AREA, ""),
    ("Greater Pibor", "PIB", State.Kind.ADMINISTRATIVE_AREA, ""),
    ("Ruweng", "RUW", State.Kind.ADMINISTRATIVE_AREA, ""),
]

# A representative county set. Extend from the ministry's own gazetteer —
# this is a starting point, not a complete list.
COUNTIES = {
    "CES": ["Juba", "Yei", "Kajo-Keji", "Terekeka", "Lainya", "Morobo"],
    "EES": ["Torit", "Magwi", "Kapoeta East", "Kapoeta North", "Kapoeta South", "Budi", "Ikotos", "Lafon"],
    "WES": ["Yambio", "Nzara", "Ezo", "Tambura", "Maridi", "Ibba", "Mvolo", "Mundri East", "Mundri West"],
    "JON": ["Bor South", "Twic East", "Duk", "Ayod", "Fangak", "Nyirol", "Uror", "Akobo", "Pochalla"],
    "UNI": ["Rubkona", "Guit", "Koch", "Leer", "Mayendit", "Panyijiar", "Mayom"],
    "UPN": ["Malakal", "Baliet", "Melut", "Renk", "Manyo", "Fashoda", "Panyikang", "Maiwut", "Longochuk", "Ulang", "Nasir", "Luakpiny"],
    "WRP": ["Kuajok", "Gogrial West", "Gogrial East", "Twic", "Tonj North", "Tonj East", "Tonj South"],
    "NBG": ["Aweil Centre", "Aweil East", "Aweil North", "Aweil South", "Aweil West"],
    "WBG": ["Wau", "Jur River", "Raga"],
    "LAK": ["Rumbek Centre", "Rumbek East", "Rumbek North", "Cueibet", "Wulu", "Yirol East", "Yirol West", "Awerial"],
    "ABY": ["Abyei"],
    "PIB": ["Pibor", "Gumuruk", "Verteth"],
    "RUW": ["Pariang", "Abiemnhom"],
}

PRIMARY_SUBJECTS = [
    ("ENG", "English", True, Stream.GENERAL),
    ("MAT", "Mathematics", True, Stream.GENERAL),
    ("SCI", "Integrated Science", True, Stream.GENERAL),
    ("SST", "Social Studies", True, Stream.GENERAL),
    ("CRE", "Religious Education", False, Stream.GENERAL),
    ("ART", "Creative Arts", False, Stream.GENERAL),
]

SECONDARY_SUBJECTS = [
    ("ENG", "English", True, Stream.GENERAL),
    ("MAT", "Mathematics", True, Stream.GENERAL),
    ("BIO", "Biology", False, Stream.SCIENCE),
    ("CHE", "Chemistry", False, Stream.SCIENCE),
    ("PHY", "Physics", False, Stream.SCIENCE),
    ("AGR", "Agriculture", False, Stream.SCIENCE),
    ("HIS", "History", False, Stream.ARTS),
    ("GEO", "Geography", False, Stream.ARTS),
    ("CRS", "Christian Religious Education", False, Stream.ARTS),
    ("IRS", "Islamic Religious Education", False, Stream.ARTS),
    ("COM", "Commerce", False, Stream.ARTS),
    ("ICT", "Computer Studies", False, Stream.GENERAL),
]

# PROVISIONAL bands — confirm against the Council circular before use.
PROVISIONAL_BANDS = [
    ("A", 80, 100, 1, "Excellent", True),
    ("B", 70, 79, 2, "Very good", True),
    ("C", 60, 69, 3, "Good", True),
    ("D", 50, 59, 4, "Satisfactory", True),
    ("E", 40, 49, 5, "Pass", True),
    ("F", 0, 39, 6, "Fail", False),
]

# name, min points, max points, min subjects counted, min subjects PASSED, is_pass, order
PROVISIONAL_DIVISIONS = [
    ("Division I", 4, 12, 4, 4, True, 1),
    ("Division II", 13, 20, 4, 4, True, 2),
    ("Division III", 21, 28, 4, 3, True, 3),
    ("Division IV", 29, 34, 4, 2, True, 4),
    ("Fail", 0, 999, 0, 0, False, 5),
]


class Command(BaseCommand):
    help = "Load states, counties, subjects and provisional grading schemes."

    @transaction.atomic
    def handle(self, *args, **options):
        for name, code, kind, region in STATES:
            State.objects.update_or_create(
                code=code, defaults={"name": name, "kind": kind, "region": region}
            )
        self.stdout.write(self.style.SUCCESS(f"States and areas: {State.objects.count()}"))

        for state_code, counties in COUNTIES.items():
            state = State.objects.get(code=state_code)
            for index, county_name in enumerate(counties, start=1):
                County.objects.update_or_create(
                    code=f"{state_code}-{index:02d}",
                    defaults={"name": county_name, "state": state},
                )
        self.stdout.write(self.style.SUCCESS(f"Counties: {County.objects.count()}"))

        for code, name, is_core, stream in PRIMARY_SUBJECTS:
            Subject.objects.update_or_create(
                code=code,
                level=ExamLevel.PRIMARY,
                defaults={"name": name, "is_core": is_core, "stream": stream},
            )
        for code, name, is_core, stream in SECONDARY_SUBJECTS:
            Subject.objects.update_or_create(
                code=code,
                level=ExamLevel.SECONDARY,
                defaults={"name": name, "is_core": is_core, "stream": stream},
            )
        self.stdout.write(self.style.SUCCESS(f"Subjects: {Subject.objects.count()}"))

        for level in (ExamLevel.PRIMARY, ExamLevel.SECONDARY):
            scheme, _ = GradingScheme.objects.update_or_create(
                level=level,
                effective_from_year=2024,
                defaults={
                    "name": f"Provisional {level} grading scheme",
                    "requires_official_signoff": True,
                    "notes": (
                        "PROVISIONAL. Bands and division cut-offs are placeholders and must be "
                        "confirmed against the Council's published circular before any result is "
                        "graded or released under this scheme."
                    ),
                },
            )
            for grade, low, high, points, remark, is_pass in PROVISIONAL_BANDS:
                GradeBand.objects.update_or_create(
                    scheme=scheme,
                    grade=grade,
                    defaults={
                        "min_mark": low,
                        "max_mark": high,
                        "points": points,
                        "remark": remark,
                        "is_pass": is_pass,
                    },
                )
            for name, low, high, min_subjects, min_passed, is_pass, order in PROVISIONAL_DIVISIONS:
                DivisionRule.objects.update_or_create(
                    scheme=scheme,
                    name=name,
                    defaults={
                        "min_points": low,
                        "max_points": high,
                        "min_subjects": min_subjects,
                        "min_subjects_passed": min_passed,
                        "is_pass": is_pass,
                        "order": order,
                    },
                )

        self.stdout.write(self.style.SUCCESS(f"Grading schemes: {GradingScheme.objects.count()}"))
        self.stdout.write(
            self.style.WARNING(
                "\nGrading bands loaded are PROVISIONAL placeholders. Confirm them against the "
                "Council's official circular, then clear `requires_official_signoff` on each "
                "scheme before publishing any results."
            )
        )
