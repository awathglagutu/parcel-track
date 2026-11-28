from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import User

class SellerRegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("username", "email")      # NOTE: role is NOT a form field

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
