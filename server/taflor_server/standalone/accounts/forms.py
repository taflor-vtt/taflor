"""The game login form (``g/<game>/login/``)."""

from django import forms
from django.contrib.auth import authenticate
from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext_lazy as _

from taflor_server.standalone.accounts import limits
from taflor_server.standalone.accounts.backends import game_account_name_key


class GameLoginForm(forms.Form):
    username = forms.CharField(
        label=_("Name"),
        max_length=64,
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username"}),
    )
    password = forms.CharField(
        label=_("Password"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def __init__(self, request, game, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.game = game
        self.user = None

    def clean(self):
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")
        if username is None or password is None:
            return self.cleaned_data
        wait = forms.ValidationError(
            _("Too many wrong passwords. Try again in 15 minutes.")
        )
        if limits.blocked(self.request, game_account_name_key(self.game, username)):
            raise wait
        try:
            self.user = authenticate(
                self.request, game=self.game, username=username, password=password
            )
        except PermissionDenied:
            raise wait from None
        if self.user is None:
            raise forms.ValidationError(
                _("This name and password don't match an account of this game.")
            )
        return self.cleaned_data
