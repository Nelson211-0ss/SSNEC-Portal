from django import forms
from django.contrib.auth.forms import AuthenticationForm

from apps.accounts.models import Role, User


class PortalLoginForm(AuthenticationForm):
    username = forms.CharField(widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username"}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class UserForm(forms.ModelForm):
    """Ministry-side creation and editing of portal accounts."""

    class Meta:
        model = User
        fields = [
            "username",
            "first_name",
            "last_name",
            "email",
            "phone",
            "role",
            "school",
            "county",
            "state",
            "is_active",
        ]

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        if role == Role.SCHOOL_ADMIN and not cleaned.get("school"):
            self.add_error("school", "A school administrator must be attached to a school.")
        if role == Role.STATE_OFFICER and not cleaned.get("state"):
            self.add_error("state", "A state officer must be attached to a state.")
        if role == Role.COUNTY_OFFICER and not cleaned.get("county"):
            self.add_error("county", "A county officer must be attached to a county.")
        return cleaned
