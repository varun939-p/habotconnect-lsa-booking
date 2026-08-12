"""
Test case 5: payment webhook + mock gateway integration
=======================================================

Covers the webhook state machine (success, idempotent replay, failure,
signature rejection, event/gateway mismatch) and the mock gateway client's
failure handling (timeouts and HTTP errors never crash the caller).
"""
import hashlib
import hmac
import json
import logging

from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework.test import APITestCase

import requests

from bookings.models import BookingStatus, Payment, PaymentStatus
from bookings.services.payment_gateway import PaymentGatewayClient

from .factories import make_booking, make_lsa, make_parent

WEBHOOK_URL = "/api/v1/payments/webhook/"


def _signed_event(event: str, reference: str, booking_id: int) -> tuple[bytes, str]:
    """Build the raw body + X-Habot-Signature exactly as the gateway would."""
    body = json.dumps(
        {"event": event, "reference": reference, "booking_id": booking_id},
        separators=(",", ":"),
    ).encode("utf-8")
    signature = "sha256=" + hmac.new(
        settings.WEBHOOK_SECRET.encode("utf-8"), body, hashlib.sha256
    ).hexdigest()
    return body, signature


class TestPayments(APITestCase):
    def setUp(self):
        self.parent = make_parent()
        self.lsa = make_lsa(hourly_rate="40.00")
        start = (timezone.now() + timedelta(days=7)).replace(minute=0, second=0, microsecond=0)
        self.booking = make_booking(
            self.parent, self.lsa, start, start + timedelta(hours=1),
        )

    # ------------------------------------------------------------------
    def _post_webhook(self, body: bytes, signature: str):
        return self.client.post(
            WEBHOOK_URL,
            data=body,
            content_type="application/json",
            HTTP_X_HABOT_SIGNATURE=signature,
        )

    # ------------------------------------------------------------------
    def test_payment_webhook_transitions_and_gateway_failures_are_handled(self):
        import unittest.mock as mock

        gateway_status = {"success": True, "data": {"status": "succeeded"}, "error": None, "status_code": 200}

        # ================== (a) Happy path: success event ==================
        with mock.patch.object(PaymentGatewayClient, "verify_payment", return_value=gateway_status):
            body, signature = _signed_event("payment.succeeded", "gw_test_1", self.booking.id)
            response = self._post_webhook(body, signature)

        self.assertEqual(response.status_code, 200, msg=response.content)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, BookingStatus.CONFIRMED)
        payment = Payment.objects.get(booking=self.booking)
        self.assertEqual(payment.status, PaymentStatus.SUCCEEDED)
        self.assertEqual(payment.provider_reference, "gw_test_1")
        self.assertEqual(payment.amount, self.booking.agreed_amount)

        # ================== (b) Idempotent replay of the same event =========
        with mock.patch.object(PaymentGatewayClient, "verify_payment", return_value=gateway_status):
            body, signature = _signed_event("payment.succeeded", "gw_test_1", self.booking.id)
            replay = self._post_webhook(body, signature)

        self.assertEqual(replay.status_code, 200)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, BookingStatus.CONFIRMED)  # unchanged
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)  # no duplicates

        # ================== (c) Failure event -> PAYMENT_FAILED ==============
        second = make_booking(
            self.parent, self.lsa,
            (timezone.now() + timedelta(days=8)).replace(minute=0, second=0, microsecond=0),
            (timezone.now() + timedelta(days=8)).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1),
        )
        failed_gateway = {"success": True, "data": {"status": "failed"}, "error": None, "status_code": 200}
        with mock.patch.object(PaymentGatewayClient, "verify_payment", return_value=failed_gateway):
            body, signature = _signed_event("payment.failed", "gw_test_2", second.id)
            response = self._post_webhook(body, signature)

        self.assertEqual(response.status_code, 200)
        second.refresh_from_db()
        self.assertEqual(second.status, BookingStatus.PAYMENT_FAILED)
        self.assertEqual(second.payment.status, PaymentStatus.FAILED)

        # ================== (d) Invalid signature -> 400, no state change ====
        bad_signature = "sha256=" + "0" * 64
        body, _ = _signed_event("payment.succeeded", "gw_test_3", second.id)
        response = self._post_webhook(body, bad_signature)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Invalid webhook signature.")
        second.refresh_from_db()
        self.assertEqual(second.status, BookingStatus.PAYMENT_FAILED)  # untouched

        # ================== (e) Event/gateway mismatch -> 400 ================
        with mock.patch.object(PaymentGatewayClient, "verify_payment", return_value=failed_gateway):
            body, signature = _signed_event("payment.succeeded", "gw_test_3", self.booking.id)
            response = self._post_webhook(body, signature)
        self.assertEqual(response.status_code, 400)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, BookingStatus.CONFIRMED)  # untouched

        # ================== (f) Gateway timeout -> failure envelope ==========
        with self.assertLogs("bookings.services.payment_gateway", level=logging.WARNING) as captured:
            with mock.patch.object(
                requests.Session, "request",
                side_effect=requests.exceptions.Timeout("gateway too slow"),
            ):
                result = PaymentGatewayClient().create_payment_intent(
                    booking_id=99, amount="40.00",
                )
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "gateway_unreachable")
        self.assertIsNone(result["status_code"])
        self.assertTrue(any("payment_gateway_timeout" in line for line in captured.output))

        # ================== (g) Gateway 4xx -> immediate failure, NO retry ===
        class _MockResponse:
            def __init__(self, status_code, text):
                self.status_code = status_code
                self.text = text
                self.headers = {}

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise requests.exceptions.HTTPError(f"{self.status_code} error", response=self)

            def json(self):
                return json.loads(self.text or "{}")

        session_mock = mock.Mock(return_value=_MockResponse(400, '{"detail":"bad request"}'))
        with mock.patch.object(requests.Session, "request", session_mock):
            result = PaymentGatewayClient().verify_payment("gw_never")
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "gateway_http_error_400")
        self.assertEqual(result["status_code"], 400)
        # 4xx is never retried: exactly one outbound attempt.
        session_mock.assert_called_once()
