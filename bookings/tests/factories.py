"""
Lightweight test factories (no third-party factory library needed).

Each factory guarantees unique e-mail/phone values so tests never collide,
and provides sensible defaults so tests only override what they care about.
"""
from itertools import count

from bookings.models import (
    ACTIVE_BOOKING_STATUSES,
    BookingRequest,
    BookingStatus,
    LSAProfile,
    Parent,
    SessionType,
    Skill,
)

_counter = count(1)


def _unique(suffix: str) -> int:
    return next(_counter)


def make_skill(name: str) -> Skill:
    return Skill.objects.create(name=name)


def make_parent(**overrides) -> Parent:
    n = _unique("parent")
    defaults = {
        "full_name": f"Test Parent {n}",
        "email": f"parent{n}@example.com",
        "phone": f"+9190000000{n:03d}",
    }
    defaults.update(overrides)
    return Parent.objects.create(**defaults)


def make_lsa(**overrides) -> LSAProfile:
    n = _unique("lsa")
    skill_names = overrides.pop("skills", [])
    defaults = {
        "full_name": f"Test LSA {n}",
        "email": f"lsa{n}@example.com",
        "phone": f"+9180000000{n:03d}",
        "hourly_rate": "40.00",
        "is_available": True,
    }
    defaults.update(overrides)
    lsa = LSAProfile.objects.create(**defaults)
    if skill_names:
        skills = [Skill.objects.get_or_create(name=name)[0] for name in skill_names]
        lsa.skills.set(skills)
    return lsa


def make_booking(parent, lsa, scheduled_start, scheduled_end, *, status=BookingStatus.PENDING, **overrides) -> BookingRequest:
    defaults = {
        "parent": parent,
        "lsa": lsa,
        "status": status,
        "session_type": SessionType.VIRTUAL,
        "scheduled_start": scheduled_start,
        "scheduled_end": scheduled_end,
        "agreed_amount": "40.00",
        "notes": "factory booking",
    }
    defaults.update(overrides)
    return BookingRequest.objects.create(**defaults)


__all__ = [
    "ACTIVE_BOOKING_STATUSES",
    "make_booking",
    "make_lsa",
    "make_parent",
    "make_skill",
]
