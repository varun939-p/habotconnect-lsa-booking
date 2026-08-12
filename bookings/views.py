"""
API views (controllers in the Django MVT sense).

Endpoints
---------
* ``POST /api/v1/bookings/``      -> create a booking request
* ``GET  /api/v1/lsas/search/``   -> search available LSAs by skills
* ``POST /api/v1/payments/webhook/`` -> payment event ingestion

Overlapping-session prevention (defense in depth, Poka-Yoke)
------------------------------------------------------------
Layer 1  -- serializer validation       (pure business rules: types, window,
                                         duration, future-only).
Layer 2  -- row-lock + overlap query    (this file): inside a transaction,
                                         ``SELECT ... FOR UPDATE`` locks the
                                         LSA (and Parent) rows so concurrent
                                         booking requests for the same
                                         resource serialize; the overlap
                                         ``EXISTS`` query then runs against
                                         a consistent snapshot.
Layer 3  -- PostgreSQL EXCLUDE constraint (migrations/0002): even a raw SQL
                                         INSERT that bypasses the API cannot
                                         create overlapping active slots.

On SQLite (dev/tests) ``select_for_update`` is a no-op by design, but the
overlap query still runs inside the transaction, which is correct for the
single-writer test environment; PostgreSQL is the production target.
"""
import logging

from django.db import transaction
from django.db.models import Count, Q
from rest_framework import generics, status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ACTIVE_BOOKING_STATUSES, BookingRequest, LSAProfile, Parent
from .serializers import BookingSerializer, LSAProfileSerializer
from .services.payment_webhook import PaymentWebhookService

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class BookingConflict(APIException):
    """HTTP 409: the requested time slot collides with an existing booking."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "The requested time slot overlaps an existing active booking "
        "for this LSA or parent."
    )
    default_code = "booking_conflict"


# ---------------------------------------------------------------------------
# POST /api/v1/bookings/
# ---------------------------------------------------------------------------
class BookingCreateView(generics.CreateAPIView):
    """
    Creates a booking request after strict validation and overlap checks.

    Success:     201 Created + serialized booking.
    Conflict:    409 BookingConflict (double booking / overlap).
    Bad input:   400 ValidationError (canonical DRF error envelope).
    """

    serializer_class = BookingSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        scheduled_start = data["scheduled_start"]
        scheduled_end = data["scheduled_end"]

        try:
            with transaction.atomic():
                # --- Layer 2: pessimistic locks -------------------------
                # Lock the LSA and Parent rows so that two concurrent
                # requests for the same resources cannot both pass the
                # overlap check.  PostgreSQL: SELECT ... FOR UPDATE.
                lsa = (
                    LSAProfile.objects.select_for_update()
                    .get(pk=data["lsa"].pk)
                )
                parent = (
                    Parent.objects.select_for_update()
                    .get(pk=data["parent"].pk)
                )

                # --- Overlap checks (status-aware) -----------------------
                self._ensure_slot_is_free(
                    BookingRequest.objects.filter(lsa=lsa),
                    scheduled_start,
                    scheduled_end,
                    resource="LSA",
                )
                self._ensure_slot_is_free(
                    BookingRequest.objects.filter(parent=parent),
                    scheduled_start,
                    scheduled_end,
                    resource="parent",
                )

                booking = serializer.save()
        except BookingRequest.DoesNotExist:
            # A referenced record disappeared between validation and lock.
            raise NotFound("Referenced LSA or parent no longer exists.")

        logger.info(
            "booking_created id=%s parent_id=%s lsa_id=%s start=%s end=%s amount=%s",
            booking.pk, booking.parent_id, booking.lsa_id,
            booking.scheduled_start, booking.scheduled_end, booking.agreed_amount,
        )
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @staticmethod
    def _ensure_slot_is_free(base_queryset, start, end, resource: str) -> None:
        """
        Reject the booking if an *active* booking overlaps [start, end).

        Uses the standard half-open interval collision predicate:
            existing.start < new.end  AND  existing.end > new.start
        Only ACTIVE_BOOKING_STATUSES (pending/confirmed) reserve the slot;
        cancelled and payment-failed bookings release it.
        """
        collision_exists = (
            base_queryset.filter(
                status__in=ACTIVE_BOOKING_STATUSES,
            )
            .filter(
                scheduled_start__lt=end,
                scheduled_end__gt=start,
            )
            .exists()
        )
        if collision_exists:
            logger.warning(
                "booking_conflict resource=%s start=%s end=%s",
                resource, start, end,
            )
            raise BookingConflict()


# ---------------------------------------------------------------------------
# GET /api/v1/lsas/search/
# ---------------------------------------------------------------------------
class StandardResultsSetPagination(PageNumberPagination):
    """Consistent pagination envelope for list endpoints."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class LSASearchView(generics.ListAPIView):
    """
    Retrieves available LSAs filtered by skills (AND semantics) and, when
    requested, availability.

    Query parameters
    ----------------
    * ``skills``       -- comma-separated skill labels, e.g. ``Math,Reading``.
                         An LSA must have **all** listed skills (AND).
    * ``is_available`` -- ``true`` (default) or ``false``.
    * ``page`` / ``page_size`` -- standard pagination.

    N+1 query problem -- RESOLVED
    -----------------------------
    The queryset uses ``prefetch_related("skills")``.  The skills of every
    LSA on the page are loaded in a *single* additional query using a
    ``WHERE lsa_id IN (...page ids...)``, so the whole endpoint executes a
    constant 3 queries regardless of page size:

        1. ``SELECT COUNT(*)``        (pagination metadata)
        2. ``SELECT ... FROM bookings_lsaprofile WHERE ...`` (the page)
        3. ``SELECT ... FROM bookings_lsa_profile_skills WHERE lsa_id IN (...)
           JOIN bookings_skill``      (prefetched skills)

    A naive implementation (serializer re-querying skills per LSA) would
    execute 1 + N queries; with a page of 20 LSAs that is 21 queries instead
    of 3.  The test ``test_search_lsas_by_skills_is_nplus1_free`` proves this
    with ``assertNumQueries``.
    """

    serializer_class = LSAProfileSerializer
    pagination_class = StandardResultsSetPagination

    def get_queryset(self):
        params = self.request.query_params

        queryset = LSAProfile.objects.all()

        # --- Availability filter ----------------------------------------
        raw_availability = params.get("is_available", "true")
        is_available = _parse_bool_param(raw_availability)
        queryset = queryset.filter(is_available=is_available)

        # --- Skill filter (AND semantics) -------------------------------
        raw_skills = params.get("skills", "")
        skills = [s.strip() for s in raw_skills.split(",") if s.strip()]
        if skills:
            queryset = (
                queryset.filter(skills__name__in=skills)
                .annotate(
                    matched_skill_count=Count(
                        "skills",
                        filter=Q(skills__name__in=skills),
                        distinct=True,
                    )
                )
                # An LSA must match EVERY requested skill -> count == len.
                .filter(matched_skill_count=len(skills))
            )

        # Deterministic ordering for stable pagination across requests.
        queryset = queryset.order_by("id")

        # --- THE N+1 FIX -------------------------------------------------
        # Load every LSA's skills in one extra query for the whole page.
        return queryset.prefetch_related("skills").distinct()


