"""
URL routing for the bookings application.

All endpoints are versioned under ``/api/v1/`` (see config/urls.py).
"""
from django.urls import path

from .views import BookingCreateView, LSASearchView, PaymentWebhookView

app_name = "bookings"

urlpatterns = [
    path(
        "bookings/",
        BookingCreateView.as_view(),
        name="booking-create",
    ),
    path(
        "lsas/search/",
        LSASearchView.as_view(),
        name="lsa-search",
    ),
    path(
        "payments/webhook/",
        PaymentWebhookView.as_view(),
        name="payment-webhook",
    ),
]
