from django import forms
from django.contrib.auth.forms import PasswordChangeForm, UserCreationForm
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


class ChangePasswordForm(PasswordChangeForm):
    """Django's form (checks the current password and P2 rules) plus: the new password must differ."""

    def clean(self):
        cleaned = super().clean()
        old, new = cleaned.get("old_password"), cleaned.get("new_password1")
        if old and new and old == new:
            self.add_error("new_password1", "Choose a password that is different from your current one.")
        return cleaned
