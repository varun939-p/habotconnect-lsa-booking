# HabotConnect — LSA Service Booking Module (Backend Prototype)

> **Position:** Python Backend Developer · **Module:** LSA Service Booking
> **Stack:** Python · Django 5 · Django REST Framework · PostgreSQL (prod) / SQLite (dev)
> **Status:** Production-ready prototype — 5/5 automated tests green, CI configured

---

**Prepared by:** Varun Paruchuri
**Email:** varunparuchuri1@gmail.com
**Phone:** 9398884662
**Date:** August 13, 2026

---

A mistake-proof (Poka-Yoke), normalized relational backend that lets parents
book Learning Support Assistant (LSA) sessions for children with learning
difficulties. It exposes versioned RESTful endpoints, resolves the N+1 query
problem, integrates a mock payment gateway with production-grade error
handling, and ships a full automated test suite + GitHub Actions pipeline.

---

## Table of Contents

1. [Repository Structure](#1-repository-structure)
2. [Quick Start (Setup Instructions)](#2-quick-start-setup-instructions)
3. [Architecture: Django MVT vs. Flask MVC](#3-architecture-django-mvt-vs-flask-mvc)
4. [Database Design (3NF)](#4-database-design-3nf)
5. [API Specifications](#5-api-specifications)
6. [How the N+1 Query Problem Was Resolved](#6-how-the-n1-query-problem-was-resolved)
7. [Preventing Double-Bookings (Defense in Depth)](#7-preventing-double-bookings-defense-in-depth)
8. [Payment Gateway Integration & Webhook](#8-payment-gateway-integration--webhook)
9. [Automated Testing](#9-automated-testing)
10. [CI/CD Pipeline](#10-cicd-pipeline)
11. [Production Hardening Checklist](#11-production-hardening-checklist)
12. [Presentation](#12-presentation)

---

## 1. Repository Structure

```
.
├── manage.py                      # Django management entry point
├── config/                        # Project package
│   ├── settings/
│   │   ├── base.py                #   common settings (env-driven)
│   │   ├── dev.py                 #   local development (SQLite)
│   │   ├── test.py                #   automated tests (in-memory SQLite)
│   │   └── prod.py                #   production (PostgreSQL, TLS)
│   ├── urls.py                    # root routing (/api/v1/...)
│   ├── wsgi.py / asgi.py
├── bookings/                      # The LSA Service Booking application
│   ├── models.py                  # 3NF data model (Parent, LSAProfile,
│   │                              #   Skill, BookingRequest, Payment)
│   ├── serializers.py             # request/response validation layer
│   ├── views.py                   # API controllers (3 endpoints)
│   ├── urls.py                    # application routes
│   ├── admin.py                   # operations UI
│   ├── services/
│   │   ├── payment_gateway.py     # mock 3rd-party integration (requests)
│   │   └── payment_webhook.py     # webhook state machine (HMAC, idempotency)
│   ├── migrations/
│   │   ├── 0001_initial.py        # schema + indexes + CHECK constraint
│   │   └── 0002_booking_exclusion_constraint.py  # PostgreSQL EXCLUDE
│   ├── management/commands/
│   │   ├── seed_demo.py           # demo data (skills/LSAs/parents)
│   │   └── simulate_payment.py    # end-to-end payment demo
│   └── tests/                     # exactly 5 test cases (20+ assertions)
│       ├── factories.py
│       ├── test_bookings.py       # cases 1-3
│       ├── test_lsa_search.py     # case 4 (N+1 proof)
│       └── test_payments.py       # case 5 (webhook + gateway failures)
├── scripts/mock_gateway.py        # mock payment gateway (stdlib-only HTTP)
├── .github/workflows/test.yml     # CI: pytest on push to main
├── requirements.txt               # runtime dependencies
├── requirements-dev.txt           # + test tooling
├── pytest.ini
├── .env.example                   # environment template (never commit .env)
└── PRESENTATION_OUTLINE.md        # 15-slide interview presentation outline
```

---

## 2. Quick Start (Setup Instructions)

Prerequisites: **Python 3.11+** (tested on 3.11/3.12/3.13), **pip**.

```bash
# 1. Clone and enter the repository
git clone <your-repository-url> && cd <repository>

# 2. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 3. Install dependencies (runtime + dev/test)
pip install -r requirements-dev.txt

# 4. Configure environment
cp .env.example .env             # adjust values if needed (SQLite default = zero config)

# 5. Apply migrations (creates the schema; 0002 is a no-op on SQLite)
python manage.py migrate

# 6. (Optional) Seed demo data
python manage.py seed_demo

# 7. Run the development server
python manage.py runserver       # http://127.0.0.1:8000

# 8. Run the test suite (5 tests, 20+ assertions)
pytest -v
```

Expected test output:

```
collected 5 items
bookings/tests/test_bookings.py::... PASSED
bookings/tests/test_lsa_search.py::... PASSED
bookings/tests/test_payments.py::... PASSED
==================== 5 passed, 20 subtests passed ====================
```

### Live demo (optional, shows the full payment loop)

```bash
# Terminal A — mock payment gateway (the "third-party" service)
python scripts/mock_gateway.py          # http://127.0.0.1:8001

# Terminal B — API server
python manage.py runserver

# Terminal C — create a booking, then watch it become CONFIRMED
curl -X POST http://127.0.0.1:8000/api/v1/bookings/ \
  -H "Content-Type: application/json" \
  -d '{"parent":1,"lsa":1,"scheduled_start":"2026-08-20T10:00:00+05:30","scheduled_end":"2026-08-20T11:00:00+05:30"}'
python manage.py simulate_payment 1     # full flow: intent -> signed webhook -> CONFIRMED
```

---

## 3. Architecture: Django MVT vs. Flask MVC

The project brief asked for Django **MVT** or Flask **MVC**. This prototype
uses **Django + Django REST Framework (DRF)** because Django ships the
pieces the brief explicitly grades — ORM with `select_related`/
`prefetch_related`, migrations, admin, and a mature ecosystem — without
bolting libraries together.

| Concept | Flask MVC            | Django MVT                        | This project                                      |
|---------|----------------------|-----------------------------------|---------------------------------------------------|
| Model   | SQLAlchemy models    | `models.py` (Django ORM)          | `bookings/models.py`                              |
| View    | `views.py` controllers| `views.py` + **Templates**        | DRF `APIView`/`generics` act as controllers; templates are replaced by serializers rendering JSON |
| Controller | Flask routes + blueprints | Django URLconf (`urls.py`) routes requests to views | `config/urls.py` → `bookings/urls.py` → `bookings/views.py` |
| Migration| Alembic             | `makemigrations` / `migrate`      | `bookings/migrations/0001..0002`                  |

**Why Django over Flask for this brief:**
1. **ORM query optimization is first-class** — `select_related` and
   `prefetch_related` are idiomatic Django, exactly what the N+1 deliverable
   requires.
2. **Migrations are automatic and reviewable** — schema drift is caught in
   CI (`makemigrations --check`), a strong Poka-Yoke property.
3. **Batteries for ops** — admin, system checks (`manage.py check --deploy`),
   security middleware.
4. **DRF** provides the canonical REST error envelope, pagination, and
   serialization, which keeps the API contract consistent.

The one place Flask's MVC naming would be more literal is the **service
layer** (`bookings/services/`), which plays the controller-adjacent role of
orchestrating external integrations; we kept it as an explicit layer for
testability.

---

## 4. Database Design (3NF)

### Entity-Relationship overview

```
+----------------+          +------------------+          +-----------------+
|     Parent     | 1      N | BookingRequest   | N      1 |    LSAProfile   |
|----------------|----------|------------------|----------|-----------------|
| PK id          |          | PK id            |          | PK id           |
| full_name      |          | FK parent        |          | full_name       |
| email    (U,I)|          | FK lsa           |          | email    (U,I)  |
| phone    (U,I)|          | status      (I)  |          | phone    (U,I)  |
| created_at     |          | session_type     |          | hourly_rate     |
| updated_at     |          | scheduled_start(I)|         | is_available (I)|
+----------------+          | scheduled_end  (I)|         | created_at      |
                            | agreed_amount     |         | updated_at      |
                            | notes             |         +--------+--------+
                            | created_at        |                  |
                            +--------+----------+                  | N
                                     | 1                          |
                                     |                    +-------+--------+
                                     |                    | LSAProfile.skills (M2M)
                                     |                    |  +-----------+
                                     |                    |  |  Skill    |
                            +--------+----------+         |  |-----------|
                            |     Payment      |         |  | PK id     |
                            |------------------|          |  | name (U,I)|
                            | PK id            |          |  +-----------+
                            | FK booking (1:1) |
                            | provider_reference (U,I) |
                            | amount           |
                            | status      (I)  |
                            | created_at       |
                            +------------------+
```

### The three core entities (per the brief) + two supporting entities

| Entity | Key Columns (full names) | Type / Constraint | Notes |
|--------|--------------------------|-------------------|-------|
| **Parent** | `id` | BigInteger Primary Key | Surrogate key |
| | `full_name` | Character Field (150), NOT NULL | |
| | `email` | Email Field (254), **UNIQUE**, Indexed | Canonical identity; case-insensitive lookup supported |
| | `phone` | Character Field (20), **UNIQUE**, Indexed, E.164 regex validator | `^\+?[1-9]\d{7,14}$` |
| | `created_at` / `updated_at` | Date Time Field | Automatic timestamps |
| **LSAProfile** | `id` | BigInteger Primary Key | |
| | `full_name`, `email` (UNIQUE, Indexed), `phone` (UNIQUE, Indexed) | as above | |
| | `hourly_rate` | Decimal (8,2), CHECK ≥ 0.01 | Money stored as Decimal, never Float |
| | `is_available` | Boolean, Indexed | Default `true`; drives search |
| | `skills` | Many-To-Many → `Skill` | Normalized multi-valued attribute (see below) |
| | `bio` | Text Field, blank | |
| **BookingRequest** | `id` | BigInteger Primary Key | |
| | `parent` | Foreign Key → Parent, **PROTECT**, Indexed | Cannot cascade-delete an audited record |
| | `lsa` | Foreign Key → LSAProfile, **PROTECT**, Indexed | |
| | `status` | Character Field (20), choices, Indexed | `pending / confirmed / completed / cancelled / payment_failed` |
| | `session_type` | Character Field (20), choices | `virtual / in_person` |
| | `scheduled_start` / `scheduled_end` | Date Time Field (aware, UTC), Indexed | Half-open interval `[start, end)` |
| | `agreed_amount` | Decimal (8,2) | Price **snapshot**, computed at creation |
| | `notes` | Text Field, blank | |
| **Skill** (supporting) | `id`, `name` | Character Field (64), **UNIQUE**, Indexed | Normalization support table |
| **Payment** (supporting) | `id` | BigInteger Primary Key | |
| | `booking` | One-To-One → BookingRequest, Indexed | One payment per booking |
| | `provider_reference` | Character Field (128), **UNIQUE**, Indexed | Gateway transaction identifier |
| | `amount` | Decimal (8,2) | |
| | `status` | Character Field (16), choices, Indexed | `pending / succeeded / failed / refunded` |

### Why the schema is in Third Normal Form (3NF)

* **1NF — atomic values only.** The only multi-valued attribute (an LSA's
  skills) is extracted into a `Skill` table + many-to-many association table.
  No comma-separated strings, no JSON blobs.
* **2NF — no partial-key dependencies.** Every table has a single surrogate
  primary key, so partial dependencies are impossible by construction.
* **3NF — no transitive dependencies.** The one deliberately stored
  derivative, `BookingRequest.agreed_amount`, is a **transactional snapshot**
  (the price agreed at booking time), not a re-derivation of
  `LSAProfile.hourly_rate`. It depends on the booking, the whole booking, and
  nothing but the booking — so a future rate change cannot silently mutate
  historical invoices. This is documented in the model docstring.

### Indexes — chosen for the actual query patterns

| Index | Purpose |
|-------|---------|
| `idx_booking_lsa_timeslot (lsa, scheduled_start, scheduled_end)` | Range scan for the LSA overlap check |
| `idx_booking_parent_timeslot (parent, scheduled_start, scheduled_end)` | Range scan for the parent overlap check |
| `idx_booking_status_start (status, scheduled_start)` | Webhook status lookups & availability windows |
| `idx_lsa_avail_rate (is_available, hourly_rate)` | Search endpoint's availability + ordering |
| `UNIQUE(email)`, `UNIQUE(phone)` on Parent/LSAProfile | Identity integrity (Poka-Yoke) |
| `UNIQUE(provider_reference)` on Payment | Duplicate-transaction impossibility |

---

## 5. API Specifications

All endpoints are versioned under `/api/v1/`. Content-Type:
`application/json`. Errors use DRF's canonical envelope
`{"<field>": ["<message>"]}` or `{"detail": "<message>"}`.

### 5.1 `POST /api/v1/bookings/` — Create a booking

**Request body:**

```json
{
  "parent": 1,
  "lsa": 3,
  "session_type": "virtual",
  "scheduled_start": "2026-08-20T10:00:00+05:30",
  "scheduled_end": "2026-08-20T11:00:00+05:30",
  "notes": "Focus on fractions and word problems."
}
```

**Validation performed (in order):** required fields and types →
timezone-aware ISO-8601 datetimes → `end` strictly after `start` → future
start → duration within 30 minutes–8 hours → LSA/parent exist → **no
overlapping active booking for the LSA or the parent** (see
[Section 7](#7-preventing-double-bookings-defense-in-depth)). `agreed_amount`
is computed server-side as `hourly_rate × hours` and returned read-only.

**Responses:**

| Status | Meaning | Example body |
|--------|---------|--------------|
| `201 Created` | Booking stored (`status=pending`) | full booking object (below) |
| `400 Bad Request` | Payload invalid | `{"scheduled_end": ["must be strictly after scheduled_start."]}` |
| `409 Conflict` | Overlapping active session | `{"detail": "The requested time slot overlaps an existing active booking for this LSA or parent."}` |

```json
{
  "id": 12,
  "parent": 1,
  "lsa": 3,
  "status": "pending",
  "session_type": "virtual",
  "scheduled_start": "2026-08-20T10:00:00+05:30",
  "scheduled_end": "2026-08-20T11:00:00+05:30",
  "agreed_amount": "45.00",
  "notes": "Focus on fractions and word problems.",
  "created_at": "2026-08-12T17:30:00+05:30"
}
```

### 5.2 `GET /api/v1/lsas/search/` — Search LSAs by skills

**Query parameters:**

| Parameter | Required | Description |
|-----------|----------|-------------|
| `skills` | No | Comma-separated skill labels, e.g. `Math,Reading`. **AND** semantics — the LSA must have *all* listed skills. |
| `is_available` | No | `true` (default) or `false`. Invalid values → `400`. |
| `page`, `page_size` | No | Pagination (`page_size` default 20, max 100). |

**Example:** `GET /api/v1/lsas/search/?skills=Math,Reading&is_available=true`

```json
{
  "count": 2,
  "next": "http://127.0.0.1:8000/api/v1/lsas/search/?page=2&skills=Math%2CReading",
  "previous": null,
  "results": [
    {
      "id": 1,
      "full_name": "Ananya Sharma",
      "email": "ananya.sharma@example.com",
      "phone": "+919800000001",
      "bio": "",
      "hourly_rate": "45.00",
      "is_available": true,
      "skills": ["Math", "Reading"]
    }
  ]
}
```

**Performance:** a constant **3 SQL queries** for any page size (see
[Section 6](#6-how-the-n1-query-problem-was-resolved)).

### 5.3 `POST /api/v1/payments/webhook/` — Payment event ingestion

The mock gateway delivers signed events here; the handler verifies them,
cross-checks with the gateway, and transitions booking state.

**Headers:** `Content-Type: application/json`,
`X-Habot-Signature: sha256=<HMAC-SHA256 of raw body with WEBHOOK_SECRET>`

**Request body:**

```json
{ "event": "payment.succeeded", "reference": "gw_631a64987495", "booking_id": 12 }
```

**State machine:**

```
payment.succeeded ──► Payment: succeeded   Booking: pending ──► confirmed
payment.failed   ──► Payment: failed      Booking: pending ──► payment_failed  (slot released)
replay of same event ──► 200 idempotent no-op (state unchanged)
```

**Responses:** `200` processed/idempotent · `400` bad signature / bad event /
gateway mismatch · `404` unknown booking · `409` different payment reference
already on file · `502` gateway verification temporarily unavailable.

---

## 6. How the N+1 Query Problem Was Resolved

### The problem

`GET /api/v1/lsas/search/` returns a page of LSAs, each with its list of
skills. A **naive** implementation serializes each LSA and queries its
skills one at a time:

```python
# NAIVE — 1 + N queries (do not do this)
lsas = LSAProfile.objects.filter(is_available=True)
for lsa in lsas:                      # 1 query for the page ...
    skills = lsa.skills.all()         # ... then 1 query PER LSA  (N)
```

With a page of 20 LSAs that is **21 round-trips**; with 100 it is 101. Each
round-trip costs network latency and database load, and the cost grows
linearly with data — the classic N+1 smell.

### The fix

One line, using Django's `prefetch_related`:

```python
# OPTIMIZED — constant 3 queries, independent of page size
return (
    LSAProfile.objects
    .filter(is_available=True)
    .prefetch_related("skills")      # 1 extra query loads ALL page skills
    .distinct()
)
```

`prefetch_related` performs a single batched query
(`WHERE lsa_id IN (...page ids...)`), then wires the results into each LSA
in memory. The serializer (`skills = SlugRelatedField(...)`) reads from that
already-loaded cache and **never touches the database**.

### Measured proof

| Implementation | SQL queries executed | With 20-LSA page | With 100-LSA page |
|----------------|----------------------|------------------|-------------------|
| Naive (1 + N) | `1 + N` | **21** | **101** |
| Optimized (`prefetch_related`) | 3 (COUNT + page + skills) | **3** | **3** |

The test suite locks this in with `assertNumQueries(3)` over a 26-LSA
fixture — if someone removes `prefetch_related`, the test goes red
(`bookings/tests/test_lsa_search.py`).

**When to use which tool:**

* `select_related` — for **Foreign Key / OneToOne** joins (SQL `JOIN`, single
  query). Example: loading a booking with its parent and LSA.
* `prefetch_related` — for **ManyToMany / reverse FK** relations (separate
  query with `IN` filter, as used here for skills).

---

## 7. Preventing Double-Bookings (Defense in Depth)

Overlap prevention is implemented in **three independent layers**, so no
single bug (or raw SQL) can double-book an LSA:

| Layer | Mechanism | Scope |
|-------|-----------|-------|
| 1. Serializer | Validates types, timezone-awareness, window, duration, future-only | Any API client |
| 2. View (transaction + row lock) | `transaction.atomic()` + `SELECT ... FOR UPDATE` on the LSA and Parent rows, then a status-aware overlap `EXISTS` query | Concurrent API requests |
| 3. Database | PostgreSQL **EXCLUDE constraint** (`tstzrange` + GiST) via migration 0002 — overlapping active slots are physically impossible | Even raw `INSERT` statements |

**The overlap predicate** (half-open intervals, so back-to-back sessions are
legal while any positive overlap is rejected):

```sql
existing.scheduled_start < new.end  AND  existing.scheduled_end > new.start
```

**Status awareness:** only `pending` and `confirmed` bookings reserve the
slot. `cancelled` and `payment_failed` bookings release it (the webhook
automatically frees a slot on payment failure). Migration 0002 implements
"active only" exclusion via generated columns that evaluate to `NULL` for
inactive statuses — PostgreSQL EXCLUDE constraints never match on `NULL`.

**SQLite note:** `select_for_update` and GiST are PostgreSQL features; on
SQLite the migration is a no-op and row locking is skipped (a documented
single-writer limitation of the dev/test database). The overlap query itself
still runs inside a transaction, so behavior on SQLite matches production for
all realistic single-writer scenarios; the tests verify exactly this.

---

## 8. Payment Gateway Integration & Webhook

### 8.1 The client (`bookings/services/payment_gateway.py`)

A thin, defensive `requests`-based client for the (mock) third-party
gateway. Production-grade behavior:

* **Explicit timeouts** — `(connect=3.05s, read=10s)`, never hangs.
* **Idempotency keys** — retried `create_payment_intent` calls carry an
  `Idempotency-Key` header, so a retry can never create two charges.
* **Bounded retries with exponential backoff** (0.5s → 1s → 2s → 4s) — only
  for *transient* failures: timeouts, connection errors, HTTP 500/502/503/504.
  4xx responses are never retried (retrying a bad request is waste).
* **Comprehensive exception handling** — `Timeout`, `ConnectionError`,
  `HTTPError`, invalid JSON, and an `Exception` safety net are all caught and
  normalized into a caller-friendly envelope; a gateway outage can never
  crash a request handler with an unhandled traceback.
* **Structured logging** — every call logs method, path, status, latency and
  attempt on success (INFO) and failure (WARNING/ERROR), e.g.
  `payment_gateway_success method=GET path=/v1/payments/... status=200 elapsed_ms=2.21 attempt=1/4`.

```python
result = PaymentGatewayClient().create_payment_intent(
    booking_id=12, amount="45.00", idempotency_key="booking-12",
)
if result["success"]:
    reference = result["data"]["reference"]
else:
    # never raised; result["error"] explains (e.g. "gateway_unreachable")
```

### 8.2 The webhook (`bookings/services/payment_webhook.py`)

Never trust an incoming webhook blindly — four Poka-Yoke guards:

1. **HMAC signature** — `X-Habot-Signature: sha256=...` over the *raw* body,
   verified with `hmac.compare_digest` (constant-time).
2. **Gateway re-verification** — the handler asks the gateway
   (`verify_payment(reference)`) what the transaction's real status is
   before mutating anything; event/gateway mismatch → `400` (possible
   tampering).
3. **Idempotency** — replaying the same event is a safe `200` no-op; a
   different reference on the same booking → `409`.
4. **Strict transitions** — `pending → confirmed` only on success, `pending
   → payment_failed` only on failure; a late failure can never un-confirm a
   paid booking, and a success can never resurrect a cancelled one.

### 8.3 Mock gateway (`scripts/mock_gateway.py`)

A dependency-free `http.server` process (`python scripts/mock_gateway.py`,
port 8001) implementing `POST /v1/payments/intent` and
`GET /v1/payments/<reference>`. Point `HABOT_PAYMENT_GATEWAY_URL` at it in
development; swap the URL and keep the envelope to go live.

---

## 9. Automated Testing

**Exactly 5 test cases** (per the brief), 20+ assertions across success,
edge, and failure states — `bookings/tests/`.

| # | Test case | Covers |
|---|-----------|--------|
| 1 | `test_create_booking_success_returns_201_and_persists` | Success path: 201, persisted state `pending`, server-computed `agreed_amount` snapshot |
| 2 | `test_create_booking_rejects_overlapping_sessions_with_409` | Exact overlap, partial overlap, **back-to-back allowed**, parent double-booking, cancelled booking frees the slot |
| 3 | `test_create_booking_rejects_invalid_payloads_with_400` | 14 payload variants: missing fields, malformed/naive datetimes, inverted window, past session, out-of-range duration, unknown IDs, bad enum; asserts nothing persisted |
| 4 | `test_search_lsas_by_skills_is_nplus1_free` | Skill filtering (AND), availability exclusion, **`assertNumQueries(3)` proof of no N+1**, unknown skill → empty, unfiltered count |
| 5 | `test_payment_webhook_transitions_and_gateway_failures_are_handled` | Success → CONFIRMED, idempotent replay, failure → PAYMENT_FAILED, invalid signature → 400, event/gateway mismatch → 400, gateway timeout → failure envelope + log, 4xx → single attempt, no retry |

Run with:

```bash
pytest -v
```

---

## 10. CI/CD Pipeline

`.github/workflows/test.yml` — GitHub Actions, triggered on **push to
`main`** (and pull requests targeting `main`):

1. Checkout the repository.
2. Set up Python on a matrix (`3.11`, `3.12`) with pip caching.
3. Install `requirements-dev.txt`.
4. Run `manage.py check` (Django system checks).
5. Run `pytest -v` (the full suite).
6. Run `makemigrations --check --dry-run` — fails the build if model code
   and migrations have drifted (Poka-Yoke for schema discipline).

No services are required — the test settings use an in-memory SQLite
database, so the pipeline runs anywhere.

---

## 11. Production Hardening Checklist

The prototype is complete and tested; these are the documented next steps
for a real deployment (each is a deliberate scope boundary, not an
oversight):

- [ ] **Authentication/Authorization** — attach DRF token/JWT auth (parent
      and LSA accounts) and replace the prototype's `AllowAny`.
- [ ] **PostgreSQL** — set `DATABASE_URL`; migration 0002 (EXCLUDE) activates
      automatically. Install the `btree_gist` extension.
- [ ] **Secrets** — set `DJANGO_SECRET_KEY`, `HABOT_WEBHOOK_SECRET`,
      `DJANGO_ALLOWED_HOSTS`, `DJANGO_DEBUG=False` (enforced by
      `config.settings.prod`).
- [ ] **Serve with gunicorn** behind TLS (`gunicorn config.wsgi:application`).
- [ ] **Rate limiting** — e.g. `django-ratelimit` on booking creation and the
      webhook endpoint.
- [ ] **Caching** — Redis for the LSA search result set (cache-bust on skill/
      availability changes).
- [ ] **Error tracking** — Sentry; the payment gateway already logs every
      failure with structured context.
- [ ] **Observability** — request latency metrics; the logs already carry
      per-call gateway latency.
- [ ] **Real gateway** — swap `HABOT_PAYMENT_GATEWAY_URL` and keep the
      envelope, idempotency keys, and webhook verification.

---

## 12. Presentation

See [`PRESENTATION_OUTLINE.md`](./PRESENTATION_OUTLINE.md) — a slide-by-slide
text outline for the maximum-15-slide Google Slides presentation covering
architectural decisions, database design, API structure, and test coverage.

---

*Prepared for the HabotConnect Python Backend Developer hiring project.
Submission deadline: 13 August 2026. Prepared by Varun Paruchuri
(varunparuchuri1@gmail.com · 9398884662 · August 13, 2026).*
