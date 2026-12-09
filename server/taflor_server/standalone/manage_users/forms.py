"""The auth methods and the OIDC providers on the Users screen (SPEC §4.1, §4.2)."""

import hashlib

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.utils.translation import gettext_lazy as _

from taflor_server.standalone.accounts import providers
from taflor_server.standalone.accounts.methods import GAME_ACCOUNT, SETTING, switch

AUTH_METHODS = SETTING


def extension_field(method_id):
    """The form field of an extension's method: named after its id, so a POST switches the
    method it was shown for even when the methods changed since."""
    return "extension_" + hashlib.sha256(method_id.encode()).hexdigest()[:16]


class AuthMethodsForm(forms.Form):
    """Whether the instance offers game accounts, and each login method of an active server
    extension (``extension_methods``, ``{id: method}``). The password login of instance accounts
    is always on: without it nobody could manage the instance. A locked key (``lock``, who
    set it) disables the fields, so a crafted POST keeps the current value. The OIDC providers
    have their own pages."""

    game_accounts = forms.BooleanField(
        label=_(
            "Game accounts: players make them on the invite page, for one game only"
        ),
        required=False,
    )

    def __init__(self, *args, methods, lock=None, extension_methods=None, **kwargs):
        super().__init__(
            *args, initial={"game_accounts": GAME_ACCOUNT in methods}, **kwargs
        )
        self.current = list(methods)
        self.lock = lock
        self.extension_ids = {}
        for method_id, method in (extension_methods or {}).items():
            name = extension_field(method_id)
            self.extension_ids[name] = method_id
            self.fields[name] = forms.BooleanField(
                label=_("%(label)s: a login of a server extension (%(id)s)")
                % {"label": method.label, "id": method_id},
                required=False,
                initial=method_id in methods,
            )
        if lock:
            for field in self.fields.values():
                field.disabled = True

    def extension_fields(self):
        return [self[name] for name in self.extension_ids]

    def methods(self):
        """The new ``auth.methods``: the OIDC providers' entries stay as they are."""
        result = switch(self.current, GAME_ACCOUNT, self.cleaned_data["game_accounts"])
        for name, method_id in self.extension_ids.items():
            result = switch(result, method_id, self.cleaned_data[name])
        return result


class ProviderForm(forms.Form):
    """An OIDC provider in the database (``auth.oidc``, SPEC §4.2), and whether the instance
    offers it (``auth.methods``). A provider of the operator file (``locked``) keeps its fields:
    only ``offered`` stays open, unless the operator set ``auth.methods`` too (``methods_lock``).
    There is no field for a secret: it comes only from the environment or ``taflor.toml``."""

    name = forms.CharField(
        label=_("Name"),
        max_length=40,
        help_text=_(
            "Lower-case letters, digits and hyphens, such as phasesix. It is part of the "
            "redirect URI and can't change later."
        ),
    )
    label = forms.CharField(
        label=_("Label"),
        max_length=providers.MAX_LABEL,
        help_text=_('What the login button says after "Log in with".'),
    )
    issuer = forms.CharField(
        label=_("Issuer"),
        max_length=providers.MAX_TEXT,
        help_text=_(
            "The provider's issuer URL, such as https://id.example.org. Taflor reads its "
            "settings from /.well-known/openid-configuration below it."
        ),
    )
    client_id = forms.CharField(
        label=_("Client ID"),
        max_length=providers.MAX_TEXT,
        help_text=_("The ID the provider gave this instance when you registered it."),
    )
    scopes = forms.CharField(
        label=_("Scopes"),
        max_length=500,
        initial=" ".join(providers.DEFAULT_SCOPES),
        help_text=_("Separated by spaces. openid is needed."),
    )
    create_accounts = forms.BooleanField(
        label=_("A first login makes an account"),
        required=False,
        help_text=_(
            "Off: only people with an invite, or who connected this login to their account, "
            "get in. On: everyone with a login at this provider gets an account here."
        ),
    )
    offered = forms.BooleanField(
        label=_("Offer this login on the login and invite pages"), required=False
    )

    def __init__(
        self, *args, provider=None, offered=False, methods_lock=None, **kwargs
    ):
        initial = {"offered": offered}
        if provider is not None:
            initial.update(
                name=provider.name,
                label=provider.label,
                issuer=provider.issuer,
                client_id=provider.client_id,
                scopes=" ".join(provider.scopes),
                create_accounts=provider.create_accounts,
            )
        super().__init__(*args, initial=initial, **kwargs)
        self.provider = provider
        self.methods_lock = methods_lock
        if provider is not None:
            self.fields["name"].disabled = True
            if provider.locked:
                for name in (
                    "label",
                    "issuer",
                    "client_id",
                    "scopes",
                    "create_accounts",
                ):
                    self.fields[name].disabled = True
        if methods_lock:
            self.fields["offered"].disabled = True

    @property
    def editable(self):
        return not (self.provider and self.provider.locked and self.methods_lock)

    def clean_name(self):
        name = self.cleaned_data["name"]
        if self.provider is None:
            if not providers.NAME_RE.fullmatch(name):
                raise forms.ValidationError(
                    _("Lower-case letters, digits and inner hyphens only.")
                )
            if name in providers.providers():
                raise forms.ValidationError(
                    _("A provider of this name exists already.")
                )
        return name

    def clean_issuer(self):
        issuer = self.cleaned_data["issuer"].strip()
        try:
            providers.check_issuer(issuer)
        except ValueError:
            raise forms.ValidationError(
                _(
                    "An https URL without user, query or fragment, such as https://id.example.org."
                )
            ) from None
        return issuer

    def clean_scopes(self):
        scopes = self.cleaned_data["scopes"].split()
        if not all(providers.SCOPE_RE.fullmatch(scope) for scope in scopes):
            raise forms.ValidationError(
                _("Scopes are words without quotes or backslashes.")
            )
        if "openid" not in scopes:
            raise forms.ValidationError(_("openid is needed."))
        return list(dict.fromkeys(scopes))

    def stored(self):
        """The provider's entry in ``auth.oidc``, checked like the operator file's."""
        data = {
            "label": self.cleaned_data["label"],
            "issuer": self.cleaned_data["issuer"],
            "client_id": self.cleaned_data["client_id"],
            "scopes": self.cleaned_data["scopes"],
            "create_accounts": self.cleaned_data["create_accounts"],
        }
        providers.clean(self.cleaned_data["name"], data, secret_allowed=False)
        return data


#: The start of the user names the standalone host makes for game accounts (``ga+``): an
#: instance account named so couldn't log in, since the logins take it for a game account.
GAME_ACCOUNT_PREFIX = "ga+"


class AccountForm(UserCreationForm):
    """A new instance account on the Users screen: name, optional email, and a password
    the password validators accept, as in the setup wizard. Neither staff nor admin."""

    email = forms.EmailField(label=_("Email address"), required=False)

    class Meta(UserCreationForm.Meta):
        fields = ("username", "email")

    def clean_username(self):
        username = self.cleaned_data.get("username")
        if username and username.casefold().startswith(GAME_ACCOUNT_PREFIX):
            raise forms.ValidationError(
                _(
                    "A name may not start with “ga+”: Taflor keeps that for game accounts."
                )
            )
        return super().clean_username()

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = user.is_superuser = False
        if commit:
            user.save()
        return user
