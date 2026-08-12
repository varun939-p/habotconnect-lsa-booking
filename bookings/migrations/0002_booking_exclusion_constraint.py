"""
Database-level overlap prevention (Poka-Yoke layer 3).

Adds PostgreSQL EXCLUDE constraints so that no two *active* booking rows can
hold overlapping time ranges for the same LSA or the same parent, even if a
raw SQL INSERT bypasses the application entirely.

"Active only" semantics are achieved with generated columns: a booking whose
status is not reserving a slot (cancelled / payment_failed / completed)
contributes ``NULL`` reservation keys, and PostgreSQL EXCLUDE constraints
never match on NULL -- so inactive bookings never block a re-booking.

Requires PostgreSQL (btree_gist extension).  SQLite has no GiST support, so
this migration is a no-op there; the application-level overlap check
(bookings/views.py) fully protects SQLite-based dev/test environments.
"""
from django.db import migrations


def apply_exclusion_constraints(apps, schema_editor):
    """Apply EXCLUDE constraints on PostgreSQL only (no-op elsewhere)."""
    if schema_editor.connection.vendor != "postgresql":
        return

    schema_editor.execute(
        """
        CREATE EXTENSION IF NOT EXISTS btree_gist;

        -- Generated reservation keys: non-NULL only for reserving statuses.
        ALTER TABLE bookings_bookingrequest
            ADD COLUMN reservation_key BIGINT
            GENERATED ALWAYS AS (
                CASE WHEN status IN ('pending', 'confirmed') THEN lsa_id END
            ) STORED;

        ALTER TABLE bookings_bookingrequest
            ADD COLUMN reservation_slot TSTZRANGE
            GENERATED ALWAYS AS (
                CASE WHEN status IN ('pending', 'confirmed')
                     THEN tstzrange(scheduled_start, scheduled_end, '[)')
                END
            ) STORED;

        -- No overlapping active slots for the same LSA.
        ALTER TABLE bookings_bookingrequest
            ADD CONSTRAINT booking_lsa_no_overlap
            EXCLUDE USING gist (reservation_key WITH =, reservation_slot WITH &&);

        -- No overlapping active slots for the same parent (prevents a parent
        -- from booking two LSAs at the same time).
        ALTER TABLE bookings_bookingrequest
            ADD CONSTRAINT booking_parent_no_overlap
            EXCLUDE USING gist (
                (CASE WHEN status IN ('pending', 'confirmed') THEN parent_id END) WITH =,
                (CASE WHEN status IN ('pending', 'confirmed')
                      THEN tstzrange(scheduled_start, scheduled_end, '[)') END) WITH &&
            );
        """
    )


def revert_exclusion_constraints(apps, schema_editor):
    """Drop the constraints on PostgreSQL only."""
    if schema_editor.connection.vendor != "postgresql":
        return

    schema_editor.execute(
        """
        ALTER TABLE bookings_bookingrequest DROP CONSTRAINT IF EXISTS booking_lsa_no_overlap;
        ALTER TABLE bookings_bookingrequest DROP CONSTRAINT IF EXISTS booking_parent_no_overlap;
        ALTER TABLE bookings_bookingrequest DROP COLUMN IF EXISTS reservation_key;
        ALTER TABLE bookings_bookingrequest DROP COLUMN IF EXISTS reservation_slot;
        """
    )


class Migration(migrations.Migration):
    dependencies = [
        ("bookings", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            apply_exclusion_constraints,
            revert_exclusion_constraints,
        ),
    ]
