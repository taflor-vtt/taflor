"""The invite forms: a GM's new invite, and a new game account from one."""

from datetime import timedelta

from django import forms
from django.contrib.auth import password_validation
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from taflor_server.standalone.models import GAME_ACCOUNT_USERNAME_MAX, Invite

#: How long a new invite works, in days ("" for no end).
EXPIRY_CHOICES = [
    ("1", _("1 day")),
    ("7", _("7 days")),
    ("30", _("30 days")),
    ("", _("No end")),
]


class InviteForm(forms.Form):
    role = forms.ChoiceField(
        label=_("Role"), choices=Invite.Role.choices, initial=Invite.Role.PLAYER
    )
    expires = forms.ChoiceField(
        label=_("Works for"), choices=EXPIRY_CHOICES, initial="7", required=False
    )
    max_uses = forms.IntegerField(
        label=_("How many people may use it"),
        min_value=1,
        max_value=1000,
        required=False,
        help_text=_("Empty: no limit."),
        widget=forms.NumberInput(attrs={"placeholder": _("No limit")}),
    )

    def expires_at(self):
        days = self.cleaned_data.get("expires")
        return timezone.now() + timedelta(days=int(days)) if days else None


class GameAccountForm(forms.Form):
    """A name and a password for a new game account. ``create_account``
    checks the name and runs the password validators."""

    username = forms.CharField(
        label=_("Name"),
        max_length=GAME_ACCOUNT_USERNAME_MAX,
        help_text=_("Letters, digits and @ . + - _ only, at most 64 characters."),
        widget=forms.TextInput(attrs={"autocomplete": "username"}),
    )
    password1 = forms.CharField(
        label=_("Password"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text=password_validation.password_validators_help_text_html(),
    )
    password2 = forms.CharField(
        label=_("Password again"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean(self):
        cleaned = super().clean()
        first, second = cleaned.get("password1"), cleaned.get("password2")
        if first and second and first != second:
            self.add_error("password2", _("The two passwords differ."))
        return cleaned
