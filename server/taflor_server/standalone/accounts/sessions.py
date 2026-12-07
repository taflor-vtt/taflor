"""The sessions users log in with (SPEC §11.1), and the login's audit row.

``logged_in`` is the one receiver of ``user_logged_in``, for every login of
the standalone host: the password login, the admin's, a game's login page. It
writes the session's key to the index (``UserSession``) and an audit row
``login``. ``end_sessions`` ends what the index lists, for the management UI's
"end all sessions"; the table sockets of those sessions close at their next
recheck (``consumers.socket_session_key``).

Signed-cookie sessions keep nothing on the server: there is nothing to list or
end, so the index stays empty for them.
"""

from datetime import timedelta
from importlib import import_module

from django.conf import settings
from django.utils import timezone

from taflor_server.installs import audit
from taflor_server.standalone.accounts.backends import is_game_account
from taflor_server.standalone.models import UserSession

#: The audit action of a login.
LOGIN = "login"
SIGNED_COOKIES = "django.contrib.sessions.backends.signed_cookies"


def sessions_kept():
    """Whether the session backend keeps sessions on the server, so they can be ended there."""
    return settings.SESSION_ENGINE != SIGNED_COOKIES


def logged_in(sender, request, user, **kwargs):
    """``user_logged_in``: index the new session and write the audit row. A game account's
    row belongs to its game, so the game's GMs see it in their audit log."""
    account = user._taflor_game_account if is_game_account(user) else None
    session = getattr(request, "session", None)
    key = getattr(session, "session_key", None)
    if key and sessions_kept():
        UserSession.objects.filter(
            user=user,
            created_at__lt=timezone.now()
            - timedelta(seconds=settings.SESSION_COOKIE_AGE),
        ).delete()
        UserSession.objects.update_or_create(session_key=key, defaults={"user": user})
    audit.record(
        LOGIN,
        actor=user,
        target=account.username if account else user.get_username(),
        game=account.game if account else None,
        detail={"method": "game-account" if account else "password"},
    )


def end_sessions(user):
    """End every indexed session of ``user``: deleted in the session backend, their rows
    gone. Returns how many there were."""
    store = import_module(settings.SESSION_ENGINE).SessionStore
    keys = list(
        UserSession.objects.filter(user=user).values_list("session_key", flat=True)
    )
    for key in keys:
        store(session_key=key).delete()
    UserSession.objects.filter(user=user, session_key__in=keys).delete()
    return len(keys)
