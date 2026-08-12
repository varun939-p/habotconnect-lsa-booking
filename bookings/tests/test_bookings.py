"""
Test case 1-3: ``POST /api/v1/bookings/``
=========================================

Covers success, double-booking/overlap rejection (the core Poka-Yoke
requirement) and strict payload validation.
"""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from bookings.models import BookingRequest, BookingStatus

from .factories import make_lsa, make_parent

BOOKING_URL = "/api/v1/bookings/"


def _future_window(hours_from_now: int = 168) -> tuple[object, object]:
    """A timezone-aware start/end 7 days from now (always in the future)."""
    start = (timezone.now() + timedelta(hours=hours_from_now)).replace(
        minute=0, second=0, microsecond=0
    )
    return start, start + timedelta(hours=1)


class TestBookingCreate(APITestCase):
    def setUp(self):
        self.parent = make_parent()
        self.lsa = make_lsa(skills=["Math"], hourly_rate="40.00")
        self.start, self.end = _future_window()

    # ------------------------------------------------------------------
    # Test case 1 -- success
    # ------------------------------------------------------------------
    def test_create_booking_success_returns_201_and_persists(self):
        response = self.client.post(
            BOOKING_URL,
            {
                "parent": self.parent.id,
                "lsa": self.lsa.id,
                "session_type": "virtual",
                "scheduled_start": self.start.isoformat(),
                "scheduled_end": self.end.isoformat(),
                "notes": "Help with fractions.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        body = response.json()

        # Persisted with the correct initial state.
        booking = BookingRequest.objects.get(pk=body["id"])
        self.assertEqual(booking.parent_id, self.parent.id)
        self.assertEqual(booking.lsa_id, self.lsa.id)
        self.assertEqual(booking.status, BookingStatus.PENDING)
        self.assertEqual(booking.session_type, "virtual")

        # The agreed amount is computed as a snapshot (1 hour @ 40.00).
        self.assertEqual(Decimal(body["agreed_amount"]), Decimal("40.00"))
        self.assertEqual(booking.agreed_amount, Decimal("40.00"))

        # The response is the canonical booking shape.
        self.assertEqual(body["status"], "pending")
        self.assertIn("created_at", body)

    # ------------------------------------------------------------------
    # Test case 2 -- double-booking / overlap rejection
    # ------------------------------------------------------------------
    def test_create_booking_rejects_overlapping_sessions_with_409(self):
        # First booking occupies [start, start + 1h).
        first = self.client.post(
            BOOKING_URL,
            {
                "parent": self.parent.id,
                "lsa": self.lsa.id,
                "scheduled_start": self.start.isoformat(),
                "scheduled_end": self.end.isoformat(),
            },
            format="json",
        )
        self.assertEqual(first.status_code, 201)

        # --- Exact overlap --------------------------------------------
        with self.subTest("exact_overlap"):
            response = self.client.post(
                BOOKING_URL,
                {
                    "parent": self.parent.id,
                    "lsa": self.lsa.id,
                    "scheduled_start": self.start.isoformat(),
                    "scheduled_end": self.end.isoformat(),
                },
                format="json",
            )
            self.assertEqual(response.status_code, 409)
            self.assertIn("overlap", response.json()["detail"].lower())

        # --- Partial overlap (starts inside the existing slot) ---------
        with self.subTest("partial_overlap"):
            response = self.client.post(
                BOOKING_URL,
                {
                    "parent": self.parent.id,
                    "lsa": self.lsa.id,
                    "scheduled_start": (self.start + timedelta(minutes=30)).isoformat(),
                    "scheduled_end": (self.end + timedelta(minutes=30)).isoformat(),
                },
                format="json",
            )
            self.assertEqual(response.status_code, 409)

        # --- Edge case: back-to-back is NOT an overlap -----------------
        with self.subTest("back_to_back_is_allowed"):
            response = self.client.post(
                BOOKING_URL,
                {
                    "parent": self.parent.id,
                    "lsa": self.lsa.id,
                    "scheduled_start": self.end.isoformat(),
                    "scheduled_end": (self.end + timedelta(hours=1)).isoformat(),
                },
                format="json",
            )
            self.assertEqual(response.status_code, 201, msg=response.content)

        # --- Parent double-booking: same window, different LSA ---------
        other_lsa = make_lsa(skills=["Reading"])
        with self.subTest("parent_double_booking"):
            response = self.client.post(
                BOOKING_URL,
                {
                    "parent": self.parent.id,
                    "lsa": other_lsa.id,
                    "scheduled_start": self.start.isoformat(),
                    "scheduled_end": self.end.isoformat(),
                },
                format="json",
            )
            self.assertEqual(response.status_code, 409)

        # --- A cancelled booking releases the slot ----------------------
        with self.subTest("cancelled_booking_frees_slot"):
            existing = BookingRequest.objects.get(lsa=self.lsa, scheduled_start=self.start)
            existing.status = BookingStatus.CANCELLED
            existing.save(update_fields=["status"])
            response = self.client.post(
                BOOKING_URL,
                {
                    "parent": self.parent.id,
                    "lsa": self.lsa.id,
                    "scheduled_start": self.start.isoformat(),
                    "scheduled_end": self.end.isoformat(),
                },
                format="json",
            )
            self.assertEqual(response.status_code, 201, msg=response.content)

    # ------------------------------------------------------------------
    # Test case 3 -- strict payload validation
    # ------------------------------------------------------------------
    def test_create_booking_rejects_invalid_payloads_with_400(self):
        base = {
            "parent": self.parent.id,
            "lsa": self.lsa.id,
            "session_type": "virtual",
            "scheduled_start": self.start.isoformat(),
            "scheduled_end": self.end.isoformat(),
        }
        cases = {
            "missing_parent": {k: v for k, v in base.items() if k != "parent"},
            "missing_lsa": {k: v for k, v in base.items() if k != "lsa"},
            "missing_window": {k: v for k, v in base.items() if k not in {"scheduled_start", "scheduled_end"}},
            "malformed_datetime": {**base, "scheduled_start": "not-a-date"},
            "end_before_start": {**base, "scheduled_end": (self.start - timedelta(hours=1)).isoformat()},
            "equal_start_end": {**base, "scheduled_end": self.start.isoformat()},
            "past_session": {
                **base,
                "scheduled_start": (timezone.now() - timedelta(days=1)).isoformat(),
                "scheduled_end": (timezone.now() - timedelta(days=1) + timedelta(hours=1)).isoformat(),
            },
            "naive_datetime_no_timezone": {**base, "scheduled_start": "2026-09-01T10:00:00"},
            "session_too_long": {**base, "scheduled_end": (self.start + timedelta(hours=9)).isoformat()},
            "session_too_short": {**base, "scheduled_end": (self.start + timedelta(minutes=10)).isoformat()},
            "unknown_lsa": {**base, "lsa": 999_999},
            "unknown_parent": {**base, "parent": 999_999},
            "invalid_session_type": {**base, "session_type": "teleport"},
            "negative_rate_lsa": None,  # handled at model level; kept for symmetry
        }
        cases.pop("negative_rate_lsa")

        for label, payload in cases.items():
            with self.subTest(label=label):
                response = self.client.post(BOOKING_URL, payload, format="json")
                self.assertEqual(response.status_code, 400, msg=f"{label}: {response.content}")
                # Canonical DRF error envelope: {"<field>": ["message", ...]}.
                self.assertIsInstance(response.json(), dict)

        # Nothing must have been persisted by any rejected payload.
        self.assertEqual(BookingRequest.objects.count(), 0)
