"""
Django admin registrations.

The admin is an operations tool: it surfaces the entities, their key
relations and their current state with minimal noise.  It is intentionally
read-focused for financial/scheduling records (mistake-proofing: destructive
edits to bookings/payments are not offered by default).
"""
from django.contrib import admin

from .models import BookingRequest, LSAProfile, Parent, Payment, Skill


@admin.register(Parent)
class ParentAdmin(admin.ModelAdmin):
    list_display = ("id", "full_name", "email", "phone", "created_at")
    search_fields = ("full_name", "email", "phone")
    list_filter = ("created_at",)


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display = ("id", "name")
    search_fields = ("name",)


@admin.register(LSAProfile)
class LSAProfileAdmin(admin.ModelAdmin):
    list_display = ("id", "full_name", "email", "phone", "hourly_rate", "is_available")
    search_fields = ("full_name", "email", "phone")
    list_filter = ("is_available", "skills")
    filter_horizontal = ("skills",)


@admin.register(BookingRequest)
class BookingRequestAdmin(admin.ModelAdmin):
    list_display = (
        "id", "parent", "lsa", "status", "session_type",
        "scheduled_start", "scheduled_end", "agreed_amount",
    )
    list_filter = ("status", "session_type", "created_at")
    search_fields = ("parent__full_name", "parent__email", "lsa__full_name", "lsa__email")
    date_hierarchy = "scheduled_start"
    readonly_fields = ("agreed_amount", "created_at", "updated_at")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("id", "booking", "provider_reference", "amount", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("provider_reference", "booking__parent__email", "booking__lsa__email")
    readonly_fields = ("created_at", "updated_at")
