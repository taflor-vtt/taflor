"""The auth methods on the Users screen (SPEC §4.1, §4.2)."""

from django import forms
from django.utils.translation import gettext_lazy as _

AUTH_METHODS = "auth.methods"
PASSWORD = "password"
GAME_ACCOUNT = "game-account"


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
        self.lock = lock
        if lock:
            self.fields["game_accounts"].disabled = True

    def methods(self):
        return [PASSWORD] + (
            [GAME_ACCOUNT] if self.cleaned_data["game_accounts"] else []
        )
