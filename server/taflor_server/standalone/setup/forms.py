"""The setup wizard's forms (SPEC §2.4)."""

import zoneinfo
from urllib.parse import urlsplit

from django import forms
from django.conf import settings
from django.contrib.auth.forms import UserCreationForm
from django.http.request import validate_host
from django.utils.translation import gettext_lazy as _

from taflor_server import api
from taflor_server.models import Table
from taflor_server.standalone import operator
from taflor_server.standalone.accounts import methods
from taflor_server.standalone.models import instance_setting, instance_setting_lock

#: The instance settings the instance step writes, by field.
INSTANCE_KEYS = {
    "name": "instance.name",
    "public_url": "instance.public_url",
    "language": "instance.language",
    "time_zone": "instance.time_zone",
}
AUTH_METHODS = "auth.methods"
NAME_MAX_LENGTH = 100


class TokenForm(forms.Form):
    token = forms.CharField(
        label=_("Setup token"),
        max_length=200,
        strip=True,
        widget=forms.TextInput(
            attrs={"autocomplete": "off", "spellcheck": "false", "autofocus": True}
        ),
    )


class AdminForm(UserCreationForm):
    """The first administrator: a superuser with a password the validators accept."""

    email = forms.EmailField(label=_("Email address"), required=False)

    class Meta(UserCreationForm.Meta):
        fields = ("username", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The words of the other account forms (invites.forms.GameAccountForm), not Django's.
        name = self.fields["username"]
        name.label = _("Name")
        name.help_text = _(
            "Letters, digits and @ . + - _ only, at most %(most)d characters."
        ) % {"most": name.max_length}
        self.fields["password2"].label = _("Password again")
        self.fields["password2"].help_text = ""

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = user.is_superuser = True
        if commit:
            user.save()
        return user


def allowed_hosts():
    """``ALLOWED_HOSTS`` as Django applies it: with DEBUG, an empty list allows localhost."""
    if settings.DEBUG and not settings.ALLOWED_HOSTS:
        return [".localhost", "127.0.0.1", "[::1]"]
    return settings.ALLOWED_HOSTS


def time_zones():
    return sorted(zoneinfo.available_timezones() - {"localtime", "Factory"})


class LockableForm(forms.Form):
    """A form whose fields an environment variable may set (SPEC §2.1): such a field is shown
    with its value from env, disabled, and names the variable."""

    #: ``{field name: instance setting key}``.
    keys = {}

    def __init__(self, *args, values, **kwargs):
        super().__init__(*args, initial=values, **kwargs)
        for name, key in self.keys.items():
            source = instance_setting_lock(key)
            if source is not None:
                field = self.fields[name]
                field.disabled = True
                if source in operator.env_names(key):
                    field.help_text = _("Set by %(variable)s.") % {"variable": source}
                    fix = _(
                        "%(variable)s isn't one of the choices. Change it and restart Taflor."
                    ) % {"variable": source}
                else:
                    field.help_text = _("Set by the operator in %(file)s.") % {
                        "file": operator.operator_file().name
                    }
                    fix = _(
                        "%(file)s sets a value that isn't one of the choices. Change it and "
                        "restart Taflor."
                    ) % {"file": operator.operator_file().name}
                # The operator can't change a disabled field: name what to fix.
                field.error_messages["invalid_choice"] = fix

    def changed_settings(self):
        """``{key: value}`` of the fields env doesn't set."""
        return {
            key: self.cleaned_data[name]
            for name, key in self.keys.items()
            if not self.fields[name].disabled
        }


class InstanceForm(LockableForm):
    keys = INSTANCE_KEYS

    name = forms.CharField(label=_("Instance name"), max_length=NAME_MAX_LENGTH)
    # Not a URLField: its validator refuses a host name without a dot (http://nas:8000), which
    # is a fine address in a local network.
    public_url = forms.CharField(
        label=_("Public address"),
        max_length=200,
        help_text=_(
            "The address your players open, such as https://table.example.org."
        ),
    )
    language = forms.ChoiceField(
        label=_("Default language"), choices=settings.LANGUAGES
    )
    time_zone = forms.ChoiceField(label=_("Time zone"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["time_zone"].choices = [(zone, zone) for zone in time_zones()]

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError(_("Give the instance a name."))
        return name

    def clean_public_url(self):
        url = self.cleaned_data["public_url"]
        if self.fields["public_url"].disabled:
            return url
        parts = urlsplit(url.strip())
        try:
            parts.port  # noqa: B018 (raises for a port that isn't one)
        except ValueError:
            parts = None
        if parts is None or parts.scheme not in ("http", "https") or not parts.hostname:
            raise forms.ValidationError(
                _("Enter an address such as https://table.example.org.")
            )
        if parts.query or parts.fragment or parts.username or parts.password:
            raise forms.ValidationError(
                _("The address has no user name, query or fragment.")
            )
        host = parts.hostname or ""
        if ":" in host:  # IPv6, as ALLOWED_HOSTS writes it
            host = f"[{host}]"
        if not validate_host(host, allowed_hosts()):
            raise forms.ValidationError(
                _(
                    "ALLOWED_HOSTS doesn't include %(host)s. Add it there and restart "
                    "Taflor, or enter another address."
                )
                % {"host": host}
            )
        return url.strip().rstrip("/")


class AuthForm(LockableForm):
    """The sign-in methods (SPEC §4.2). The password login is always on in M1, so only game
    accounts can be switched."""

    keys = {"game_accounts": AUTH_METHODS}

    game_accounts = forms.BooleanField(
        label=_("Game accounts"),
        required=False,
        help_text=_(
            "Players without an account on the instance make one on the invite page. It "
            "belongs to that game only, and they sign in on the game's page."
        ),
    )

    def changed_settings(self):
        if self.fields["game_accounts"].disabled:
            return {}
        # The OIDC providers' entries stay as they are.
        current = instance_setting(AUTH_METHODS, methods.DEFAULT_METHODS) or []
        on = self.cleaned_data["game_accounts"]
        return {AUTH_METHODS: methods.switch(current, methods.GAME_ACCOUNT, on)}


class FirstGameForm(forms.Form):
    game = forms.CharField(label=_("Game"), max_length=api.GAME_NAME_MAX_LENGTH)
    table = forms.CharField(
        label=_("Table"), max_length=Table._meta.get_field("name").max_length
    )

    def clean_game(self):
        name = self.cleaned_data["game"].strip()
        if not name:
            raise forms.ValidationError(_("Give the game a name."))
        return name

    def clean_table(self):
        name = self.cleaned_data["table"].strip()
        if not name:
            raise forms.ValidationError(_("Give the table a name."))
        return name
