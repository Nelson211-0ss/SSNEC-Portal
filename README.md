# SSNEC Portal

Examination management and student registration for the **South Sudan National Examinations Council**, under the Ministry of General Education and Instruction.

Covers the two national examinations in the 8-4-4 system:

| Level | Examination |
|---|---|
| Primary 8 | Primary Leaving Examination (Certificate of Primary Education) |
| Senior 4 | South Sudan Certificate of Secondary Education (SSCSE) |

---

## ⚠️ Before you publish any real results

The grading bands, division cut-offs and subject lists loaded by `seed_reference_data` are **provisional placeholders**. They were not taken from a Council circular.

Every grading scheme is created with `requires_official_signoff=True`, and the portal shows a warning banner on any session using one. Before a real result is graded:

1. Obtain the current grading circular from the Council.
2. Correct the grade bands, division rules and subject codes in the admin.
3. Clear the `requires_official_signoff` flag on each scheme.

Grading rules are versioned per session, so historical results keep the bands they were graded under.

---

## Stack

Django 5.2 · PostgreSQL · HTMX · server-rendered templates.

The frontend is deliberately server-rendered with a ~50 KB HTMX file rather than an SPA. Schools open this over intermittent, metered connections; page weight is a real cost borne by a county education office on a shared phone.

## Getting started

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows;  source .venv/bin/activate on Unix
pip install -r requirements.txt

cp .env.example .env            # then edit it

python manage.py migrate
python manage.py seed_reference_data   # states, counties, subjects, provisional schemes
python manage.py seed_demo_data        # optional: demo schools, candidates, published results
python manage.py runserver
```

Demo accounts (development only — the command refuses to run with `DEBUG=False`):

| Username | Role |
|---|---|
| `admin` | System administrator |
| `ministry` | Ministry administrator |
| `exams.officer` | Examinations officer — uploads marks |
| `results.approver` | Results approver — second pair of eyes |
| `state.ces` | State education officer (Central Equatoria) |
| `county.juba` | County education officer (Juba) |
| `school.juba`, `school.rumbek` | School administrators |

Password for all: `demo-password-1234`

## Layout

```
config/            settings, root URLs, dashboard and audit browser
apps/
  accounts/        users, roles, data scoping
  audit/           append-only audit log and its middleware
  geography/       states, counties, payams + seed commands
  schools/         school registration and ministry approval
  candidates/      registration, bulk upload, amendments
  exams/           sessions, subjects, centres, allocation, malpractice
  results/         grading engine, batch approval, publication, public checker
  guidance/        institutions, programmes, scholarships, rules engine
```

## What it does

**Registration** — school self-registration with ministry approval; single and bulk candidate registration from an offline Excel template; whole-file validation before anything is written; automatic candidate numbering; duplicate detection; amendment requests that require ministry approval.

**Examinations** — sessions with registration windows and late-entry handling; centre designation and automatic seat allocation; printable attendance registers and candidate slips; malpractice case tracking.

**Results** — marks upload validated against actual subject entries; grading via versioned, data-driven schemes; two-person approval before publication; hash-chained batches so post-publication tampering is detectable; public result checking by candidate number plus PIN; QR certificate verification.

**Analytics** — pass rates by state, county, school, subject and sex; best-performing schools and candidates; automatic flagging of schools where fewer than half of candidates passed.

**Guidance** — a transparent rules engine matching results against published programme entry requirements and scholarship criteria. Every verdict lists the requirements met and missed. This is deliberately not a model: a learner told they do not qualify deserves a reason they can read and contest.

## Security

- Argon2id password hashing; 12-character minimum with Django's validator suite
- Role-based access **plus** row-level scoping on every candidate and school query — a school administrator changing an identifier in a URL gets a 404, not another school's data (covered by tests)
- Append-only audit log; access to candidate records is itself logged
- Separation of duties: the officer who uploads a result batch cannot approve it
- Published batches are SHA-256 hash-chained; the batch page reports a mismatch if marks change after publication
- Result PINs stored hashed and never recoverable — only replaceable
- Public result checker rate limited per IP, with identical responses for an unknown candidate number and a wrong PIN, so numbers cannot be enumerated
- Production security headers (HSTS, secure cookies, SSL redirect) switch on automatically when `DEBUG=False`
- Admin moved off its default URL

Run the tests:

```bash
python manage.py test
```

## Before going live

- [ ] Confirm grading bands and subject codes against the Council circular
- [ ] Replace the placeholder county list with the ministry's full gazetteer
- [ ] Set a real `DJANGO_SECRET_KEY`; set `DJANGO_DEBUG=False`
- [ ] Move to PostgreSQL; configure encrypted off-site backups and **test a restore**
- [ ] Add Redis + Celery for large uploads, PDF generation and SMS batches
- [ ] Integrate an SMS gateway — higher reach than email in South Sudan
- [ ] Reconsider two-factor authentication for ministry and school-admin accounts — it was removed by request, so a stolen or shared password is currently sufficient to reach candidate data
- [ ] Independent penetration test before the first national results release
- [ ] Document the data retention policy and lawful basis for processing minors' data

## Not yet built

Payments and fee reconciliation (mobile money), SMS notifications, PDF certificate generation, the remark/appeal workflow beyond its data model, and an offline-first mobile app. The models for fees, remarks and malpractice exist; the workflows around them do not.
