"""
Database models for the LSA (Learning Support Assistant) Service Booking module.

Schema design goals
-------------------
1. Third Normal Form (3NF):
   - First Normal Form (1NF):  every attribute holds a single scalar value;
     multi-valued attributes (e.g. an LSA's skills) are extracted into their
     own table with an association table.
   - Second Normal Form (2NF):  every non-key column depends on the *whole*
     primary key (no composite-key partial dependencies -- every table here
     has a single surrogate primary key, so this is satisfied by design).
   - Third Normal Form (3NF):  no transitive dependencies.  ``agreed_amount``
     is stored on the booking as a *price snapshot* -- it is a fact about the
     booking transaction itself, not a re-derived value, so it does not
     create a transitive dependency on ``LSAProfile.hourly_rate``.
2. Poka-Yoke (mistake-proofing) at the database layer: every constraint that
   can be expressed in SQL is expressed in SQL (NOT NULL, UNIQUE, CHECK,
   Foreign Keys, and a PostgreSQL EXCLUDE constraint for time-slot
   collisions -- see migrations/0002).
3. Strict data types and indexes that mirror the actual query patterns
   (lookups by e-mail/phone, availability filtering, time-range overlap
   checks, and the LSA search endpoint).

Entities
--------
* ``Parent``          -> a parent/caregiver who books sessions.
* ``LSAProfile``      -> a Learning Support Assistant who delivers sessions.
* ``Skill``           -> a normalized skill label (many-to-many with LSA).
* ``BookingRequest``  -> a requested session between a Parent and an LSA.
* ``Payment``         -> the payment record that drives the booking state
                         machine through the webhook endpoint.

Why a separate ``Skill`` entity?
    Skills are a *multi-valued attribute* of an LSA.  Storing them in a
    comma-separated column or JSON array would violate 1NF (repeating
    groups) and would make "filter by skill" queries slow and error-prone.
    A normalized ``Skill`` table plus a many-to-many association table keeps
    the schema in 3NF and lets the database use a proper index for skill
    filtering.  This is the standard relational answer to the problem.

Why ``on_delete=PROTECT`` on bookings?
    A booking is an auditable business record.  Silently cascading-deleting
    parents/LSAs would destroy the audit trail and orphan payments, so the
    database refuses the delete; operational workflows must archive or
    cancel explicitly instead.
"""
from decimal import Decimal

from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q

# E.164-compatible phone pattern: optional leading '+', 8-15 digits.
PHONE_REGEX = r"^\+?[1-9]\d{7,14}$"

# Minimum and maximum session duration, enforced at validation time.
MIN_SESSION_MINUTES = 30
MAX_SESSION_HOURS = 8


class BookingStatus(models.TextChoices):
    """Lifecycle of a booking request (driven by the payment webhook)."""

    PENDING = "pending", "Pending"  # created, awaiting payment confirmation
    CONFIRMED = "confirmed", "Confirmed"  # payment succeeded
    COMPLETED = "completed", "Completed"  # session delivered
    CANCELLED = "cancelled", "Cancelled"  # cancelled by parent/ops
    PAYMENT_FAILED = "payment_failed", "Payment Failed"  # payment failed


# Statuses that *reserve* the LSA's time slot.  Cancelled or failed bookings
# release the slot so the same window can be re-booked.  This set is used by
# the overlap check in bookings/views.py.
ACTIVE_BOOKING_STATUSES = (BookingStatus.PENDING, BookingStatus.CONFIRMED)


class SessionType(models.TextChoices):
    """Delivery mode of a session."""

    VIRTUAL = "virtual", "Virtual Session"
    IN_PERSON = "in_person", "In-Person Session"


class PaymentStatus(models.TextChoices):
    """Lifecycle of a payment, transitioned by the webhook handler."""

    PENDING = "pending", "Pending"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"
    REFUNDED = "refunded", "Refunded"


# ---------------------------------------------------------------------------
# Parent
# ---------------------------------------------------------------------------
class Parent(models.Model):
    """A parent or caregiver who books learning support sessions."""

    full_name = models.CharField("Full Name", max_length=150)
    email = models.EmailField("Email Address", max_length=254, unique=True, db_index=True)
    phone = models.CharField(
        "Phone Number",
        max_length=20,
        unique=True,
        db_index=True,
        validators=[RegexValidator(regex=PHONE_REGEX, message="Enter a valid phone number, e.g. +919876543210.")],
    )
    created_at = models.DateTimeField("Created At", auto_now_add=True)
    updated_at = models.DateTimeField("Updated At", auto_now=True)

    class Meta:
        verbose_name = "Parent"
        verbose_name_plural = "Parents"
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.full_name} <{self.email}>"


# ---------------------------------------------------------------------------
# Skill (normalization support table -- see module docstring)
# ---------------------------------------------------------------------------
class Skill(models.Model):
    """A normalized skill label (e.g. 'Math', 'Reading', 'ADHD Support')."""

    name = models.CharField("Skill Name", max_length=64, unique=True, db_index=True)
    created_at = models.DateTimeField("Created At", auto_now_add=True)

    class Meta:
        verbose_name = "Skill"
        verbose_name_plural = "Skills"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


