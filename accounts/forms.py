from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import User

# The email box is a plain text input with autofill off. Some browsers crash when their
# built-in email suggestions open (right after "@" is typed) on type="email" fields.
# The value is still validated as an email address on the server by the model's EmailField.
EMAIL_WIDGET_ATTRS = {
    "type": "text",
    "inputmode": "email",
    "autocomplete": "off",
    "autocapitalize": "off",
    "autocorrect": "off",
    "spellcheck": "false",
    "data-lpignore": "true",       # LastPass
    "data-1p-ignore": "true",      # 1Password
    "data-form-type": "other",     # Dashlane
    "maxlength": "254",
    "placeholder": "name@example.com",
}


class SellerRegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("username", "email")      # NOTE: role is NOT a form field
        widgets = {"email": forms.EmailInput(attrs=EMAIL_WIDGET_ATTRS)}

    def clean_password1(self):
        p1 = self.cleaned_data.get("password1")
        if p1 and len(p1) > 128:
            raise forms.ValidationError("Password cannot exceed 128 characters.")
        return p1

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.SELLER        # forced server-side
        if commit:
            user.save()
        return user


class RiderCreateForm(SellerRegisterForm):
    def save(self, commit=True):
        user = super(SellerRegisterForm, self).save(commit=False)
        user.role = User.Role.RIDER
        if commit:
            user.save()
        return user
