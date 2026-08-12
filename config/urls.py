"""
Root URL configuration.

API routes are versioned under ``/api/v1/`` so that breaking changes can
ship behind a new major version without breaking existing clients.
"""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("bookings.urls")),
]
