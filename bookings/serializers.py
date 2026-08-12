"""
Request/response serializers (Django REST Framework).

Design notes
------------
* Serializers are responsible for *shape* validation (types, required
  fields, business rules that do not need a database lock).
* Concurrency-sensitive validation -- specifically the overlapping-session
  check -- lives in the *view* inside ``transaction.atomic()`` with
  ``select_for_update()`` row locks (see bookings/views.py).  This keeps the
  two concerns separate and testable.
* Every error response uses DRF's canonical error envelope:
      {"<field_name>": ["<human readable message>", ...]}
  so API clients have a single, documented error contract.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone
from rest_framework import serializers

from .models import (
    MAX_SESSION_HOURS,
    MIN_SESSION_MINUTES,
    BookingRequest,
    LSAProfile,
)

from datetime import timedelta


class LSAProfileSerializer(serializers.ModelSerializer):
    """
    Public representation of an LSA used by ``GET /api/v1/lsas/search/``.

    ``skills`` is rendered from the prefetched queryset (``prefetch_related``
    in the view), which is exactly what avoids the N+1 query problem: the
    serializer never touches the database itself.
    """

    skills = serializers.SlugRelatedField(
        slug_field="name",
        many=True,
        read_only=True,
    )

    class Meta:
        model = LSAProfile
        fields = [
            "id",
            "full_name",
            "email",
            "phone",
            "bio",
            "hourly_rate",
            "is_available",
            "skills",
        ]
        read_only_fields = fields


class BookingSerializer(serializers.ModelSerializer):
    """
    Validates and persists a booking request (``POST /api/v1/bookings/``).

    Validation performed here (pure, stateless business rules):
      * required fields and correct types (handled by DRF),
      * timezone-aware ISO-8601 datetimes,
      * ``scheduled_end`` strictly after ``scheduled_start``,
      * session starts in the future,
      * session duration within [30 minutes, 8 hours],
      * ``agreed_amount`` computed as a snapshot from the LSA's hourly rate.

    The overlapping-session check is deliberately NOT here -- see the module
    docstring and bookings/views.py.
    """

    agreed_amount = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = BookingRequest
        fields = [
            "id",
            "parent",
            "lsa",
            "status",
            "session_type",
            "scheduled_start",
            "scheduled_end",
            "agreed_amount",
            "notes",
            "created_at",
        ]
        read_only_fields = ["id", "status", "agreed_amount", "created_at"]

    def validate(self, attrs: dict) -> dict:
        """Cross-field business-rule validation (Poka-Yoke at the API layer)."""
        start = attrs.get("scheduled_start")
        end = attrs.get("scheduled_end")

        if start is not None and end is not None:
            # --- Timezone awareness (scheduling correctness) ----------------
            if not (timezone.is_aware(start) and timezone.is_aware(end)):
                raise serializers.ValidationError(
                    {
                        "scheduled_start": (
                            "timezone-aware ISO-8601 datetime required, "
                            "e.g. '2026-08-20T10:00:00+05:30'."
                        )
                    }
                )

            # --- Interval sanity --------------------------------------------
            if end <= start:
                raise serializers.ValidationError(
                    {"scheduled_end": "must be strictly after scheduled_start."}
                )

            # --- Future-only sessions ---------------------------------------
            if start < timezone.now():
                raise serializers.ValidationError(
                    {"scheduled_start": "must be in the future."}
                )

            # --- Duration bounds --------------------------------------------
            duration = end - start
            if duration < timedelta(minutes=MIN_SESSION_MINUTES):
                raise serializers.ValidationError(
                    {"scheduled_end": f"session must be at least {MIN_SESSION_MINUTES} minutes long."}
                )
            if duration > timedelta(hours=MAX_SESSION_HOURS):
                raise serializers.ValidationError(
                    {"scheduled_end": f"session must be at most {MAX_SESSION_HOURS} hours long."}
                )

            # --- Price snapshot ---------------------------------------------
            lsa = attrs.get("lsa")
            if lsa is not None:
                hours = Decimal(str(round(duration.total_seconds() / 3600, 2)))
                attrs["agreed_amount"] = (lsa.hourly_rate * hours).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

        return attrs
