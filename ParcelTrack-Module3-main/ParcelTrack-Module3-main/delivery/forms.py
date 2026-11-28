
from django import forms
from PIL import Image, UnidentifiedImageError


class ProofOfDeliveryForm(forms.Form):
    photo = forms.ImageField(
        required=True,
        help_text="Upload a JPG or PNG image (maximum 5 MB)."
    )

    def clean_photo(self):
        photo = self.cleaned_data["photo"]

        if photo.size > 5 * 1024 * 1024:
            raise forms.ValidationError(
                "Photo must not exceed 5 MB."
            )

        try:
            photo.seek(0)
            with Image.open(photo) as image:
                image.verify()
                image_format = image.format
        except (UnidentifiedImageError, OSError, ValueError):
            raise forms.ValidationError(
                "Invalid image file."
            )

        if image_format not in ("JPEG", "PNG"):
            raise forms.ValidationError(
                "Only JPG and PNG images are allowed."
            )

        photo.seek(0)
        return photo
