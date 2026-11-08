from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError

from . import ratelimit
from .models import Organization

MAX_IMPORT_BYTES = 5 * 1024 * 1024


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Username or roll number",
        max_length=150,
        widget=forms.TextInput(
            attrs={"autofocus": True, "autocomplete": "username", "autocapitalize": "none", "spellcheck": "false"}
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def clean(self):
        if ratelimit.is_locked_out(self.request, self.data.get("username")):
            raise ValidationError(ratelimit.LOCKOUT_MESSAGE, code="locked_out")
        return super().clean()


class UserImportForm(forms.Form):
    organization = forms.ModelChoiceField(
        queryset=Organization.objects.filter(is_active=True),
        required=False,
        help_text="Platform admins: choose the college to import into.",
    )
    file = forms.FileField(label="CSV file", help_text="Max 5 MB. Download the template for the column format.")
    default_password = forms.CharField(
        required=False,
        min_length=8,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
        help_text="Used for rows with an empty password column. Users must change it at first web sign-in.",
    )
    update_existing = forms.BooleanField(
        required=False,
        help_text="Update name/phone/route/stop for usernames that already exist in this college.",
    )
    dry_run = forms.BooleanField(required=False, initial=True, label="Validate only (don't save anything)")

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if user is None or not user.is_superuser:
            del self.fields["organization"]
        for field in self.fields.values():  # Bootstrap classes for the admin theme
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault("class", "form-check-input")
            elif isinstance(widget, forms.FileInput):
                widget.attrs.setdefault("class", "form-control-file")
            else:
                widget.attrs.setdefault("class", "form-control")

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > MAX_IMPORT_BYTES:
            raise ValidationError("File is larger than 5 MB.")
        return upload

    def clean(self):
        cleaned = super().clean()
        if "organization" in self.fields and not cleaned.get("organization"):
            self.add_error("organization", "Choose the college to import into.")
        return cleaned

    def target_organization(self):
        if "organization" in self.fields:
            return self.cleaned_data["organization"]
        return self.user.organization
