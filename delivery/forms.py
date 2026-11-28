from decimal import Decimal

from django import forms
from PIL import Image, UnidentifiedImageError

from accounts.models import User
from .models import Parcel


class ParcelRegisterForm(forms.ModelForm):
    """Form for sellers to register a new parcel."""

    class Meta:
        model = Parcel
        fields = ("recipient_name", "recipient_phone", "recipient_address", "weight")

    def clean_weight(self):
        weight = self.cleaned_data.get("weight")
        if weight is not None and weight <= Decimal("0"):
            raise forms.ValidationError("Weight must be greater than zero.")
        return weight


class ParcelSearchForm(forms.Form):
    """Simple search form for seller parcels and admin dashboard."""

    search = forms.CharField(required=False, max_length=100)


class AssignRiderForm(forms.Form):
    """Form for admin to assign a rider to a parcel."""

    rider = forms.ModelChoiceField(
        queryset=User.objects.filter(role=User.Role.RIDER, is_active=True),
        empty_label="Select a rider",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Refresh queryset each time form is instantiated
        self.fields["rider"].queryset = User.objects.filter(
            role=User.Role.RIDER, is_active=True
        )


class ProofOfDeliveryForm(forms.Form):
    """Form for riders to upload proof-of-delivery photo."""

    photo = forms.ImageField(
        required=True,
        help_text="Upload a JPG or PNG image (maximum 5 MB).",
    )

    def clean_photo(self):
        photo = self.cleaned_data["photo"]

        if photo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("Photo must not exceed 5 MB.")

        try:
            photo.seek(0)
            with Image.open(photo) as image:
                image.verify()
                image_format = image.format
        except (UnidentifiedImageError, OSError, ValueError):
            raise forms.ValidationError("Invalid image file.")

        if image_format not in ("JPEG", "PNG"):
            raise forms.ValidationError("Only JPG and PNG images are allowed.")

        photo.seek(0)
        return photo


class StatusUpdateForm(forms.Form):
    """Form for riders to update delivery status."""

    status = forms.ChoiceField(
        choices=[
            ("Out for Delivery", "Out for Delivery"),
            ("Failed", "Failed"),
        ]
    )
