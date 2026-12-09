"""``password_url`` and ``account_url`` for the page headers (the design system's shell,
``taflor_ui/base.html``). ``account_url``: an instance account's account page, its logins;
none for a game account, which has its game's password page only. ``password_url``: the
logged-in user's password page. A game account's is its game's (``accounts:password_change``),
an instance account's the site's (``password_change``). Empty for a visitor and for an account
without a password (made by an OIDC login): its logins are on its account page. Telling a game
account costs a query only for a ``ga+`` name (``is_game_account``), and only when a header
asks."""

from django.urls import reverse
from django.utils.functional import lazy

from taflor_server.standalone.accounts.backends import is_game_account
from taflor_server.standalone.accounts.logins import LOGINS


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


def _account_url(user):
    if not user.is_authenticated or is_game_account(user):
        return ""
    return reverse(LOGINS)


def password_page(request):
    user = getattr(request, "user", None)
    if user is None:
        return {}
    return {
        "password_url": lazy(_password_url, str)(user),
        "account_url": lazy(_account_url, str)(user),
    }