# ---------------------------------------------------------------------------
# LSA (Learning Support Assistant) Profile
# ---------------------------------------------------------------------------
class LSAProfile(models.Model):
    """A Learning Support Assistant who delivers sessions to children."""

    full_name = models.CharField("Full Name", max_length=150)
    email = models.EmailField("Email Address", max_length=254, unique=True, db_index=True)
    phone = models.CharField(
        "Phone Number",
        max_length=20,
        unique=True,
        db_index=True,
        validators=[RegexValidator(regex=PHONE_REGEX, message="Enter a valid phone number, e.g. +919876543210.")],
    )
    bio = models.TextField("Short Bio", blank=True, default="")
    hourly_rate = models.DecimalField(
        "Hourly Rate",
        max_digits=8,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    is_available = models.BooleanField("Available for Booking", default=True, db_index=True)
    skills = models.ManyToManyField(Skill, related_name="lsa_profiles", blank=True)
    created_at = models.DateTimeField("Created At", auto_now_add=True)
    updated_at = models.DateTimeField("Updated At", auto_now=True)

    class Meta:
        verbose_name = "LSA Profile"
        verbose_name_plural = "LSA Profiles"
        ordering = ["id"]
        indexes = [
            # Supports the search endpoint's availability + rate ordering.
            models.Index(fields=["is_available", "hourly_rate"], name="idx_lsa_avail_rate"),
        ]

    def __str__(self) -> str:
        return f"{self.full_name} <{self.email}>"


# ---------------------------------------------------------------------------
# Booking Request
# ---------------------------------------------------------------------------
class BookingRequest(models.Model):
    """A requested session between a Parent and an LSA.

    The time slot is a half-open interval ``[scheduled_start, scheduled_end)``,
    which is the convention that makes back-to-back sessions legal
    (``start == previous_end`` does not overlap) while any positive overlap
    is a collision.
    """

    parent = models.ForeignKey(
        Parent,
        on_delete=models.PROTECT,
        related_name="booking_requests",
        db_index=True,
    )
    lsa = models.ForeignKey(
        LSAProfile,
        on_delete=models.PROTECT,
        related_name="booking_requests",
        db_index=True,
    )
    status = models.CharField(
        "Status",
        max_length=20,
        choices=BookingStatus.choices,
        default=BookingStatus.PENDING,
        db_index=True,
    )
    session_type = models.CharField(
        "Session Type",
        max_length=20,
        choices=SessionType.choices,
        default=SessionType.VIRTUAL,
    )
    scheduled_start = models.DateTimeField("Scheduled Start", db_index=True)
    scheduled_end = models.DateTimeField("Scheduled End", db_index=True)
    # Price snapshot captured at booking time.  It is *not* re-derived from
    # ``LSAProfile.hourly_rate`` on read, so future rate changes cannot
    # mutate historical bookings (a deliberate, documented denormalization
    # that preserves 3NF: the amount is a fact about this booking).
    agreed_amount = models.DecimalField(
        "Agreed Amount",
        max_digits=8,
        decimal_places=2,
        default=Decimal("0.00"),  # defensive default; serializer always computes it
        editable=False,
    )
    notes = models.TextField("Notes", blank=True, default="")
    created_at = models.DateTimeField("Created At", auto_now_add=True)
    updated_at = models.DateTimeField("Updated At", auto_now=True)

    class Meta:
        verbose_name = "Booking Request"
        verbose_name_plural = "Booking Requests"
        ordering = ["-created_at"]
        constraints = [
            # Mistake-proofing: an inverted/zero-length window is impossible
            # at the database level, not just at the API level.
            models.CheckConstraint(
                condition=Q(scheduled_end__gt=F("scheduled_start")),
                name="booking_end_after_start",
            ),
        ]
        indexes = [
            # Composite indexes that serve the overlap checks in views.py
            # (range scans on [lsa, scheduled_start, scheduled_end]).
            models.Index(
                fields=["lsa", "scheduled_start", "scheduled_end"],
                name="idx_booking_lsa_timeslot",
            ),
            models.Index(
                fields=["parent", "scheduled_start", "scheduled_end"],
                name="idx_booking_parent_timeslot",
            ),
            models.Index(
                fields=["status", "scheduled_start"],
                name="idx_booking_status_start",
            ),
        ]

    def __str__(self) -> str:
        return f"Booking #{self.pk}: {self.parent_id} -> {self.lsa_id} @ {self.scheduled_start}"

    @property
    def duration_hours(self) -> Decimal:
        """Duration of the session in hours (rounded to 2 decimal places)."""
        seconds = (self.scheduled_end - self.scheduled_start).total_seconds()
        return Decimal(str(round(seconds / 3600, 2)))


# ---------------------------------------------------------------------------
# Payment
# ---------------------------------------------------------------------------
class Payment(models.Model):
    """Payment record for a booking.

    One payment per booking (OneToOne).  The payment's status is the source
    of truth for the webhook handler, which then transitions the booking.
    ``provider_reference`` is the transaction id issued by the payment
    gateway and is globally unique -- duplicate webhook deliveries for the
    same transaction are therefore impossible at the schema level.
    """

    booking = models.OneToOneField(
        BookingRequest,
        on_delete=models.CASCADE,
        related_name="payment",
    )
    provider_reference = models.CharField(
        "Provider Reference",
        max_length=128,
        unique=True,
        db_index=True,
    )
    amount = models.DecimalField("Amount", max_digits=8, decimal_places=2)
    status = models.CharField(
        "Status",
        max_length=16,
        choices=PaymentStatus.choices,
        default=PaymentStatus.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField("Created At", auto_now_add=True)
    updated_at = models.DateTimeField("Updated At", auto_now=True)

    class Meta:
        verbose_name = "Payment"
        verbose_name_plural = "Payments"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Payment {self.provider_reference} ({self.status})"
