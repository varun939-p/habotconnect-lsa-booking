# Presentation Outline — LSA Service Booking Module

> **Prepared by:** Varun Paruchuri · **Email:** varunparuchuri1@gmail.com
> **Phone:** 9398884662 · **Date:** August 13, 2026
> **Format:** Google Slides · **Maximum:** 15 slides (this outline uses all 15)
> **Repo:** _your public GitHub/GitLab link_ · **Demo commands:** `pytest -v`,
> `python manage.py simulate_payment 1`

Every table entry below uses full forms (no unexplained abbreviations) and
should be created with **Wrap Text enabled** for full visibility, per the
submission guidelines.

---

## Slide 1 — Title

**Title:** LSA Service Booking — Production-Ready Backend Prototype

- **Prepared by:** Varun Paruchuri
- **Email:** varunparuchuri1@gmail.com
- **Phone:** 9398884662
- **Date:** August 13, 2026
- Role applied for: Python Backend Developer
- Company: HabotConnect · Date: 13 August 2026
- Repository link + one-line summary of the build

**Speaker notes:** 30-second intro. "This is a complete, tested backend for
the LSA Service Booking module: normalized schema, optimized queries,
RESTful endpoints, a mocked payment gateway with production-grade error
handling, and a CI pipeline. Everything shown here is in the repository and
every test is green."

---

## Slide 2 — Agenda

1. Project goals and how they map to HabotConnect's values
2. Requirements analysis and assumptions
3. Framework choice: Django Model-View-Template (MVT) vs. Flask Model-View-Controller (MVC)
4. Database design and Third Normal Form (3NF)
5. Mistake-proofing (Poka-Yoke) design
6. RESTful Application Programming Interface (API) design
7. Query optimization: resolving the N+1 problem
8. Payment integration and webhook state machine
9. Automated testing and Continuous Integration / Continuous Deployment (CI/CD)
10. Risks, next steps, questions

**Speaker notes:** Set expectations: 15 minutes of presentation, live demo,
then questions. Emphasize "every claim in this deck is backed by a test."

---

## Slide 3 — Why This Project Matters (Values Alignment)

- HabotConnect connects parents with Learning Support Assistants (LSAs) for
  children with learning difficulties — reliable data flow is a safety issue
- The brief rewards: independent analysis, structured solutions, and
  mistake-proof systems enforced by design, not by human memory
- "Quiet Management" culture: this deliverable must work without supervision
  — hence self-verifying artifacts (tests, CI, migrations checks)
- Reality-mimicking simulation: the module is a slice of the real product

**Speaker notes:** Tie the technical choices back to company values —
especially Poka-Yoke (Japanese: "mistake-proofing"), which is the thread
running through every layer of this build.

---

## Slide 4 — Requirements Analysis & Assumptions

