"""
Mock payment gateway integration (Deliverable 3).

This module is the single seam between the application and the external
payment provider.  For the prototype it talks to a local mock gateway
(``scripts/mock_gateway.py``); in production only ``settings.PAYMENT_GATEWAY_URL``
changes -- the envelope, retries, timeouts and logging stay the same.

Production-grade guarantees implemented here:

1. Explicit timeouts  -- ``(connect, read)`` from settings, so an outbound
   call can never hang the request worker forever.
2. Bounded retries with exponential backoff -- only for *transient* failures
   (timeouts, connection errors, HTTP 5xx).  Idempotency keys make retries
   safe (the gateway deduplicates on the key).
3. Comprehensive exception handling -- every failure mode is caught and
   normalized into a caller-friendly envelope; a third-party outage can
   never crash the caller with an unhandled exception.
4. Structured logging -- every success and every failure is logged with
   request context (endpoint, status, latency, attempt) so operations can
   diagnose issues without digging through code.
"""
import logging
import time
from typing import Any

import requests

from django.conf import settings

logger = logging.getLogger(__name__)

# Timeouts / retry policy read from Django settings so that tests can
# override them without touching the client.
CONNECT_TIMEOUT, READ_TIMEOUT = settings.PAYMENT_TIMEOUT_SECONDS
MAX_RETRIES = settings.PAYMENT_GATEWAY_RETRIES

# Statuses considered transient (worth retrying).
_TRANSIENT_HTTP_STATUSES = {500, 502, 503, 504}


class PaymentGatewayClient:
    """
    Thin, defensive client for the (mock) payment gateway.

    Every public method returns a normalized envelope::

        {"success": bool, "data": dict|None, "error": str|None,
         "status_code": int|None}

    ``success=False`` never raises -- the caller decides how to react
    (e.g. the webhook handler returns HTTP 502 when verification fails).
    """

    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = (base_url or settings.PAYMENT_GATEWAY_URL).rstrip("/")
        # A shared Session reuses TCP connections (connection pooling), which
        # materially reduces latency under load.
        self.session = requests.Session()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def create_payment_intent(
        self,
        *,
        booking_id: int,
        amount: str,
        currency: str = "INR",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """
        Ask the gateway to create a payment intent for a booking.

        ``idempotency_key`` is a client-generated unique string (e.g. the
        booking id) that lets the gateway deduplicate retried requests, so a
        retry after a timeout can never create two charges.
        """
        payload = {
            "booking_id": booking_id,
            "amount": str(amount),
            "currency": currency,
        }
        return self._request(
            "POST",
            "/v1/payments/intent",
            json=payload,
            idempotency_key=idempotency_key or f"booking-{booking_id}",
        )

    def verify_payment(self, reference: str) -> dict[str, Any]:
        """
        Ask the gateway whether a given transaction succeeded.

        The webhook handler calls this *before* trusting a webhook event
        (defense against forged or replayed notifications).
        """
        return self._request("GET", f"/v1/payments/{reference}")

    # ------------------------------------------------------------------
    # Internal machinery
    # ------------------------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        url = self.base_url + path
        headers = {
            "Authorization": f"Bearer {settings.WEBHOOK_SECRET}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        attempt = 0
        last_error: Exception | None = None

        while attempt <= MAX_RETRIES:
            attempt += 1
            started = time.perf_counter()
            response: requests.Response | None = None
            try:
                response = self.session.request(
                    method,
                    url,
                    json=json,
                    headers=headers,
                    timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                )
                response.raise_for_status()
                data = response.json()
                elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
                logger.info(
                    "payment_gateway_success method=%s path=%s status=%s elapsed_ms=%s attempt=%s/%s",
                    method,
                    path,
                    response.status_code,
                    elapsed_ms,
                    attempt,
                    MAX_RETRIES + 1,
                )
                return {
                    "success": True,
                    "data": data,
                    "error": None,
                    "status_code": response.status_code,
                }

            except requests.exceptions.Timeout as exc:
                last_error = exc
                logger.warning(
                    "payment_gateway_timeout method=%s path=%s attempt=%s/%s detail=%r",
                    method, path, attempt, MAX_RETRIES + 1, exc,
                )
            except requests.exceptions.ConnectionError as exc:
                last_error = exc
                logger.warning(
                    "payment_gateway_connection_error method=%s path=%s attempt=%s/%s detail=%r",
                    method, path, attempt, MAX_RETRIES + 1, exc,
                )
            except requests.exceptions.HTTPError as exc:
                last_error = exc
                status_code = response.status_code if response is not None else None
                if status_code in _TRANSIENT_HTTP_STATUSES:
                    logger.warning(
                        "payment_gateway_http_transient method=%s path=%s status=%s attempt=%s/%s",
                        method, path, status_code, attempt, MAX_RETRIES + 1,
                    )
                else:
                    # 4xx = the request is wrong; retrying cannot help.
                    body = response.text[:500] if response is not None else ""
                    logger.error(
                        "payment_gateway_http_error method=%s path=%s status=%s body=%r",
                        method, path, status_code, body,
                    )
                    return {
                        "success": False,
                        "data": None,
                        "error": f"gateway_http_error_{status_code}",
                        "status_code": status_code,
                    }
            except ValueError as exc:
                # The gateway responded 2xx but the body was not valid JSON.
                last_error = exc
                logger.error(
                    "payment_gateway_invalid_json method=%s path=%s detail=%r",
                    method, path, exc,
                )
                return {
                    "success": False,
                    "data": None,
                    "error": "invalid_gateway_response",
                    "status_code": response.status_code if response is not None else None,
                }
            except Exception as exc:  # noqa: BLE001 -- last-resort safety net
                last_error = exc
                logger.exception(
                    "payment_gateway_unexpected method=%s path=%s detail=%r",
                    method, path, exc,
                )
                return {
                    "success": False,
                    "data": None,
                    "error": "unexpected_error",
                    "status_code": None,
                }

            # Exponential backoff before the next attempt: 0.5s, 1s, 2s, ...
            if attempt <= MAX_RETRIES:
                time.sleep(min(0.5 * (2 ** (attempt - 1)), 5.0))

        logger.error(
            "payment_gateway_exhausted method=%s path=%s attempts=%s detail=%r",
            method, path, attempt, last_error,
        )
        return {
            "success": False,
            "data": None,
            "error": "gateway_unreachable",
            "status_code": None,
        }
