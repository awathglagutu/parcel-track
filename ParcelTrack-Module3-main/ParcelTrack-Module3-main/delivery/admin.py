
from django.contrib import admin
from .models import Parcel, DeliveryHistory, ProofOfDelivery


@admin.register(Parcel)
class ParcelAdmin(admin.ModelAdmin):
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
class DeliveryHistoryAdmin(admin.ModelAdmin):
    list_display = (
        "parcel",
        "status",
        "updated_by",
        "updated_at",
    )
    readonly_fields = ("updated_at",)


@admin.register(ProofOfDelivery)
class ProofOfDeliveryAdmin(admin.ModelAdmin):
    list_display = ("parcel", "uploaded_by", "uploaded_at")
    readonly_fields = ("uploaded_at",)
