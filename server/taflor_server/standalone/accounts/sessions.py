"""The sessions users log in with (SPEC §11.1), and the login's audit row.

``logged_in`` is the one receiver of ``user_logged_in``, for every login of
the standalone host: the password login, the admin's, a game's login page, an
OIDC provider's callback. It
indexes the session's key (``index``, the ``UserSession`` rows) and writes an
audit row ``login``. A password change gives the session a new key, so the
password pages index it too.

``end_sessions`` ends every session of a user, for the management UI's "end
all sessions". With the database backends (``db``, ``cached_db``, the
default) it also goes through the stored sessions, so it finds the ones the
index misses: from before the index, or cycled where Taflor doesn't index,
such as the Django admin's password page. With other backends it ends what
the index lists. The table sockets of ended sessions close at their next
recheck (``consumers.socket_session_key``).

Signed-cookie sessions keep nothing on the server: there is nothing to list or
end, so the index stays empty for them.
"""

from datetime import timedelta
from importlib import import_module

from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore as DatabaseStore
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


def index(request, user):
    """Index the session ``request`` now has for ``user``: after a login or after
    ``update_session_auth_hash``, which both give the session a new key. Drops the user's
    rows older than the session cookie's lifetime."""
    key = getattr(getattr(request, "session", None), "session_key", None)
    if not key or not sessions_kept():
        return
    UserSession.objects.filter(
        user=user,
        created_at__lt=timezone.now() - timedelta(seconds=settings.SESSION_COOKIE_AGE),
    ).delete()
    UserSession.objects.update_or_create(session_key=key, defaults={"user": user})


def logged_in(sender, request, user, **kwargs):
    """``user_logged_in``: index the new session and write the audit row. A game account's
    row belongs to its game, so the game's GMs see it in their audit log."""
    account = user._taflor_game_account if is_game_account(user) else None
    index(request, user)
    # An OIDC login names its method on the request (``oidc_views.callback``).
    method = getattr(request, "taflor_auth_method", None)
    audit.record(
        LOGIN,
        actor=user,
        target=account.username if account else user.get_username(),
        game=account.game if account else None,
        detail={"method": method or ("game-account" if account else "password")},
    )


def session_store():
    return import_module(settings.SESSION_ENGINE).SessionStore


def sessions_listed():
    """Whether the backend stores sessions in the database, where ``end_sessions`` finds
    every session of a user. Otherwise it finds only the indexed ones."""
    return issubclass(session_store(), DatabaseStore)


def stored_keys_of(user):
    """The keys of the stored, unexpired sessions logged in as ``user``. One pass over the
    session table, decoding each row: fine for a rare admin action on a small instance."""
    store = session_store()
    model = store.get_model_class()
    user_id = str(user.pk)
    keys = []
    rows = model.objects.filter(expire_date__gt=timezone.now()).values_list(
        "session_key", "session_data"
    )
    for key, data in rows.iterator():
        if str(store().decode(data).get(SESSION_KEY)) == user_id:
            keys.append(key)
    return keys


def end_sessions(user):
    """End every session of ``user``: the indexed ones and, with a database backend, every
    stored one logged in as ``user``. They are deleted in the backend (its cache too), and
    the user's index rows go. Returns how many sessions were ended."""
    store = session_store()
    keys = set(
        UserSession.objects.filter(user=user).values_list("session_key", flat=True)
    )
    if sessions_listed():
        keys.update(stored_keys_of(user))
    ended = 0
    for key in keys:
        session = store(session_key=key)
        if session.exists(key):
            ended += 1
        session.delete()
    UserSession.objects.filter(user=user).delete()
    return ended
