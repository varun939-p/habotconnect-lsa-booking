"""
Seed the database with realistic demo data for local development and the
project interview demo.

Usage:
    python manage.py seed_demo
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from bookings.models import LSAProfile, Parent, Skill

DEMO_SKILLS = ["Math", "Reading", "Writing", "ADHD Support", "Dyslexia Support"]

DEMO_LSAS = [
    {"full_name": "Ananya Sharma", "email": "ananya.sharma@example.com", "phone": "+919800000001",
     "hourly_rate": "45.00", "skills": ["Math", "Reading"]},
    {"full_name": "Rahul Verma", "email": "rahul.verma@example.com", "phone": "+919800000002",
     "hourly_rate": "40.00", "skills": ["Math", "Writing"]},
    {"full_name": "Priya Nair", "email": "priya.nair@example.com", "phone": "+919800000003",
     "hourly_rate": "50.00", "skills": ["Reading", "Dyslexia Support"]},
    {"full_name": "Suresh Iyer", "email": "suresh.iyer@example.com", "phone": "+919800000004",
     "hourly_rate": "38.00", "skills": ["ADHD Support"]},
    {"full_name": "Kavya Reddy", "email": "kavya.reddy@example.com", "phone": "+919800000005",
     "hourly_rate": "55.00", "skills": ["Math", "Reading", "Writing"]},
    {"full_name": "Arjun Mehta", "email": "arjun.mehta@example.com", "phone": "+919800000006",
     "hourly_rate": "42.00", "skills": ["Writing", "Dyslexia Support"], "is_available": False},
]

DEMO_PARENTS = [
    {"full_name": "Meera Krishnan", "email": "meera.krishnan@example.com", "phone": "+919900000001"},
    {"full_name": "Vikram Rao", "email": "vikram.rao@example.com", "phone": "+919900000002"},
    {"full_name": "Sunita Das", "email": "sunita.das@example.com", "phone": "+919900000003"},
]


class Command(BaseCommand):
    help = "Seeds demo skills, LSAs and parents for local development."

    def handle(self, *args, **options):
        if LSAProfile.objects.exists() or Parent.objects.exists():
            self.stdout.write(self.style.WARNING("Database already seeded; nothing to do."))
            return

        skills = {name: Skill.objects.create(name=name) for name in DEMO_SKILLS}

        for data in DEMO_LSAS:
            skill_names = data.pop("skills")
            lsa = LSAProfile.objects.create(**data)
            lsa.skills.set(skills[name] for name in skill_names)

        for data in DEMO_PARENTS:
            Parent.objects.create(**data)

        self.stdout.write(self.style.SUCCESS(
            f"Seeded {Skill.objects.count()} skills, "
            f"{LSAProfile.objects.count()} LSAs, {Parent.objects.count()} parents."
        ))

        # Show a ready-to-use future time window for quick curl experiments.
        window_start = timezone.now() + timedelta(days=7)
        window_end = window_start + timedelta(hours=1)
        self.stdout.write(f"Sample future window: {window_start.isoformat()} -> {window_end.isoformat()}")
