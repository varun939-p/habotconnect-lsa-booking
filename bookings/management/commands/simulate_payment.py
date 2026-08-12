"""
End-to-end payment simulation for the interview demo.

Walks the *entire* happy path with real HTTP traffic:

    1. Creates a payment intent with the (mock) payment gateway.
    2. Signs the gateway's success event with the shared webhook secret.
    3. POSTs the event to this API's webhook endpoint.
    4. Prints the final booking and payment state.

Prerequisites:
    * Mock gateway running:      ``python scripts/mock_gateway.py``
    * Django server running:     ``python manage.py runserver``
      (or set HABOT_PUBLIC_BASE_URL to the deployed URL)

Usage:
    python manage.py simulate_payment <booking_id>
"""
import hashlib
import hmac
import json

import requests

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from bookings.models import BookingRequest
from bookings.services.payment_gateway import PaymentGatewayClient


class Command(BaseCommand):
    help = "Simulates a full payment flow for an existing booking."

    def add_arguments(self, parser):
        parser.add_argument("booking_id", type=int, help="ID of the booking to pay for.")

    def handle(self, *args, **options):
        booking_id = options["booking_id"]
        try:
            booking = BookingRequest.objects.get(pk=booking_id)
        except BookingRequest.DoesNotExist:
            raise CommandError(f"Booking #{booking_id} does not exist.")

        # Step 1 -- create the payment intent at the (mock) gateway.
        gateway = PaymentGatewayClient()
        intent = gateway.create_payment_intent(
            booking_id=booking.pk,
            amount=str(booking.agreed_amount),
        )
        if not intent["success"]:
            raise CommandError(
                f"Gateway intent failed: {intent.get('error')} "
                f"(is the mock gateway running? python scripts/mock_gateway.py)"
            )
        reference = intent["data"]["reference"]
        self.stdout.write(self.style.SUCCESS(f"Gateway intent created: {reference}"))

        # Step 2 -- build the signed webhook event (as the gateway would).
        event = {"event": "payment.succeeded", "reference": reference, "booking_id": booking.pk}
        body = json.dumps(event, separators=(",", ":")).encode("utf-8")
        signature = "sha256=" + hmac.new(
            settings.WEBHOOK_SECRET.encode("utf-8"), body, hashlib.sha256
        ).hexdigest()

        # Step 3 -- deliver the event to our own webhook endpoint.
        webhook_url = settings.PUBLIC_BASE_URL.rstrip("/") + "/api/v1/payments/webhook/"
        response = requests.post(
            webhook_url,
            data=body,
            headers={"Content-Type": "application/json", "X-Habot-Signature": signature},
            timeout=(3.05, 10.0),
        )
        self.stdout.write(f"Webhook response {response.status_code}: {response.text}")

        # Step 4 -- report final state.
        booking.refresh_from_db()
        payment = getattr(booking, "payment", None)
        self.stdout.write(self.style.SUCCESS(
            f"Final state -> booking: {booking.status} | "
            f"payment: {payment.status if payment else 'none'} ({reference})"
        ))