def _parse_bool_param(value: str) -> bool:
    """
    Strict boolean parsing (Poka-Yoke): unknown values are rejected with a
    clear 400 instead of being silently interpreted.
    """
    normalized = value.strip().lower()
    if normalized in {"true", "1", "yes"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    raise ValidationError(
        {"is_available": "must be 'true' or 'false'."}
    )


# ---------------------------------------------------------------------------
# POST /api/v1/payments/webhook/
# ---------------------------------------------------------------------------
class PaymentWebhookView(APIView):
    """
    Ingests payment gateway events and transitions booking states.

    The view is deliberately thin: all business logic lives in
    ``PaymentWebhookService.handle_event`` (see its docstring for the
    mistake-proofing guarantees: signature verification, gateway
    re-verification, idempotency, strict transitions).
    """

    # The webhook authenticates via HMAC signature, not sessions/tokens.
    authentication_classes = []
    permission_classes = []  # AllowAny is already the global default

    def post(self, request):
        # Read the raw body BEFORE ``request.data``: DRF consumes the request
        # stream when parsing JSON, after which ``request.body`` is locked.
        # The signature must be computed over the exact bytes received.
        raw_body = request.body
        payload = request.data
        signature = request.headers.get("X-Habot-Signature", "")
        http_status, response_payload = PaymentWebhookService.handle_event(
            raw_body=raw_body,
            payload=payload if isinstance(payload, dict) else {},
            signature=signature,
        )
        return Response(response_payload, status=http_status)
