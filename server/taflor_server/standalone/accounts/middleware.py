"""Game accounts stay inside their game (SPEC §4.1): ``GameAccountMiddleware``
for HTTP, ``GameAccountSocketMiddleware`` for the table socket.

A game account gets 403 on every path but these:

- static files, uploads (``MEDIA_URL``, served to everyone anyway),
  ``/plugins/``, a game-scoped plugin (``/plugins/g/<game>/``) of its game only,
  and the frame pages of installed plugins (``/plugin-frames/<id>/<version>/…``,
  a sheet's page, served to everyone anyway: only instance-wide plugins have them);
- an invite link (``i/<token>/``): its page refuses a game account of
  another game, but tells it how to accept the invite (log out first);
- ``/favicon.ico``, which every browser asks for on every page;
- the logout and the game-account pages (``g/<game>/login/`` of any game, so
  someone else can log in on a shared computer; the password change of its own);
- ``/g/<game>/…`` of its game, but not the game's management screens
  (``/g/<game>/manage/…``), which stay closed to game accounts as the rest of
  the management UI does;
- the table endpoints of its game's tables (the core's ``table`` URLs with a
  ``pk``, ``/api/v<n>/tables/<id>/…``) and ``/api/v<n>/games/<game>/…``;
- the core's per-user endpoints the table page posts to (dice and table
  preferences, CSP reports): they hold the user's own settings, no game's.

The home page ``/`` sends it to its game's page instead.

Instance accounts and visitors pass untouched. A request only costs a query
when its user's name is a synthesized one (``ga+``).
"""

import re

from channels.db import database_sync_to_async
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.urls import Resolver404, resolve

from taflor_server.consumers import CLOSE_DENIED
from taflor_server.models import Table
from taflor_server.standalone.accounts.backends import is_game_account

_GAME_PAGE = re.compile(r"^/g/(?P<game>[^/]+)/")
_GAME_MANAGE = re.compile(r"^/g/[^/]+/manage/")
_GAME_API = re.compile(r"^/api/v\d+/games/(?P<game>[^/]+)/")
_TABLE_API = re.compile(r"^/api/v\d+/tables/(?P<table>\d+)/")
_GAME_PLUGIN = re.compile(r"^/plugins/g/(?P<game>[^/]+)/")
_TABLE_SOCKET = re.compile(r"^/ws/table/(?P<table>\d+)/$")
#: The core's ``table`` URLs that hold the user's own settings, no game's.
_PER_USER = {"dice_prefs", "prefs", "csp_report"}
#: The core's ``table`` URLs of no game and no user: an installed plugin's frame pages.
_SHARED = {"plugin_frame"}


def game_account_of(user):
    """The ``GameAccount`` of ``user``, or None for anyone else."""
    if not getattr(user, "is_authenticated", False):
        return None
    return user._taflor_game_account if is_game_account(user) else None


def _own_table(account, table_id):
    return Table.objects.filter(pk=table_id, game_id=account.game_id).exists()


def _prefixes():
    return [
        url
        for url in (settings.STATIC_URL, settings.MEDIA_URL)
        if url and url.startswith("/")
    ]


def path_allowed(account, path):
    """Whether the game account ``account`` may request ``path``."""
    if any(path.startswith(prefix) for prefix in _prefixes()):
        return True
    if path.startswith("/plugins/"):
        match = _GAME_PLUGIN.match(path)
        return match is None or match["game"] == account.game.key
    for pattern in (_GAME_PAGE, _GAME_API):
        match = pattern.match(path)
        if match:
            if match["game"] == account.game.key:
                return not _GAME_MANAGE.match(path)
            # Another game's login page, nothing else of it.
            return _url_name(path) == ("accounts", "login")
    match = _TABLE_API.match(path)
    if match:
        return _own_table(account, match["table"])
    try:
        found = resolve(path)
    except Resolver404:
        return False
    if (found.namespace, found.url_name) in {
        ("", "logout"),
        ("", "favicon"),
        ("invites", "follow"),
    }:
        return True
    if found.namespace == "table":
        if "pk" in found.kwargs:
            return _own_table(account, found.kwargs["pk"])
        return found.url_name in _PER_USER or found.url_name in _SHARED
    return False


def _url_name(path):
    try:
        found = resolve(path)
    except Resolver404:
        return None
    return found.namespace, found.url_name


class GameAccountMiddleware:
    """After ``AuthenticationMiddleware``: refuses a game account outside its
    game with 403 (``PermissionDenied``)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        account = game_account_of(getattr(request, "user", None))
        if account is not None and not path_allowed(account, request.path_info):
            if request.path_info == "/":
                return HttpResponseRedirect(f"/g/{account.game.key}/")
            raise PermissionDenied
        return self.get_response(request)


def socket_allowed(user, path):
    """Whether ``user`` may open the socket at ``path``: anyone but a game
    account, and a game account only on its game's tables."""
    account = game_account_of(user)
    if account is None:
        return True
    match = _TABLE_SOCKET.match(path)
    return match is not None and _own_table(account, match["table"])


class GameAccountSocketMiddleware:
    """Inside ``AuthMiddlewareStack``: closes a game account's socket to
    another game's table with 4403, before the consumer runs. Accepted
    first, as the consumer does it, so the browser sees the code and stops
    reconnecting."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            allowed = await database_sync_to_async(socket_allowed)(
                scope.get("user"), scope.get("path", "")
            )
            if not allowed:
                message = await receive()
                if message["type"] == "websocket.connect":
                    await send({"type": "websocket.accept"})
                    await send({"type": "websocket.close", "code": CLOSE_DENIED})
                return
        return await self.inner(scope, receive, send)
