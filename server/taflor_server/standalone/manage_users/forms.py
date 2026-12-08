"""The auth methods on the Users screen (SPEC §4.1, §4.2)."""

from django import forms
from django.utils.translation import gettext_lazy as _

from taflor_server.standalone.accounts.methods import GAME_ACCOUNT, SETTING, switch

AUTH_METHODS = SETTING


class AuthMethodsForm(forms.Form):
    """Whether the instance offers game accounts. The password login of instance accounts
    is always on: without it nobody could manage the instance. A locked key (``lock``, who
    set it) disables the field, so a crafted POST keeps the current value."""

    game_accounts = forms.BooleanField(
        label=_(
            "Game accounts: a game master makes accounts that log in to one game only"
        ),
        required=False,
    )

    def __init__(self, *args, methods, lock=None, **kwargs):
        super().__init__(
            *args, initial={"game_accounts": GAME_ACCOUNT in methods}, **kwargs
        )
        self.current = list(methods)
        self.lock = lock
        if lock:
            self.fields["game_accounts"].disabled = True

    def methods(self):
        """The new ``auth.methods``: the OIDC providers' entries stay as they are."""
        return switch(self.current, GAME_ACCOUNT, self.cleaned_data["game_accounts"])
