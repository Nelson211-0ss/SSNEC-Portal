"""Create a working demo: schools, users, candidates, marks and a published session.

Development and training only. The command refuses to run when DEBUG is off,
because the accounts it creates have known passwords.
"""

import random
from datetime import date, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.candidates.models import Candidate, SubjectEntry
from apps.exams.models import ExamCentre, ExamLevel, ExamSession, Stream, Subject
from apps.geography.models import County
from apps.guidance.models import Institution, Programme, Scholarship, SubjectRequirement
from apps.results.models import CandidateResult, GradingScheme, ResultBatch, SubjectResult
from apps.results.services import approve_batch, publish_batch, submit_batch
from apps.schools.models import School

DEMO_PASSWORD = "demo-password-1234"

FIRST_NAMES_F = ["Aluel", "Nyakuoth", "Achol", "Nyandeng", "Poni", "Aciek", "Rebecca", "Sarah", "Adau", "Nyibol"]
FIRST_NAMES_M = ["Majok", "Deng", "Garang", "Lado", "Wani", "Chol", "Peter", "James", "Bol", "Riek"]
LAST_NAMES = ["Deng", "Majok", "Garang", "Lado", "Wani", "Chol", "Kiir", "Machar", "Akol", "Malong"]


class Command(BaseCommand):
    help = "Create demonstration schools, users, candidates and published results."

    def add_arguments(self, parser):
        parser.add_argument("--candidates", type=int, default=60, help="Candidates per school.")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "Refusing to run with DEBUG off. This command creates accounts with known passwords."
            )
        if not County.objects.exists():
            raise CommandError("Run `manage.py seed_reference_data` first.")

        random.seed(42)
        per_school = options["candidates"]

        # --- Schools -------------------------------------------------------
        specs = [
            ("CES-001", "Juba Model Secondary School", "Juba", School.Ownership.GOVERNMENT, True),
            ("CES-002", "Nyakuron Secondary School", "Juba", School.Ownership.PRIVATE, True),
            ("LAK-001", "Rumbek Secondary School", "Rumbek Centre", School.Ownership.GOVERNMENT, True),
            ("WES-001", "Yambio Girls Secondary", "Yambio", School.Ownership.FAITH_BASED, False),
        ]
        schools = []
        for code, name, county_name, ownership, is_centre in specs:
            county = County.objects.filter(name=county_name).first() or County.objects.first()
            school, _ = School.objects.update_or_create(
                code=code,
                defaults={
                    "name": name, "level": School.Level.SECONDARY, "ownership": ownership,
                    "county": county, "status": School.Status.APPROVED,
                    "is_exam_centre": is_centre, "centre_code": f"C-{code}",
                    "centre_capacity": 200, "head_teacher": "Head Teacher",
                    "contact_phone": "+211900000000",
                },
            )
            schools.append(school)
        self.stdout.write(self.style.SUCCESS(f"Schools: {len(schools)}"))

        # --- Users ---------------------------------------------------------
        accounts = [
            ("ministry", Role.MINISTRY_ADMIN, {}),
            ("exams.officer", Role.EXAMS_OFFICER, {}),
            ("results.approver", Role.RESULTS_APPROVER, {}),
            ("state.ces", Role.STATE_OFFICER, {"state": schools[0].county.state}),
            ("county.juba", Role.COUNTY_OFFICER, {"county": schools[0].county}),
            ("school.juba", Role.SCHOOL_ADMIN, {"school": schools[0]}),
            ("school.rumbek", Role.SCHOOL_ADMIN, {"school": schools[2]}),
        ]
        for username, role, extra in accounts:
            user, created = User.objects.get_or_create(
                username=username, defaults={"role": role, **extra}
            )
            if created:
                user.set_password(DEMO_PASSWORD)
                user.first_name = username.split(".")[0].title()
                user.last_name = "Demo"
                user.save()

        if not User.objects.filter(username="admin").exists():
            admin = User.objects.create_superuser("admin", "admin@example.com", DEMO_PASSWORD)
            admin.role = Role.SUPER_ADMIN
            admin.save()
        self.stdout.write(self.style.SUCCESS(f"Users: {User.objects.count()} (password: {DEMO_PASSWORD})"))

        # --- Sessions ------------------------------------------------------
        scheme = GradingScheme.objects.filter(level="secondary").first()
        today = date.today()

        past = ExamSession.objects.update_or_create(
            year=today.year - 1, level=ExamLevel.SECONDARY,
            defaults={
                "registration_opens": today - timedelta(days=420),
                "registration_closes": today - timedelta(days=390),
                "exam_starts": today - timedelta(days=300),
                "exam_ends": today - timedelta(days=280),
                "grading_scheme": scheme, "status": ExamSession.Status.MARKING,
                "registration_fee": 5000,
            },
        )[0]
        current = ExamSession.objects.update_or_create(
            year=today.year, level=ExamLevel.SECONDARY,
            defaults={
                "registration_opens": today - timedelta(days=20),
                "registration_closes": today + timedelta(days=25),
                "late_registration_closes": today + timedelta(days=40),
                "exam_starts": today + timedelta(days=120),
                "grading_scheme": scheme, "status": ExamSession.Status.REGISTRATION_OPEN,
                "registration_fee": 5000, "late_registration_fee": 7500,
            },
        )[0]

        core = list(Subject.objects.filter(level=ExamLevel.SECONDARY, is_core=True))
        science = list(Subject.objects.filter(level=ExamLevel.SECONDARY, stream=Stream.SCIENCE))
        arts = list(Subject.objects.filter(level=ExamLevel.SECONDARY, stream=Stream.ARTS))

        # --- Candidates ----------------------------------------------------
        for session in (past, current):
            for school in schools:
                centre = None
                if school.is_exam_centre:
                    centre = ExamCentre.objects.get_or_create(
                        session=session, school=school, defaults={"capacity": 200}
                    )[0]

                existing = Candidate.objects.filter(session=session, school=school).count()
                # The (name, date of birth) uniqueness constraint is real, and a
                # small name pool collides quickly — vary the birth date by index.
                for index in range(existing + 1, per_school + 1):
                    sex = random.choice(["M", "F"])
                    stream = random.choice([Stream.SCIENCE, Stream.ARTS])
                    born = date(session.year - 18, (index % 12) + 1, (index % 28) + 1)
                    candidate = Candidate.objects.create(
                        candidate_number=f"S{session.year}/{school.code}/{index:04d}",
                        session=session, school=school, centre=centre,
                        first_name=random.choice(FIRST_NAMES_F if sex == "F" else FIRST_NAMES_M),
                        last_name=random.choice(LAST_NAMES), sex=sex,
                        date_of_birth=born,
                        stream=stream, status=Candidate.Status.REGISTERED, fee_paid=True,
                    )
                    subjects = core + random.sample(science if stream == Stream.SCIENCE else arts, 3)
                    SubjectEntry.objects.bulk_create(
                        [SubjectEntry(candidate=candidate, subject=s) for s in subjects]
                    )
        self.stdout.write(self.style.SUCCESS(f"Candidates: {Candidate.objects.count()}"))

        # --- Marks for the past session, taken through the full workflow ----
        officer = User.objects.get(username="exams.officer")
        approver = User.objects.get(username="results.approver")
        ministry = User.objects.get(username="ministry")

        if not ResultBatch.objects.filter(session=past).exists():
            batch = ResultBatch.objects.create(
                session=past, reference=f"DEMO-{past.year}-SSCSE",
                source_filename="demo-marks.xlsx", uploaded_by=officer,
            )
            rows = []
            for candidate in Candidate.objects.filter(session=past).prefetch_related(
                "subject_entries__subject"
            ):
                # A school-level ability offset, so analytics show real variation.
                offset = {s.code: o for s, o in zip(schools, [8, 2, -4, 5])}.get(
                    candidate.school.code, 0
                )
                for entry in candidate.subject_entries.all():
                    mark = max(5, min(98, int(random.gauss(58 + offset, 15))))
                    band = scheme.band_for(mark)
                    rows.append(
                        SubjectResult(
                            candidate=candidate, subject=entry.subject, batch=batch,
                            raw_mark=mark, grade=band.grade, points=band.points,
                            is_pass=band.is_pass,
                        )
                    )
            SubjectResult.objects.bulk_create(rows)
            batch.row_count = len(rows)
            batch.save(update_fields=["row_count"])

            submit_batch(batch, officer)
            approve_batch(batch, approver)
            published = publish_batch(batch, ministry)

            past.status = ExamSession.Status.RESULTS_PUBLISHED
            past.results_published_at = timezone.now()
            past.save(update_fields=["status", "results_published_at"])
            self.stdout.write(self.style.SUCCESS(f"Published results: {published}"))

        # --- Progression pathways ------------------------------------------
        if not Programme.objects.exists():
            juba = Institution.objects.create(name="University of Juba", kind=Institution.Kind.UNIVERSITY)
            upper_nile = Institution.objects.create(
                name="Upper Nile University", kind=Institution.Kind.UNIVERSITY
            )
            tvet = Institution.objects.create(
                name="Juba Technical Institute", kind=Institution.Kind.TVET
            )

            english = Subject.objects.get(code="ENG", level=ExamLevel.SECONDARY)
            maths = Subject.objects.get(code="MAT", level=ExamLevel.SECONDARY)
            biology = Subject.objects.get(code="BIO", level=ExamLevel.SECONDARY)

            medicine = Programme.objects.create(
                institution=juba, name="Bachelor of Medicine", entry_level="secondary",
                required_stream=Stream.SCIENCE, max_points=10,
                accepted_divisions=["Division I"], capacity=60,
                description="Highly competitive. Sciences required.",
            )
            SubjectRequirement.objects.create(
                programme=medicine, subject=biology, minimum_grade="A", maximum_points=1
            )
            SubjectRequirement.objects.create(
                programme=medicine, subject=english, minimum_grade="C", maximum_points=3
            )

            engineering = Programme.objects.create(
                institution=juba, name="Bachelor of Engineering", entry_level="secondary",
                required_stream=Stream.SCIENCE, max_points=14,
                accepted_divisions=["Division I", "Division II"], capacity=80,
            )
            SubjectRequirement.objects.create(
                programme=engineering, subject=maths, minimum_grade="B", maximum_points=2
            )

            Programme.objects.create(
                institution=upper_nile, name="Bachelor of Education", entry_level="secondary",
                max_points=22, accepted_divisions=["Division I", "Division II", "Division III"],
                capacity=150, description="Open to all streams.",
            )
            Programme.objects.create(
                institution=tvet, name="Diploma in Building Construction", entry_level="secondary",
                max_points=28, capacity=100,
                description="Practical route; accepts a wide range of results.",
            )

            Scholarship.objects.create(
                name="Girls in Science Bursary", provider="Ministry of General Education",
                entry_level="secondary", max_points=14, restricted_to_sex="F",
                details="Full tuition for female candidates entering science programmes.",
                closing_date=date.today() + timedelta(days=90),
            )
            Scholarship.objects.create(
                name="National Merit Award", provider="Council", entry_level="secondary",
                max_points=8, details="Awarded to the strongest candidates nationally.",
                closing_date=date.today() + timedelta(days=60),
            )

        self.stdout.write(
            self.style.WARNING(
                f"\nDemo data ready. Sign in as any of: admin, ministry, exams.officer, "
                f"results.approver, state.ces, county.juba, school.juba, school.rumbek\n"
                f"Password for all: {DEMO_PASSWORD}"
            )
        )

        # Issue one PIN so the public result checker can be tried immediately.
        sample = (
            CandidateResult.objects.filter(status=CandidateResult.Status.PUBLISHED)
            .select_related("candidate")
            .first()
        )
        if sample:
            pin = sample.issue_pin()
            self.stdout.write(
                self.style.SUCCESS(
                    f"\nTry the public result checker at /check-result/ with:\n"
                    f"  Candidate number: {sample.candidate.candidate_number}\n"
                    f"  PIN:              {pin}\n"
                    f"And certificate verification at /verify/ with code: {sample.verification_code}"
                )
            )
