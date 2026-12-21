import uuid
from pathlib import Path

from django.conf import settings
from django.db import models
from django.core.files.storage import FileSystemStorage

_private_storage = FileSystemStorage(location=settings.PRIVATE_UPLOAD_ROOT)


def private_proof_storage():
    """Callable storage: keeps the machine-specific absolute path out of migrations.
    Files live in private_uploads/, outside any web-served folder."""
    return _private_storage


class Parcel(models.Model):
    STATUS_CHOICES = [
        ("Registered", "Registered"),
        ("Assigned", "Assigned"),
        ("Out for Delivery", "Out for Delivery"),
        ("Delivered", "Delivered"),
        ("Failed", "Failed"),
    ]

    tracking_number = models.CharField(max_length=30, unique=True)
    recipient_name = models.CharField(max_length=100)
    recipient_phone = models.CharField(max_length=20)
    recipient_address = models.TextField()
    weight = models.DecimalField(max_digits=8, decimal_places=2)

    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="seller_parcels",
    )

    assigned_rider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_parcels",
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="Registered",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.tracking_number

    @property
    def can_assign_rider(self):
        """Whether an admin may (re)assign a rider now.

        A parcel that is out for delivery stays with its rider, unless that rider's account
        has been disabled (P1); otherwise nobody could ever finish the delivery.
        """
        if self.status in ("Registered", "Assigned", "Failed"):
            return True
        return self.status == "Out for Delivery" and (
            self.assigned_rider is None or not self.assigned_rider.is_active
        )


class DeliveryHistory(models.Model):
    parcel = models.ForeignKey(
        Parcel,
        on_delete=models.CASCADE,
        related_name="history",
    )

    status = models.CharField(
        max_length=20,
        choices=Parcel.STATUS_CHOICES,
    )

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
    )

    updated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["updated_at"]

    def __str__(self):
        return f"{self.parcel.tracking_number} - {self.status}"


def proof_upload_path(instance, filename):
    extension = Path(filename).suffix.lower()
    if extension not in (".jpg", ".jpeg", ".png"):
        extension = ".jpg"
    unique_name = f"{uuid.uuid4().hex}{extension}"
    return f"delivery_proofs/{unique_name}"


class ProofOfDelivery(models.Model):
    parcel = models.OneToOneField(
        Parcel,
        on_delete=models.CASCADE,
        related_name="proof",
    )

    photo = models.ImageField(
        upload_to=proof_upload_path,
        storage=private_proof_storage,
    )

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
    )

    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Proof - {self.parcel.tracking_number}"
