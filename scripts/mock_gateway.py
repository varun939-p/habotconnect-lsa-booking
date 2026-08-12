#!/usr/bin/env python3
"""
Mock Payment Gateway -- a tiny, dependency-free HTTP server that mimics the
external payment provider used by ``bookings/services/payment_gateway.py``.

Endpoints
---------
* ``POST /v1/payments/intent``
    Request body:
        {"booking_id": 1, "amount": "40.00", "currency": "INR",
         "outcome": "succeeded" | "failed"}   # outcome is optional
    Response 200:
        {"reference": "gw_<uuid>", "status": "<outcome|succeeded>", ...}

* ``GET /v1/payments/<reference>``
    Response 200:  {"reference": "...", "status": "succeeded"|"failed", ...}
    Response 404:  unknown reference

* ``GET /healthz``
    Response 200:  {"status": "ok"}

Run it (default port 8001, override with the PORT environment variable):

    python scripts/mock_gateway.py

Then start the API and run ``python manage.py simulate_payment <booking_id>``
to watch the full flow.
"""
import json
import logging
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import urlparse

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(asctime)s mock_gateway %(message)s")
logger = logging.getLogger("mock_gateway")

# In-memory store of created payments: reference -> record.
_PAYMENTS: dict[str, dict] = {}
_LOCK = Lock()


class MockGatewayHandler(BaseHTTPRequestHandler):
    """Very small router; every handler logs the request for the demo."""

    def log_message(self, fmt, *args):
        logger.info("request %s", fmt % args)

    # ------------------------------------------------------------------
    def do_GET(self):  # noqa: N802 (http.server API)
        path = urlparse(self.path).path
        if path == "/healthz":
            self._send_json(200, {"status": "ok"})
            return
        if path.startswith("/v1/payments/"):
            reference = path.rsplit("/", 1)[-1]
            with _LOCK:
                record = _PAYMENTS.get(reference)
            if record is None:
                self._send_json(404, {"detail": "payment not found"})
                return
            self._send_json(200, record)
            return
        self._send_json(404, {"detail": "not found"})

    # ------------------------------------------------------------------
    def do_POST(self):  # noqa: N802 (http.server API)
        path = urlparse(self.path).path
        if path != "/v1/payments/intent":
            self._send_json(404, {"detail": "not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_json(400, {"detail": "invalid JSON body"})
            return

        reference = f"gw_{uuid.uuid4().hex[:12]}"
        outcome = payload.get("outcome", "succeeded")
        if outcome not in {"succeeded", "failed"}:
            outcome = "succeeded"

        record = {
            "reference": reference,
            "status": outcome,
            "booking_id": payload.get("booking_id"),
            "amount": payload.get("amount"),
            "currency": payload.get("currency", "INR"),
        }
        with _LOCK:
            _PAYMENTS[reference] = record

        logger.info("intent created reference=%s status=%s booking_id=%s",
                    reference, outcome, payload.get("booking_id"))
        self._send_json(200, record)

    # ------------------------------------------------------------------
    def _send_json(self, status_code: int, body: dict) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    port = 8001
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), MockGatewayHandler)
    except OSError as exc:  # pragma: no cover
        raise SystemExit(f"Could not bind port {port}: {exc}") from exc
    logger.info("mock payment gateway listening on http://127.0.0.1:%d", port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("shutting down")
        server.shutdown()


if __name__ == "__main__":
    main()
