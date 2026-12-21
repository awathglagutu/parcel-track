import re
import uuid
from decimal import Decimal
from io import BytesIO

from django import forms
from django.core.files.uploadedfile import InMemoryUploadedFile
from PIL import Image, ImageOps, UnidentifiedImageError

from accounts.models import User
from .models import Parcel

# Letters (any language), spaces and the punctuation found in Malaysian names: . ' - / @ ,
NAME_RE = re.compile(r"^[^\W\d_]+(?:[\s.'\-/@,]+[^\W\d_]+)*\.?$", re.UNICODE)
# Malaysian numbers: 01X mobile or 0X landline, optionally starting with +60 / 60
PHONE_RE = re.compile(r"^(?:\+?60|0)(?:1\d{8,9}|[3-9]\d{7,8})$")
TRACKING_RE = re.compile(r"^TRK-[0-9A-F]{10}$")

MAX_WEIGHT_KG = Decimal("50")


class ParcelRegisterForm(forms.ModelForm):
    """Seller registers a parcel. Every field is validated on the server."""

    recipient_name = forms.CharField(
        max_length=100, min_length=2, label="Recipient name",
        widget=forms.TextInput(attrs={"autocomplete": "off", "maxlength": 100}),
    )
    recipient_phone = forms.CharField(
        max_length=20, label="Recipient phone",
        help_text="Malaysian number, e.g. 012-345 6789",
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "off", "maxlength": 20}),
    )
    recipient_address = forms.CharField(
        max_length=300, min_length=5, label="Delivery address",
        widget=forms.Textarea(attrs={"rows": 3, "maxlength": 300}),
    )
    weight = forms.DecimalField(
        max_digits=6, decimal_places=2, label="Weight (kg)",
        help_text="Between 0.01 and 50 kg",
        widget=forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "max": "50", "inputmode": "decimal"}),
    )

    class Meta:
        model = Parcel
        fields = ("recipient_name", "recipient_phone", "recipient_address", "weight")

    def clean_recipient_name(self):
        name = " ".join(self.cleaned_data["recipient_name"].split())
        if not NAME_RE.match(name):
            raise forms.ValidationError("Use letters, spaces and . ' - / @ only.")
        return name

    def clean_recipient_phone(self):
        raw = self.cleaned_data["recipient_phone"]
        phone = re.sub(r"[\s\-()]", "", raw)
        if not PHONE_RE.match(phone):
            raise forms.ValidationError("Enter a valid Malaysian phone number, e.g. 0123456789.")
        return phone

    def clean_recipient_address(self):
        address = self.cleaned_data["recipient_address"].strip()
        if any(ord(c) < 32 and c not in "\r\n\t" for c in address):
            raise forms.ValidationError("Address contains invalid characters.")
        return address

    def clean_weight(self):
        weight = self.cleaned_data.get("weight")
        if weight is not None and weight <= Decimal("0"):
            raise forms.ValidationError("Weight must be greater than zero.")
        if weight is not None and weight > MAX_WEIGHT_KG:
            raise forms.ValidationError("Weight cannot exceed 50 kg.")
        return weight


class ParcelSearchForm(forms.Form):
    """Search box for seller parcels and admin dashboard (length-limited)."""

    search = forms.CharField(required=False, max_length=100, strip=True)
    status = forms.ChoiceField(required=False, choices=[("", "All")] + Parcel.STATUS_CHOICES)


class TrackingForm(forms.Form):
    """Public tracking lookup: strict format validation before any database query."""

    tracking_number = forms.CharField(max_length=20, strip=True)

    def clean_tracking_number(self):
        value = self.cleaned_data["tracking_number"].upper()
        if not TRACKING_RE.match(value):
            raise forms.ValidationError("Tracking numbers look like TRK-1A2B3C4D5E.")
        return value


class AssignRiderForm(forms.Form):
    """Form for admin to assign a rider to a parcel."""

    rider = forms.ModelChoiceField(
        queryset=User.objects.none(),
        empty_label="Select a rider",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only active riders can receive parcels (refreshed each request)
        self.fields["rider"].queryset = User.objects.filter(
            role=User.Role.RIDER, is_active=True
        )


class ProofOfDeliveryForm(forms.Form):
    """Rider uploads proof-of-delivery photo.

    Checks: size limit, real image content (Pillow decode), JPEG/PNG only.
    The image is then re-encoded, which strips EXIF/GPS metadata (P3) and any
    payload appended to the file, and gets an extension that matches its real format.
    """

    MAX_BYTES = 5 * 1024 * 1024
    MAX_PIXELS = 40_000_000  # guards against decompression bombs

    photo = forms.ImageField(
        required=True,
        help_text="JPG or PNG, maximum 5 MB.",
    )

    def clean_photo(self):
        photo = self.cleaned_data["photo"]

        if photo.size > self.MAX_BYTES:
            raise forms.ValidationError("Photo must not exceed 5 MB.")

        try:
            photo.seek(0)
            with Image.open(photo) as image:
                image.verify()
                image_format = image.format
            photo.seek(0)
            with Image.open(photo) as image:
                if image.width * image.height > self.MAX_PIXELS:
                    raise forms.ValidationError("Image dimensions are too large.")
                if image_format not in ("JPEG", "PNG"):
                    raise forms.ValidationError("Only JPG and PNG images are allowed.")
                image.load()
                # Phones store "rotate me" in EXIF. Apply it before EXIF is dropped, or photos end up sideways.
                image = ImageOps.exif_transpose(image)
                clean = image.convert("RGB") if image_format == "JPEG" else image.copy()
        except forms.ValidationError:
            raise
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            raise forms.ValidationError("Invalid image file.")

        buffer = BytesIO()
        if image_format == "JPEG":
            clean.save(buffer, format="JPEG", quality=85)
            ext, content_type = "jpg", "image/jpeg"
        else:
            clean.save(buffer, format="PNG")
            ext, content_type = "png", "image/png"
        buffer.seek(0)
        return InMemoryUploadedFile(
            buffer, "photo", f"{uuid.uuid4().hex}.{ext}", content_type,
            buffer.getbuffer().nbytes, None,
        )


class StatusUpdateForm(forms.Form):
    """Form for riders to update delivery status (Delivered requires a photo upload)."""

    status = forms.ChoiceField(
        choices=[
            ("Out for Delivery", "Out for Delivery"),
            ("Failed", "Failed"),
        ]
    )
