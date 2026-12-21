from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import Parcel, DeliveryHistory, ProofOfDelivery


class ReadOnlyAdmin(admin.ModelAdmin):
    """Look, don't touch. Admins may view all parcels, but the case study gives them no right to
    register parcels or change a delivery status, and the status history must stay trustworthy.
    Riders are assigned on the Parcel dashboard, which checks the rules and writes the log."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Parcel)
class ParcelAdmin(ReadOnlyAdmin):
    list_display = (
        "tracking_number",
        "recipient_name",
        "status",
        "assigned_rider",
        "created_at",
    )
    list_filter = ("status",)
    search_fields = ("tracking_number", "recipient_name")
    readonly_fields = ("created_at",)


@admin.register(DeliveryHistory)
class DeliveryHistoryAdmin(ReadOnlyAdmin):
    list_display = ("parcel", "status", "updated_by", "updated_at")
    readonly_fields = ("updated_at",)


@admin.register(ProofOfDelivery)
class ProofOfDeliveryAdmin(ReadOnlyAdmin):
    list_display = ("parcel", "uploaded_by", "uploaded_at")
    fields = ("parcel", "uploaded_by", "uploaded_at", "photo_link")
    readonly_fields = fields

    @admin.display(description="Photo")
    def photo_link(self, obj):
        return format_html('<a href="{}">View photo</a>', reverse("serve_proof", args=[obj.parcel_id]))
