"""
Test settings -- used by pytest (see pytest.ini).

Differences from development:
* In-memory SQLite database (fast, isolated per test class).
* MD5 password hasher (fast -- hashing cost is irrelevant here).
* Locmem email backend (never sends real e-mails).
* DEBUG off.
* Fixed webhook secret so tests can sign webhook payloads deterministically.
"""
from .base import *  # noqa: F401,F403  (intentional: re-export base settings)

DEBUG = False

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# Speed up authentication-related tests (not used heavily, but cheap to set).
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Fixed secret so that ``tests/test_payments.py`` can compute valid HMAC
# signatures with ``settings.WEBHOOK_SECRET``.
WEBHOOK_SECRET = "test-webhook-secret"
