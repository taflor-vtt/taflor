"""``password_url`` for the page headers (``table/base.html``, the management UI's base): the
logged-in user's password page. A game account's is its game's (``accounts:password_change``),
an instance account's the site's (``password_change``). Empty for a visitor and for an account
without a password (made by an OIDC login): its logins are on its account page. Telling a game
account costs a query only for a ``ga+`` name (``is_game_account``), and only when a header
asks."""

from django.urls import reverse
from django.utils.functional import lazy

from taflor_server.standalone.accounts.backends import is_game_account


def _password_url(user):
    if not user.is_authenticated:
        return ""
    if is_game_account(user):
        return reverse(
            "accounts:password_change", args=[user._taflor_game_account.game.key]
        )
    if not user.has_usable_password():
        return ""
    return reverse("password_change")


def password_page(request):
    user = getattr(request, "user", None)
    if user is None:
        return {}
    return {"password_url": lazy(_password_url, str)(user)}
