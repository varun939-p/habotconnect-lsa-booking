"""
Production settings.

Hard requirements when deploying:
* ``DJANGO_SECRET_KEY``  -- required, no fallback.
* ``DJANGO_ALLOWED_HOSTS`` -- required, comma-separated.
* ``DATABASE_URL``       -- PostgreSQL recommended, e.g.
                           postgres://user:password@host:5432/habot
* ``HABOT_WEBHOOK_SECRET`` -- required, shared with the payment gateway.
* ``HABOT_PAYMENT_GATEWAY_URL`` -- real payment provider endpoint.

Usage:
    DJANGO_SETTINGS_MODULE=config.settings.prod gunicorn config.wsgi:application
"""
import os

from .base import *  # noqa: F401,F403  (intentional: re-export base settings)

# --- Security overrides -----------------------------------------------------
DEBUG = False

# No default: fail fast on a missing/misconfigured secret rather than
# deploying with a known key.
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")  # noqa: F405
if not ALLOWED_HOSTS:
    raise RuntimeError("DJANGO_ALLOWED_HOSTS must be set in production.")

SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)  # noqa: F405
SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE", True)  # noqa: F405
CSRF_COOKIE_SECURE = env_bool("DJANGO_CSRF_COOKIE_SECURE", True)  # noqa: F405
SECURE_HSTS_SECONDS = 31_536_000  # one year
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
X_FRAME_OPTIONS = "DENY"

# --- Database ----------------------------------------------------------------
# DATABASE_URL is required; base.py falls back to SQLite which is not
# appropriate for production.
DATABASES = {
    "default": dj_database_url.parse(  # noqa: F405
        os.environ["DATABASE_URL"],
        conn_max_age=600,
        conn_health_checks=True,
    )
}

# --- Logging -----------------------------------------------------------------
# Production loggers should emit structured lines for the log aggregator.
# (Sentry / OpenTelemetry is recommended for error tracking; out of scope
# for the prototype but the logging hook-points are already in place.)
