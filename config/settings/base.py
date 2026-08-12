"""
Base settings shared by every environment (development, test, production).

Architecture note
-----------------
Settings are split into four modules that inherit from this base:

    config/settings/
        base.py   ->  common configuration (this file)
        dev.py    ->  local development   (SQLite, DEBUG on)
        test.py   ->  automated test suite (in-memory SQLite, fast hashers)
        prod.py   ->  production          (PostgreSQL, DEBUG off, TLS)

Secrets are read from the environment (or a local ``.env`` file) so that no
credential ever lives in version control.  The ``.env`` file is git-ignored;
a template lives at ``.env.example``.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

import dj_database_url

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Load environment variables from ``<repo-root>/.env`` if it exists.
load_dotenv(BASE_DIR / ".env")


# ---------------------------------------------------------------------------
# Small environment helpers (kept dependency-free and explicit)
# ---------------------------------------------------------------------------
def env_bool(name: str, default: bool = False) -> bool:
    """Parse an environment variable as a boolean in a mistake-proof way."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: list[str] | None = None) -> list[str]:
    """Parse an environment variable as a comma-separated list."""
    raw = os.environ.get(name)
    if raw is None:
        return list(default or [])
    return [item.strip() for item in raw.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Core Django settings
# ---------------------------------------------------------------------------
# The development default is intentionally insecure; production *requires*
# DJANGO_SECRET_KEY to be set (see config/settings/prod.py).
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-secret-key-change-me")

DEBUG = env_bool("DJANGO_DEBUG", True)

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", ["*"] if DEBUG else [])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    # Local application (the LSA Service Booking module)
    "bookings",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
# Production uses PostgreSQL via DATABASE_URL (see prod.py and README).
# Local development and tests default to SQLite for zero-friction setup.
_DEFAULT_DATABASE_URL = f"sqlite:///{BASE_DIR / 'db.sqlite3'}"
DATABASES = {
    "default": dj_database_url.parse(
        os.environ.get("DATABASE_URL", _DEFAULT_DATABASE_URL),
        conn_max_age=600,
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Internationalization & timezones
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"

# HabotConnect operates with parents and LSAs in India; all timestamps are
# stored in UTC (USE_TZ) and rendered as timezone-aware ISO-8601 values.
TIME_ZONE = "Asia/Kolkata"
USE_TZ = True

STATIC_URL = "static/"

# Every model gets a BigAutoField primary key unless stated otherwise.
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    # API-only contract: always emit JSON, never the browsable HTML API.
    # (This keeps the response shape identical in every environment.)
    "DEFAULT_RENDERER_CLASSES": ("rest_framework.renderers.JSONRenderer",),
    # Prototype scope: no user accounts yet.  Production should attach a
    # token/JWT authentication scheme here (see README "Production hardening").
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

# ---------------------------------------------------------------------------
# Payment gateway (mock external service) configuration
# ---------------------------------------------------------------------------
# The mock gateway runs locally (see scripts/mock_gateway.py).  In production
# this points at the real payment provider.
PAYMENT_GATEWAY_URL = os.environ.get("HABOT_PAYMENT_GATEWAY_URL", "http://127.0.0.1:8001")

# (connect timeout, read timeout) in seconds -- explicit timeouts are a hard
# requirement for any outbound third-party call (never hang forever).
PAYMENT_TIMEOUT_SECONDS = (3.05, 10.0)

# Number of retries for *transient* failures (timeouts, connection errors,
# HTTP 5xx).  4xx errors and invalid payloads are never retried.
PAYMENT_GATEWAY_RETRIES = 3

# Secret shared with the mock payment gateway.  Used to:
#   1. authenticate the client to the gateway (Bearer token), and
#   2. verify webhook signatures (HMAC-SHA256 over the raw request body).
WEBHOOK_SECRET = os.environ.get("HABOT_WEBHOOK_SECRET", "dev-webhook-secret-change-me")

# Base URL of *this* API, used by the ``simulate_payment`` demo command.
PUBLIC_BASE_URL = os.environ.get("HABOT_PUBLIC_BASE_URL", "http://127.0.0.1:8000")

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
# Production-grade logging: named loggers, structured attributes, console
# output for the container/pod (aggregated by the platform in production,
# e.g. Sentry / CloudWatch).  The payment gateway client logs every success
# and every failure with full context (booking id, amount, latency, retry).
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        # Our application loggers inherit the root level; the payment
        # gateway logger is named explicitly so it can be filtered/tuned
        # independently in production without touching application code.
        "bookings": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
