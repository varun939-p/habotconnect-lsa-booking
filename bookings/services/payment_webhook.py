"""
Payment webhook handler (business logic for ``POST /api/v1/payments/webhook/``).

Mistake-proofing (Poka-Yoke) guarantees implemented here:

1. **Signature verification** -- the raw request body is HMAC-SHA256 signed
   with the shared webhook secret (constant-time comparison).  A forged or
   tampered event is rejected with HTTP 400 before any state change.
2. **Gateway re-verification** -- the handler never trusts a webhook event
   blindly: it asks the payment gateway to confirm the transaction's status.
   A mismatch between the event and the gateway's answer is treated as a
   potential attack and rejected.
3. **Idempotency** -- replaying the same event (network retries, duplicate
   deliveries) is a safe no-op returning the current state; state can never
   be double-transitioned.
4. **Strict transitions** -- a booking only moves PENDING -> CONFIRMED on
   ``payment.succeeded`` and PENDING -> PAYMENT_FAILED on ``payment.failed``.
   A late failure event can never roll back an already-confirmed booking,
   and a success event can never resurrect a cancelled booking.
"""
import hashlib
import hmac
import logging
from typing import Any

from django.conf import settings
from django.db import transaction

from .payment_gateway import PaymentGatewayClient

from ..models import BookingRequest, BookingStatus, Payment, PaymentStatus

logger = logging.getLogger(__name__)

# Events the mock gateway can emit.
SUPPORTED_EVENTS = {"payment.succeeded", "payment.failed"}

# Map webhook event -> (payment status, booking transition).
_EVENT_TO_PAYMENT_STATUS = {
    "payment.succeeded": PaymentStatus.SUCCEEDED,
    "payment.failed": PaymentStatus.FAILED,
}


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    """
    Constant-time HMAC-SHA256 verification of the raw webhook body.

    The signature header has the form::

        X-Habot-Signature: sha256=<64 hex characters>

    ``hmac.compare_digest`` runs in constant time, making timing attacks
    against the comparison impractical.
    """
    if not signature:
        return False
    expected = "sha256=" + hmac.new(
        settings.WEBHOOK_SECRET.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


class PaymentWebhookService:
    """
    Stateless handler; returns ``(http_status, response_payload)`` so the
    view stays a thin adapter and this logic is directly unit-testable.
    """

    @staticmethod
    def handle_event(raw_body: bytes, payload: dict[str, Any], signature: str) -> tuple[int, dict]:
        # 1. Authenticate the caller: reject unsigned / forged events.
        if not verify_webhook_signature(raw_body, signature):
            logger.warning("webhook_rejected_invalid_signature")
            return 400, {"detail": "Invalid webhook signature."}

        # 2. Validate the event envelope.
        event = payload.get("event")
        reference = payload.get("reference")
        booking_id = payload.get("booking_id")

        if event not in SUPPORTED_EVENTS:
            logger.warning("webhook_rejected_unsupported_event event=%r", event)
            return 400, {"detail": "Unsupported event type."}

        if not reference or not isinstance(reference, str):
            logger.warning("webhook_rejected_missing_reference event=%s", event)
            return 400, {"detail": "A string 'reference' is required."}

        try:
            booking_id = int(booking_id)
        except (TypeError, ValueError):
            logger.warning("webhook_rejected_invalid_booking_id event=%s", event)
            return 400, {"detail": "A numeric 'booking_id' is required."}

        with transaction.atomic():
            # Lock the booking row so concurrent webhook deliveries serialize.
            booking = (
                BookingRequest.objects.select_for_update().filter(pk=booking_id).first()
            )
            if booking is None:
                logger.warning("webhook_booking_not_found booking_id=%s", booking_id)
                return 404, {"detail": "Booking not found."}

            # 3. Cross-check with the gateway before mutating anything.
            gateway = PaymentGatewayClient()
            verification = gateway.verify_payment(reference)
            if not verification["success"]:
                logger.error(
                    "webhook_gateway_verification_failed booking_id=%s reference=%s error=%s",
                    booking_id, reference, verification.get("error"),
                )
                return 502, {"detail": "Payment gateway verification failed; try again later."}

            gateway_status = (verification.get("data") or {}).get("status")
            expected_gateway_status = "succeeded" if event == "payment.succeeded" else "failed"
            if gateway_status != expected_gateway_status:
                # The gateway says the opposite of what the webhook claimed.
                # Treat as tampering/desync and refuse to act on it.
                logger.critical(
                    "webhook_gateway_mismatch booking_id=%s reference=%s event=%s gateway_status=%r",
                    booking_id, reference, event, gateway_status,
                )
                return 400, {"detail": "Webhook event does not match gateway state."}

            # 4. Idempotent, strictly-ordered state transition.
            return PaymentWebhookService._transition(booking, reference, event)

    # ------------------------------------------------------------------
    @staticmethod
    def _transition(booking: BookingRequest, reference: str, event: str) -> tuple[int, dict]:
        target_payment_status = _EVENT_TO_PAYMENT_STATUS[event]

        payment, created = Payment.objects.get_or_create(
            booking=booking,
            defaults={
                "provider_reference": reference,
                "amount": booking.agreed_amount,
            },
        )

        # A different transaction reference already exists for this booking:
        # reject rather than silently overwrite financial data.
        if not created and payment.provider_reference != reference:
            logger.error(
                "webhook_reference_conflict booking_id=%s existing=%s incoming=%s",
                booking.pk, payment.provider_reference, reference,
            )
            return 409, {"detail": "Booking already has a different payment reference."}

        # Idempotent replay: same event, same state -> no-op, current state.
        if payment.status == target_payment_status:
            logger.info(
                "webhook_idempotent_replay booking_id=%s event=%s",
                booking.pk, event,
            )
            return 200, {
                "detail": "Event already processed.",
                "booking_status": booking.status,
                "payment_status": payment.status,
            }

        # Apply the transition (strict guards -- see module docstring).
        if event == "payment.succeeded":
            payment.status = PaymentStatus.SUCCEEDED
            if booking.status == BookingStatus.PENDING:
                booking.status = BookingStatus.CONFIRMED
            else:
                # e.g. already confirmed (replay handled above) or cancelled:
                # keep the booking state, only record the payment.
                logger.warning(
                    "webhook_success_on_non_pending_booking booking_id=%s status=%s",
                    booking.pk, booking.status,
                )
        else:  # payment.failed
            payment.status = PaymentStatus.FAILED
            if booking.status == BookingStatus.PENDING:
                # Release the time slot so the window can be re-booked.
                booking.status = BookingStatus.PAYMENT_FAILED
            else:
                logger.warning(
                    "webhook_failure_on_non_pending_booking booking_id=%s status=%s",
                    booking.pk, booking.status,
                )

        payment.save(update_fields=["status", "updated_at"])
        booking.save(update_fields=["status", "updated_at"])

        logger.info(
            "webhook_processed booking_id=%s event=%s booking_status=%s payment_status=%s",
            booking.pk, event, booking.status, payment.status,
        )
        return 200, {
            "detail": "ok",
            "booking_status": booking.status,
            "payment_status": payment.status,
        }