- Deliverables from the brief (mapped to implementation):
  - Three-entity relational schema (Parent, LSA Profile, Booking Request)
  - Two RESTful endpoints (`/api/v1/bookings/`, `/api/v1/lsas/search/`)
  - Mock third-party integration via the `requests` library
  - At least 5 automated test cases + GitHub Actions workflow
  - Technical documentation (this repo's README)
- Additional outcome required by the brief: **Payment entity** and
  **webhook endpoint** that transitions booking states — implemented as
  `/api/v1/payments/webhook/`
- Assumptions made explicit:
  - No authentication in prototype scope (flagged for production)
  - Skills are a normalized multi-valued attribute → support table added
  - Time slots are half-open intervals `[start, end)` — back-to-back sessions
    are legal, any positive overlap is a collision
  - Sessions: minimum 30 minutes, maximum 8 hours, future-only, timezone-aware

**Speaker notes:** Interviewers love explicit assumptions. This slide shows
you read the brief closely (including the payment/webhook outcome) and made
defensible engineering calls where the brief was ambiguous.

---

## Slide 5 — Framework Choice: Django MVT vs. Flask MVC

| Aspect | Flask MVC | Django MVT (chosen) |
|--------|-----------|---------------------|
| Object-Relational Mapping (ORM) | SQLAlchemy (bring-your-own) | Integrated Django ORM |
| Query optimization tools | `joinedload` / `selectinload` | `select_related` / `prefetch_related` |
| Schema migrations | Alembic (extra library) | Built-in `makemigrations` / `migrate` |
| Admin / operations UI | Not included | Built-in |
| System checks | Not included | `manage.py check` |
| REST framework | Flask-RESTful (add-on) | Django REST Framework (DRF) |

**Why Django:** the brief explicitly grades ORM query efficiency and
migrations; Django provides both as first-class, idiomatic features. DRF
adds the canonical REST error envelope and pagination.

**Speaker notes:** This is the "explain your technical choices" slide.
Mention that the one concept borrowed from MVC is a thin service layer
(`bookings/services/`) for external integrations, kept for testability.

---

## Slide 6 — Architecture Overview

```
HTTP clients (web/mobile)            Mock Payment Gateway (port 8001)
        │                                        ▲
        ▼                                        │ requests + timeouts + retries
┌─────────────────────── config/urls.py ──────────────────────┐
│  /api/v1/  ─►  bookings/urls.py                             │
│                                                             │
│  views.py        serializers.py      services/              │
│  (controllers)   (validation)        payment_gateway.py     │
│  - booking create                   payment_webhook.py      │
│  - LSA search                                               │
│  - payment webhook                                          │
│                                                             │
│  models.py  (Django ORM)   migrations/  admin.py            │
└──────────────────────────┬──────────────────────────────────┘
                           ▼
              Database (PostgreSQL in production,
              SQLite in development and tests)
```

- Layered: URL routing → controllers (views) → validation (serializers) →
  domain logic (services) → persistence (models)
- Configuration split by environment: `dev`, `test`, `prod`
- Every external call goes through one seam (`PaymentGatewayClient`)

**Speaker notes:** Walk the diagram top-to-bottom. Emphasize the single seam
for third-party integration and the environment-split settings.

---

## Slide 7 — Database Design: Entities & Relationships

Entity-Relationship (ER) overview (reproduce the ASCII diagram from the
README):

- **Parent** 1—N **Booking Request** N—1 **LSA Profile**
- **LSA Profile** N—M **Skill** (association table)
- **Booking Request** 1—1 **Payment**

Key relationship decisions:

- Foreign Keys use `on_delete=PROTECT` on bookings → the database refuses to
  cascade-delete audited business records
- `Payment.booking` is One-To-One with a globally unique
  `provider_reference` → duplicate transactions are impossible at the schema
  level
- Skills extracted into a `Skill` table (normalization, see next slide)

**Speaker notes:** Keep this slide visual. The point: relationships are
enforced by the database, not by convention.

---

## Slide 8 — Third Normal Form (3NF) & Indexing

- **First Normal Form (1NF):** every attribute is atomic; skills are stored
  in their own table, not in comma-separated columns
- **Second Normal Form (2NF):** single surrogate primary keys everywhere →
  no partial-key dependencies
- **Third Normal Form (3NF):** no transitive dependencies; `agreed_amount`
  is a transactional price snapshot, not a re-derivation of the LSA's
  current rate (rate changes cannot mutate past invoices)

Indexes mirror query patterns:

| Index (full name) | Supports |
|-------------------|----------|
| `idx_booking_lsa_timeslot` (lsa, scheduled_start, scheduled_end) | LSA overlap check |
| `idx_booking_parent_timeslot` (parent, scheduled_start, scheduled_end) | Parent overlap check |
| `idx_booking_status_start` (status, scheduled_start) | Webhook lookups |
| `idx_lsa_avail_rate` (is_available, hourly_rate) | Search ordering |
| `UNIQUE (email)`, `UNIQUE (phone)`, `UNIQUE (provider_reference)` | Identity and transaction integrity |

**Speaker notes:** Explain why normalization was worth a support table:
"filter by skill" becomes a fast indexed join instead of a text-scan, and
duplicate/typo'd skill labels become impossible.

---

## Slide 9 — Poka-Yoke: Mistake-Proofing by Design

The brief asks for systems that protect data integrity "through robust
design rather than human memory". Inventory of the mechanisms:

| Layer | Mechanism |
|-------|-----------|
| Database | NOT NULL, UNIQUE, Foreign Keys with PROTECT, CHECK (`end > start`), PostgreSQL EXCLUDE constraint for time-slot collisions |
| API | Strict serializer validation (types, timezone-aware datetimes, window, duration bounds, enum values) |
| Concurrency | `SELECT ... FOR UPDATE` row locks inside transactions for booking creation |
| Webhook | HMAC signature verification, gateway re-verification, idempotent replays, strict state transitions |
| Repository | `.env` git-ignored, `makemigrations --check` in CI (schema drift fails the build) |

**Speaker notes:** This is the thesis slide — tie everything back to
HabotConnect's values. Give the concrete example: even a raw Structured
Query Language (SQL) insert bypassing the API cannot create overlapping
active bookings.

---

## Slide 10 — RESTful API Design

- Versioned namespace: `/api/v1/`
- Stateless, resource-oriented, proper status codes

| Endpoint (full form) | Method | Purpose | Success status |
|----------------------|--------|---------|----------------|
| `/api/v1/bookings/` | POST | Create a booking request | 201 Created |
| `/api/v1/lsas/search/` | GET | Search available LSAs by skills | 200 OK |
| `/api/v1/payments/webhook/` | POST | Ingest payment events | 200 OK |

- Error contract is canonical: field errors as `{"field": ["message"]}`,
  general errors as `{"detail": "message"}`
- `409 Conflict` (not `400`) for double-booking — semantically correct
- ISO-8601 timezone-aware datetimes everywhere; storage in Coordinated
  Universal Time (UTC), rendering per client

**Speaker notes:** Briefly justify `409` for overlap (the request is valid
but conflicts with current state) — a small detail that signals REST
maturity.

---

## Slide 11 — POST /api/v1/bookings/ Deep Dive

Validation pipeline (each stage is independently testable):

1. Serializer: required fields, types, timezone awareness
2. Serializer: window sanity (`end > start`), future-only, 30 min–8 h
3. Serializer: `agreed_amount` snapshot = hourly_rate × hours
4. View (transaction): `SELECT ... FOR UPDATE` on LSA and Parent rows
5. View: overlap `EXISTS` query against active bookings only
6. Database: CHECK constraint + PostgreSQL EXCLUDE (final backstop)

Live demo (30 seconds): create a booking → `201`; re-post the same slot →
`409`; verify the booking row.

**Speaker notes:** This is the demo slide. Show the two curls from the
README. Explain that on SQLite the lock is a documented no-op but the
overlap query still runs in a transaction; PostgreSQL is the production
target where the exclusion constraint activates.

---

## Slide 12 — LSA Search & the N+1 Fix

The N+1 problem: one query for the page, then one query *per LSA* for its
skills → 1 + N queries.

The fix: `prefetch_related("skills")` loads every LSA's skills on the page in
a single batched query.

| Scenario | Naive implementation | Optimized (shipped) |
|----------|----------------------|---------------------|
| Page of 20 LSAs | 21 queries | 3 queries |
| Page of 100 LSAs | 101 queries | 3 queries |

- The 3 queries: pagination COUNT + LSA page + prefetched skills
- `select_related` vs `prefetch_related`: Foreign Key joins vs. Many-To-Many
  / reverse relations — both demonstrated in the README
- **Test-proof:** `assertNumQueries(3)` on a 26-LSA fixture; removing the
  prefetch turns the test red

**Speaker notes:** Show the code diff (naive vs. optimized) and the test
assertion. This is the deliverable most directly graded — make the numbers
memorable: 21 vs 3.

---

## Slide 13 — Payment Integration & Webhook

- `PaymentGatewayClient` (`requests`-based):
  - Explicit timeouts (connect 3.05 s, read 10 s)
  - Idempotency-Key headers → retries cannot double-charge
  - Bounded retries (3) with exponential backoff, transient errors only
  - Every failure caught and normalized into an envelope — never an
    unhandled exception; structured logging on success and failure
- Webhook state machine:

```
pending ──payment.succeeded──► confirmed
pending ──payment.failed────► payment_failed (slot released)
```

- Webhook guards: HMAC signature (constant-time), gateway re-verification,
  idempotent replays, strict transitions
- Mock gateway (`scripts/mock_gateway.py`) is dependency-free; swap the
  Uniform Resource Locator (URL) to go live

**Speaker notes:** Live demo `python manage.py simulate_payment 1`: intent
created → signed webhook delivered → booking transitions to confirmed.
Show the server log lines (gateway success with latency, webhook processed).

---

## Slide 14 — Automated Testing & CI/CD

Exactly 5 test cases, 20+ assertions (success, edge, failure):

| # | Test case (abbreviated) | Covers |
|---|-------------------------|--------|
| 1 | Booking creation success | 201, persisted state, computed amount |
| 2 | Overlap rejection | Exact/partial overlap, back-to-back allowed, parent double-booking, cancelled frees slot |
| 3 | Invalid payloads | 14 variants, all rejected with 400, nothing persisted |
| 4 | LSA search | Skill filtering + `assertNumQueries(3)` (N+1 proof) |
| 5 | Payment webhook + gateway | State transitions, idempotency, bad signature, gateway mismatch, timeout and 4xx envelopes |

Continuous Integration (CI) — `.github/workflows/test.yml`:

- Triggers: push to `main`, pull requests to `main`
- Matrix: Python 3.11 and 3.12, pip cache
- Steps: install → Django system checks → `pytest -v` →
  `makemigrations --check` (schema-drift guard)
- Zero services needed (in-memory SQLite test database)

**Speaker notes:** State it plainly: "5 tests, all green, in under 5
seconds, and the pipeline re-runs them on every push." Mention the
migration-drift check as an example of CI as a mistake-proofing tool.

---

## Slide 15 — Summary, Risks, Next Steps, Q&A

**What was delivered:** normalized schema (3NF), 3 RESTful endpoints,
N+1-free search, defense-in-depth double-booking prevention, mock gateway
integration with production-grade error handling, 5-test suite, CI/CD,
README, this presentation.

**Known scope boundaries (stated honestly):**

- Authentication/authorization not in prototype scope — flagged for
  production (JWT/token-based)
- SQLite development/testing; PostgreSQL required in production (exclusion
  constraints activate there)
- Rate limiting, caching, Sentry — documented in the README's production
  checklist

**Next steps:** authentication, real gateway integration, availability
calendar, notifications.

**Thank you — questions welcome.** Links: repository, README, presentation.

**Speaker notes:** End on the values: detail-obsessed, accountable,
self-verifying. The honest risk list is a strength — it shows
production-thinking without overclaiming.
