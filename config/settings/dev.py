"""
Development settings.

* ``DEBUG`` enabled.
* SQLite by default (zero configuration, works out of the box).
* Insecure development secret key from ``config.settings.base``.

Usage:
    python manage.py runserver          # uses this module via manage.py
"""
from .base import *  # noqa: F401,F403  (intentional: re-export base settings)

# ``base.py`` already defaults to DEBUG=True, ALLOWED_HOSTS=["*"] and a
# development SECRET_KEY when no environment variables are provided, so this
# module only documents the intent.  Nothing else is required for local dev.
