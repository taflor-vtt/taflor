"""Who may log in how (SPEC §4.1, §4.2).

- ``InstanceAccountBackend``: Django's password login (``ModelBackend``) for
  instance accounts. It refuses game accounts, so their synthesized
  ``ga+<game pk>+<name>`` never logs in at ``/accounts/login/`` or the admin.
- ``GameAccountBackend``: the ``game-account`` method, a game's account by its
  name, only on that game's login page (``authenticate(request, game=…,
  username=…, password=…)``).
- ``OidcBackend``: the backend an ``oidc:<name>`` login names
  (``accounts.oidc_views``). It authenticates nothing itself: the callback
  checked the provider's ID token. It loads the session's user and refuses
  game accounts.

Both count wrong passwords (``limits``) and refuse a login that has to wait
with ``PermissionDenied``, which stops ``authenticate`` at once.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied

from taflor_server.standalone.accounts import limits
from taflor_server.standalone.models import GameAccount, normalize_game_username


def is_game_account(user):
    """Whether ``user`` is a game account. Only a synthesized name (``ga+``)
    costs a query, once per user object; every other user none."""
    if user is None or not getattr(user, "pk", None):
        return False
    if not user.get_username().startswith("ga+"):
        return False
    if not hasattr(user, "_taflor_game_account"):
        user._taflor_game_account = (
            GameAccount.objects.select_related("game").filter(user_id=user.pk).first()
        )
    return user._taflor_game_account is not None


def game_account_name_key(game, username):
    """The rate limit's name for ``username`` in ``game``, folded as the
    account lookup folds it."""
    return f"ga:{game.pk}:{normalize_game_username(username).lower()}"


class InstanceAccountBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if "game" in kwargs:
            # A game's login page: the game account backend's alone.
            return None
        if username is None:
            username = kwargs.get(get_user_model().USERNAME_FIELD)
        name_key = f"user:{username}" if isinstance(username, str) else None
        if request is not None and limits.blocked(request, name_key):
            raise PermissionDenied
        user = super().authenticate(request, username, password, **kwargs)
        if user is None and request is not None and password is not None:
            limits.failed(request, name_key)
        return user

    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user) and not is_game_account(user)


class GameAccountBackend(ModelBackend):
    def authenticate(self, request, game=None, username=None, password=None, **kwargs):
        if game is None or not isinstance(username, str) or password is None:
            return None
        name_key = game_account_name_key(game, username)
        if request is not None and limits.blocked(request, name_key):
            raise PermissionDenied
        account = GameAccount.objects.of(game, username)
        if account is None:
            # As ModelBackend: hash anyway, so the time doesn't tell whether
            # the name exists.
            get_user_model()().set_password(password)
        elif account.user.check_password(password) and self.user_can_authenticate(
            account.user
        ):
            return account.user
        if request is not None:
            limits.failed(request, name_key)
        return None

    def user_can_authenticate(self, user):
        # Never staff or superuser (§4.1), whatever the admin set.
        return (
            super().user_can_authenticate(user)
            and not user.is_staff
            and not user.is_superuser
        )


class OidcBackend(ModelBackend):
    def authenticate(self, request, **kwargs):
        # Never a password: an OIDC login logs in through its callback alone.
        return None

    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user) and not is_game_account(user)
