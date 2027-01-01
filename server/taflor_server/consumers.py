import copy
import json
import logging
import time
import uuid
from collections import deque
from importlib import import_module

from asgiref.sync import async_to_sync
from channels.generic.websocket import WebsocketConsumer
from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from taflor_protocol import validator

from taflor_server import (
    archived,
    capabilities,
    combat,
    convert,
    dice,
    extensions,
    fog,
    hooks,
    locks,
    operations,
    outbox,
    permissions,
    plugin_messages,
    preferences,
    presence,
    props,
    protocol,
    saved_views,
    shaping,
    signals,
    table_settings,
    uploads,
)
from taflor_server.documents import socket as doc_socket
from taflor_server.host import ROLE_DENIED, SourceRef, display_name, get_host
from taflor_server.manage import plugin_errors
from taflor_server.models import Game, Table, TableObject
from taflor_server.protocol import ProtocolError

logger = logging.getLogger(__name__)

# The client messages checked against their schema as a whole.
ROLL_SCHEMA = validator("protocol/v3/client/roll.json")
PLUGIN_ERROR_SCHEMA = validator("protocol/v3/client/plugin.error.json")

# Close code for users who may not (or no longer) see the table; the client
# shows why instead of reconnecting.
CLOSE_DENIED = 4403
# How often a player's role is asked again while connected
# (``TableHost.recheck_role``).
MEMBERSHIP_CHECK_SECONDS = 10

#: The session backend that keeps nothing on the server: its sessions can't be ended there, so
#: the recheck never looks for them.
SIGNED_COOKIE_SESSIONS = "django.contrib.sessions.backends.signed_cookies"


def socket_session_key(scope):
    """The session key a logged-in user's socket came with, which the recheck looks up
    (``TableConsumer.is_still_member``). None for a visitor without an account (an anonymous
    viewer), without a session, and for signed-cookie sessions."""
    user = scope.get("user")
    if user is None or not user.is_authenticated:
        return None
    if settings.SESSION_ENGINE == SIGNED_COOKIE_SESSIONS:
        return None
    return getattr(scope.get("session"), "session_key", None) or None


def session_exists(key):
    """Whether the session ``key`` is still there: one lookup in the session backend
    (``SESSION_ENGINE``)."""
    return import_module(settings.SESSION_ENGINE).SessionStore().exists(key)


# Previews of one object closer together than this are dropped; the client
# sends about 20/s and the final object.update is authoritative anyway.
PREVIEW_MIN_INTERVAL = 0.04
# How long a preview permission check is reused without asking the database.
PREVIEW_CACHE_SECONDS = 2
# Bound for the per-socket preview bookkeeping (ids are client input).
PREVIEW_CACHE_SIZE = 512
# At most PING_LIMIT pings per PING_WINDOW seconds and socket; more are dropped.
PING_LIMIT = 3
# A ruler in progress is sent at most every RULER_MIN_INTERVAL seconds.
RULER_MIN_INTERVAL = 0.05
PING_WINDOW = 2
# A ghost cursor is relayed at most every CURSOR_MIN_INTERVAL seconds per
# socket; the client sends about 16/s, faster updates are dropped silently.
CURSOR_MIN_INTERVAL = 0.05
# How long a socket reuses the sender's cursor style before reading it again,
# so a change in the Appearance settings shows without a query per cursor.
CURSOR_STYLE_SECONDS = 5
# Minimum time between two "bring players here" of one GM socket.
VIEW_PULL_MIN_INTERVAL = 0.5
# At most DIE_LIMIT sets and rolls of dice per DIE_WINDOW seconds and socket;
# more are refused with the error code DIE_THROTTLED, so the client puts the
# die back.
DIE_LIMIT = 5
DIE_WINDOW = 2
DIE_THROTTLED = protocol.DIE_THROTTLED
# At most FLING_LIMIT tossed objects (``object.update`` with ``fling``) per
# FLING_WINDOW seconds and socket, apart from DIE_LIMIT: a handful of a dozen
# rolling dice passes. More are refused with the error code FLING_THROTTLED.
FLING_LIMIT = 24
FLING_WINDOW = 2
FLING_THROTTLED = protocol.FLING_THROTTLED
# A ``roll`` (SPEC §6.6) is broadcast and logged: at most DIE_LIMIT per
# DIE_WINDOW seconds and socket, more are refused with ``rate.limited``.
ROLL_THROTTLED = protocol.RATE_LIMITED
# ``plugin.error`` reports (§6.6): at most PLUGIN_ERROR_LIMIT per
# PLUGIN_ERROR_WINDOW seconds and socket, more are dropped silently; the
# message is cut to PLUGIN_ERROR_MAX_MESSAGE characters.
PLUGIN_ERROR_LIMIT = 10
PLUGIN_ERROR_WINDOW = 60
PLUGIN_ERROR_MAX_MESSAGE = 500
# What viewers, who change nothing, may still send: reading documents too (§6.6).
VIEWER_MESSAGES = ("presence.ping", "plugin.error", *doc_socket.READS)


def request_of(content):
    """The ``request`` tag of a client message, if it carries a valid one: an
    error answering it echoes the tag (§6.3)."""
    request = content.get("request")
    if isinstance(request, str) and len(request) <= protocol.MAX_REQUEST_ID:
        return request
    return None


class TableConsumer(WebsocketConsumer):
    """Server-authoritative sync of one table.

    Every change is validated, permission checked and persisted here before it
    is broadcast. The GM socket joins the ``gm`` group, player sockets join the
    ``players`` group, which never receives hidden objects (hidden by the GM
    or in unexplored fog of war).

    The role (``TableHost.role_for``) and the table's capabilities
    (``TableHost.table_capabilities``) are asked once, at connect; a GM
    stays one. A player's or viewer's role is asked again
    (``TableHost.recheck_role``, at most every ``MEMBERSHIP_CHECK_SECONDS``)
    for every message they send and every broadcast they would receive, and
    the socket is closed once it changed. The same throttled recheck looks up
    the session a logged-in user's socket came with (``socket_session_key``),
    so a logout elsewhere or an admin's "end all sessions" closes it with 4403.
    Nothing else asks the host per message: object shapes and ownership come from the cache (``shaping``),
    so moves, previews and cursors never reach it (P-7).

    All sockets of a process share one thread, so nothing here may wait for a client: what a
    socket sends goes through its ``outbox``.
    """

    async def __call__(self, scope, receive, send):
        await outbox.serve(super().__call__, scope, receive, send)

    def get_language(self):
        """The viewer's language, chosen like LocaleMiddleware does.

        Error messages are shown to the user, but a socket has no request:
        the language cookie wins, then the Accept-Language header.
        """
        code = self.scope.get("cookies", {}).get(settings.LANGUAGE_COOKIE_NAME)
        headers = dict(self.scope.get("headers", []))
        accept = headers.get(b"accept-language", b"").decode("latin-1")
        candidates = [code] if code else []
        candidates += [
            lang
            for lang, _q in translation.trans_real.parse_accept_lang_header(accept)
            if lang != "*"
        ]
        for candidate in candidates:
            try:
                return translation.get_supported_language_variant(candidate)
            except LookupError:
                continue
        return settings.LANGUAGE_CODE

    def connect(self):
        self.language = self.get_language()
        self.table = None
        # The objects the players were told are gone because this socket's
        # preview took them into the fog: they get them back when a preview
        # comes out, the move commits or the socket closes.
        self.preview_fogged = set()
        self.plugin_lock = None
        self.docs = None
        user = self.scope.get("user")
        table = (
            Table.objects.select_related("game")
            .filter(pk=self.scope["url_route"]["kwargs"]["table_id"])
            .first()
        )
        host = get_host()
        role = archived.role_at(table, user, host) if table is not None else ROLE_DENIED
        if role == Table.ROLE_DENIED:
            # Accept first, so the browser sees the close code and stops reconnecting.
            self.accept()
            self.close(code=CLOSE_DENIED)
            return
        # Table JavaScript of another version (a tab from before a deploy, or
        # newer than a rolled back server): it learns the server's version and
        # is closed without state, groups or presence, and reloads the page.
        # A client that names no version was loaded before versions existed and
        # is served as before; that tolerance can go once version 2 has shipped.
        client_version = protocol.client_protocol_version(
            self.scope.get("query_string")
        )
        if client_version not in (None, protocol.PROTOCOL_VERSION):
            self.accept()
            self.send_protocol_version()
            self.close(code=protocol.CLOSE_PROTOCOL)
            return

        self.table = table
        self.user = user
        self.role = role
        self.is_gm = role == Table.ROLE_GM
        self.is_viewer = role == Table.ROLE_VIEWER
        self.capabilities = frozenset(host.table_capabilities(table))
        self.shaper = shaping.Shaper(table, host)
        self.membership_checked_at = time.monotonic()
        self.session_key = socket_session_key(self.scope)
        self.removed = False
        # object id -> monotonic time of the last accepted preview
        self.preview_times = {}
        # object id -> (expires, hidden from players, kind, fog test or None,
        # error message or None)
        self.preview_checks = {}
        # (expires, fog.FogMaps) for the previews' fog test.
        self.preview_fog = None
        # monotonic times of the last accepted pings
        self.ping_times = deque(maxlen=PING_LIMIT)
        # monotonic times of the last accepted die sets and rolls
        self.die_times = deque(maxlen=DIE_LIMIT)
        # monotonic times of the last accepted rolls and plugin error reports
        self.roll_times = deque(maxlen=DIE_LIMIT)
        self.plugin_error_times = deque(maxlen=PLUGIN_ERROR_LIMIT)
        # monotonic times of the last accepted tosses, one per object
        self.fling_times = deque(maxlen=FLING_LIMIT)
        # the namespaced messages it sent, per type (§6.6)
        self.message_throttle = plugin_messages.Throttle()
        self.ruler_at = None
        self.view_pulled_at = None
        # Ghost cursors: whether the table shares them (kept current from
        # ``table.updated``), when this socket's last one was relayed and
        # whether others may still show it.
        self.cursors = table_settings.cursors_enabled(table)
        self.cursor_at = None
        self.cursor_shown = False
        # (monotonic time it was read, style) of this user's cursor style
        self.cursor_style = None
        # Viewers see exactly what players see.
        self.group = table.gm_group if self.is_gm else table.players_group
        async_to_sync(self.channel_layer.group_add)(self.group, self.channel_name)
        # The user's own saved views reach all their sockets here; viewers have none.
        self.views_group = None if self.is_viewer else table.user_group(user.pk)
        if self.views_group:
            async_to_sync(self.channel_layer.group_add)(
                self.views_group, self.channel_name
            )
        # Documents (§6.6): only a table with ``docs`` joins its game's document group.
        self.docs = None
        if "docs" in self.capabilities:
            self.docs = doc_socket.DocSocket(self)
            self.docs.join()
        # Who is at the table: this socket joins the list everyone else hears.
        # The name the table's people know (``TableHost.display_name``), never an internal one.
        name = (
            display_name(user, table)
            if getattr(user, "is_authenticated", False)
            else None
        )
        self.presence = presence.entry_for(user, role, name)
        self.presence_at = None
        people = presence.join(table, self.channel_name, self.presence)
        if getattr(user, "is_authenticated", False) and any(
            person["user_id"] == user.pk and person["count"] == 1 for person in people
        ):
            # The game's "last played" (the standalone cockpit's cards).
            Game.mark_played(table.game_id)
            hooks.send(hooks.member_joined, table=table, user=user)
        self.accept()
        self.send_protocol_version()
        self.send_state(people)
        presence.broadcast(table, people, exclude=self.channel_name)

    def disconnect(self, code):
        if self.table is not None:
            presence.broadcast(
                self.table, presence.leave(self.table, self.channel_name)
            )
        if self.table is not None and self.cursor_shown:
            self.cursor_shown = False
            protocol.broadcast_cursor(
                self.table,
                {"type": "cursor.leave", "by": self.user.pk},
                exclude=self.channel_name,
            )
        if self.table is not None:
            async_to_sync(self.channel_layer.group_discard)(
                self.group, self.channel_name
            )
        if self.table is not None and self.views_group:
            async_to_sync(self.channel_layer.group_discard)(
                self.views_group, self.channel_name
            )
        if self.table is not None and self.docs is not None:
            self.docs.leave()
        if self.table is not None:
            # A drag that ends with the socket: the players see the object
            # where it is again.
            for object_id in self.preview_fogged:
                protocol.show_to_players(self.table, object_id)
            self.preview_fogged.clear()

    def send_json(self, content):
        self.send(text_data=json.dumps(content))

    def send_protocol_version(self):
        """The first message of every connection: what this server speaks."""
        self.send_json({"type": "protocol", "version": protocol.PROTOCOL_VERSION})

    def send_state(self, people):
        self.plugin_lock = locks.resolve(self.table.game)
        # Players get only what they may see; the shapes come from the cache (shaping).
        objects = self.table.tableobject_set.for_state()
        if not self.is_gm:
            objects = objects.visible_to_players()
        # The names the table stores are those of the lock sent with it.
        with locks.using(self.plugin_lock):
            table = self.table.as_dict()
        self.send_json(
            {
                "type": "state",
                "server_time": protocol.server_time(),
                "me": {
                    "user_id": self.user.pk if self.user else None,
                    "is_gm": self.is_gm,
                    "role": self.role,
                    "presence_key": self.presence["key"],
                },
                "table": table,
                "capabilities": sorted(self.capabilities),
                # The game's plugin lock and the server extensions (§6.4, §7.2).
                "plugins": self.plugin_lock.entries(),
                "extensions": extensions.enabled(self.plugin_lock),
                "objects": [self.shaper.shape(obj, self.is_gm) for obj in objects],
                "showcase": protocol.get_showcase(self.table),
                "combat": combat.snapshot(combat.get_combat(self.table), self.is_gm)
                if "combat" in self.capabilities
                else None,
                "props": props.state_props(self.table),
                "looks": preferences.table_looks(self.table),
                "presence": people if "presence" in self.capabilities else [],
                "saved_views": []
                if self.is_viewer
                else saved_views.saved_views(self.table, self.user),
            }
        )

    def send_error(self, message, code, object_id=None, request=None, fields=None):
        """Refuse a message (SPEC §6.3): every error carries a code, the
        object it is about and the request it answers where there are.
        ``fields``: more of the refusal (a document's ``path`` or ``revision``)."""
        error = {"type": "error", "code": code, "message": message}
        if object_id is not None:
            error["id"] = object_id
        if request is not None:
            error["request"] = request
        if fields:
            error.update(fields)
        self.send_json(error)

    handlers = {
        "object.update": "update_object",
        "object.preview": "preview_object",
        "object.create": "create_object",
        "object.delete": "delete_object",
        "object.duplicate": "duplicate_objects",
        "object.convert": "convert_objects",
        "die.set": "set_die",
        "die.roll": "roll_die",
        "roll": "roll",
        "plugin.error": "report_plugin_error",
        "tokens.gather": "gather_character_tokens",
        "ping": "ping",
        "presence.ping": "presence_ping",
        "view.pull": "pull_view",
        "showcase.show": "show_showcase",
        "showcase.hide": "hide_showcase",
        "table.update": "update_table",
        "table.ext": "update_table_ext",
        "saved_views.set": "set_saved_views",
        "fog.reset": "reset_fog",
        "battlemap.remove": "remove_battlemap",
        "ruler": "ruler",
        "cursor": "cursor",
        "cursor.leave": "leave_cursor",
        "combat.add": "add_to_combat",
        "combat.remove": "remove_from_combat",
        "combat.roll": "roll_initiative",
        "combat.set_initiative": "set_initiative",
        "combat.begin": "begin_combat",
        "combat.next": "next_turn",
        "combat.prev": "previous_turn",
        "combat.activate": "activate_combatant",
        "combat.end": "end_combat",
        **dict.fromkeys(doc_socket.HANDLERS, "handle_doc"),
    }

    def is_still_member(self):
        """Ask the host for the user's role again (``TableHost.recheck_role``),
        a GM's too, closing the socket if it changed (SPEC §4.3).

        Throttled to one question per ``MEMBERSHIP_CHECK_SECONDS``, so
        previews at ~20/s stay cheap. Once removed, everything is dropped
        until the socket is gone. A user who lost access gets the
        ``role.denied`` error and is closed with 4403. A viewer who becomes a
        player keeps viewing until they reconnect; any other new role (a
        player who may still view, a GM who is a player now) closes the socket
        with an ordinary code and no error, so the client reconnects with that
        role.
        """
        if self.removed:
            return False
        now = time.monotonic()
        if now - self.membership_checked_at < MEMBERSHIP_CHECK_SECONDS:
            return True
        self.membership_checked_at = now
        # The session the socket came with, once per recheck: an ended one (a logout, "end all
        # sessions" in the management UI) ends the socket's access too.
        if self.session_key is not None and not session_exists(self.session_key):
            return self.deny(session_ended=True)
        # The core's part of the answer: a game that stopped being public
        # (``api.update_game``) ends its viewers' access.
        self.table.game.refresh_from_db(fields=["public_view"])
        role = self.shaper.host.recheck_role(self.table, self.user, self.role)
        if role == self.role or (self.is_viewer and role != ROLE_DENIED):
            return True
        self.removed = True
        if role != ROLE_DENIED:
            # A new role, no lost access: the client reconnects without an error.
            self.close()
            return False
        return self.deny()

    def deny(self, session_ended=False, game_archived=False, table_deleted=False):
        """End the socket's access: the ``role.denied`` error, then 4403, so the client stops
        reconnecting. Returns False, for ``is_still_member``."""
        self.removed = True
        with translation.override(self.language):
            if game_archived:
                message = _("this game is archived")
            elif table_deleted:
                message = _("this table was deleted")
            elif session_ended:
                message = _("your session has ended, please log in again")
            else:
                message = _("not a member of this table")
            self.send_error(message, protocol.ROLE_DENIED)
        self.close(code=CLOSE_DENIED)
        return False

    def receive(self, text_data=None, bytes_data=None):
        # The names a message may give are those of the lock this socket sent
        # with the state (``locks.using``), not resolved again per message.
        with translation.override(self.language), locks.using(self.plugin_lock):
            self.handle(text_data)

    def handle(self, text_data):
        # A socket that was refused in ``connect`` (no access, another protocol
        # version) has no table and changes nothing.
        if self.table is None:
            return
        if not self.is_still_member():
            return
        # A Shaper keeps the records it read; the host's changes only forget
        # the cached ones (``api.sync_source``), so each message reads afresh.
        self.shaper = shaping.Shaper(self.table, self.shaper.host)
        try:
            content = json.loads(text_data or "")
        except (ValueError, RecursionError):
            self.send_error(_("invalid json"), protocol.JSON_INVALID)
            return
        if not isinstance(content, dict):
            # JSON, but no message: the shape is wrong (§6.3, as over HTTP).
            self.send_error(
                _("a message must be a JSON object"), protocol.PAYLOAD_INVALID
            )
            return
        # The error echoes the object and the request it is about (§6.3).
        object_id = content.get("id")
        if not isinstance(object_id, str) or len(object_id) > 64:
            object_id = None
        request = request_of(content)
        message_type = content.get("type")
        if isinstance(message_type, str) and message_type.startswith("x."):
            # Namespaced messages (§6.6): their roles, not the viewer rule, say who sends them.
            self.run_handler(
                self.handle_namespaced, content, message_type, object_id, request
            )
            return
        if not isinstance(message_type, str) or message_type not in self.handlers:
            self.send_error(
                _("unknown message type"), protocol.TYPE_UNKNOWN, request=request
            )
            return
        if self.is_viewer and message_type not in VIEWER_MESSAGES:
            self.send_error(
                _("viewers cannot change the table"),
                protocol.ROLE_VIEWER,
                object_id,
                request,
            )
            return
        # The capability catalogue (SPEC §6.4) says what a message needs.
        if capabilities.missing_for_message(message_type, self.capabilities):
            self.send_error(
                _("this table does not offer this"),
                capabilities.MISSING,
                object_id,
                request,
            )
            return
        self.run_handler(
            getattr(self, self.handlers[message_type]),
            content,
            message_type,
            object_id,
            request,
        )

    def handle_namespaced(self, content):
        plugin_messages.handle(self, content, request_of(content))

    def run_handler(self, handler, content, message_type, object_id, request):
        """Run ``handler(content)``, a ``ProtocolError`` sent back as its error (§6.3)."""
        try:
            handler(content)
        except ProtocolError as error:
            self.send_error(
                str(error),
                error.code,
                object_id,
                request,
                getattr(error, "fields", None),
            )
        except Exception:
            # A malformed message must never take the socket down.
            logger.exception(
                "Table %s: failed to handle %s", self.table.pk, message_type
            )
            self.send_error(
                _("invalid message"), protocol.INTERNAL_ERROR, object_id, request
            )

    def get_object(self, content, queryset=None):
        """The object named by ``content["id"]`` as far as this user may see it."""
        return operations.get_object(
            self.table, content.get("id"), queryset, include_hidden=self.is_gm
        )

    def require_gm(self):
        if not self.is_gm:
            raise ProtocolError(
                _("only the game master may do this"), code=protocol.ROLE_DENIED
            )

    def check_player_may_move(self, obj, allowed=None):
        """Refuse unless this user may move ``obj``: the GM any, a player the
        unlocked objects they control, or every unlocked one while the GM lets
        players edit everything (``allowed``: their permissions, read if None).
        """
        if self.is_gm:
            return
        if obj.kind == TableObject.KIND_MARKER:
            if permissions.may_edit_marker(obj, self.user, False):
                return
            raise ProtocolError(
                _("not allowed to move this object"),
                code=protocol.OBJECT_LOCKED if obj.locked else protocol.ROLE_DENIED,
            )
        if obj.locked:
            raise ProtocolError(
                _("not allowed to move this object"), code=protocol.OBJECT_LOCKED
            )
        # Controllers and the source's owners first: from the database and
        # the cache, so a player's own token never asks the host (P-7).
        if obj.is_controlled_by(self.user) or (
            self.user.pk in self.shaper.owner_user_ids(obj)
        ):
            return
        if permissions.edits_all(
            allowed or permissions.current_permissions(self.table)
        ):
            return
        if not self.shaper.host.controls(obj, self.user):
            raise ProtocolError(
                _("not allowed to move this object"), code=protocol.ROLE_DENIED
            )

    def update_object(self, content):
        """``object.update``; with ``fling`` a toss (``protocol.clean_fling``,
        ``operations.update_object``): it moves like any update, rolls a die
        only where ``die.roll`` would (``check_die_change``) and counts
        against the toss budget, not ``DIE_LIMIT``.
        """
        fling = None
        now = time.monotonic()
        if "fling" in content:
            fling = protocol.clean_fling(content["fling"])
            if (
                len(self.fling_times) == FLING_LIMIT
                and now - self.fling_times[0] < FLING_WINDOW
            ):
                object_id = content.get("id")
                self.send_error(
                    _("Not so fast: wait a moment before you toss again."),
                    FLING_THROTTLED,
                    object_id
                    if isinstance(object_id, str) and len(object_id) <= 64
                    else None,
                    request_of(content),
                )
                return
        # The player's permissions, read once the object is locked.
        allowed = None

        def fields(obj):
            nonlocal allowed
            if self.is_gm:
                return protocol.GM_FIELDS
            allowed = permissions.current_permissions(self.table)
            self.check_player_may_move(obj, allowed)
            if obj.kind == TableObject.KIND_MARKER:
                return protocol.PLAYER_MARKER_FIELDS
            if permissions.edits_all(allowed):
                return protocol.PLAYER_EDIT_FIELDS
            spec = protocol.kind_spec(obj.kind)
            if spec is not None:
                # A plugin kind's playerFields.update (§7.7).
                return spec.player_object_fields
            return {
                TableObject.KIND_MEASURE: protocol.PLAYER_MEASURE_FIELDS,
                TableObject.KIND_PATH: protocol.PLAYER_PATH_FIELDS,
                TableObject.KIND_NOTE: protocol.PLAYER_NOTE_FIELDS,
                TableObject.KIND_DIE: protocol.PLAYER_DIE_FIELDS,
            }.get(obj.kind, protocol.PLAYER_FIELDS)

        def check(obj, patch):
            # A marker's data is checked by ``operations``; its owner may
            # change it whatever the table's permissions.
            if obj.kind == TableObject.KIND_MARKER:
                return
            if allowed is not None and not permissions.edits_all(allowed):
                permissions.check_update(
                    allowed,
                    obj,
                    patch.get("name", obj.name),
                    # apply_patch merges data into the stored data.
                    {**(obj.data or {}), **patch.get("data", {})},
                )

        obj, carried = operations.update_object(
            self.table,
            content.get("id"),
            content.get("patch"),
            fields=fields,
            check=check,
            include_hidden=self.is_gm,
            by=self.user.pk if self.user else None,
            fling=fling,
            roll_check=lambda obj: self.check_die_change(obj, allowed),
            as_gm=self.is_gm,
            reply_to=(self.channel_name, request_of(content)),
        )
        if fling is not None:
            self.fling_times.append(now)
        if carried:
            self.preview_checks.pop(obj.pk, None)
        for token in carried:
            self.preview_checks.pop(token.pk, None)
        # The players got the object as it is now (broadcast_upserted).
        self.preview_fogged.discard(obj.pk)
        for token in carried:
            self.preview_fogged.discard(token.pk)

    def preview_object(self, content):
        """Forward a drag preview, throttled and without a query per message.

        The permission check is cached for ``PREVIEW_CACHE_SECONDS`` and
        dropped whenever this socket hears that the object changed, so a
        player's previews may follow a switched ``edit_all`` that much late;
        the final ``object.update`` reads it afresh.

        Players don't get a preview that the fog would hide (``fog``: by the
        rule of ``fog.is_fogged``, a path by its previewed nodes too): the
        first one into the fog tells them the object is gone, like a move
        into the fog, and the first one out of it gives it back to them.
        """
        try:
            object_id = uuid.UUID(str(content.get("id")))
        except ValueError:
            raise protocol.unknown_object() from None
        now = time.monotonic()
        # Refused previews always get their error; only allowed ones are
        # thinned out.
        hidden, kind, fog_test = self.check_preview(object_id, now)
        was_fogged = object_id in self.preview_fogged
        last = self.preview_times.get(object_id)
        thinned = last is not None and now - last < PREVIEW_MIN_INTERVAL
        # Only a preview of an object the players lost to the fog may skip the
        # thinning, and only once it is out of the fog (below).
        if thinned and not was_fogged:
            return
        patch = content.get("patch")
        # A path's previews may carry its nodes, so others see vertex drags live.
        nodes = None
        if (
            kind == TableObject.KIND_PATH
            and isinstance(patch, dict)
            and "data" in patch
        ):
            patch = dict(patch)
            data = patch.pop("data")
            if not isinstance(data, dict) or set(data) != {"nodes"}:
                raise ProtocolError(_("previews may only change a path's nodes"))
            nodes = protocol.path_nodes(data["nodes"])
        patch = protocol.clean_patch(self.table, patch, protocol.TRANSFORM_FIELDS)
        if nodes is not None:
            patch["data"] = {"nodes": nodes}
        fogged = (
            not hidden
            and fog_test is not None
            and self.preview_in_fog(kind, fog_test, patch, now)
        )
        # The first preview out of the fog is never thinned out: the players
        # get the object back with it.
        if thinned and fogged:
            return
        if len(self.preview_times) >= PREVIEW_CACHE_SIZE:
            self.preview_times.clear()
        self.preview_times[object_id] = now
        if fogged and not was_fogged:
            self.preview_fogged.add(object_id)
            protocol.hide_from_players(self.table, object_id)
        elif was_fogged and not fogged:
            self.preview_fogged.discard(object_id)
            protocol.show_to_players(self.table, object_id)
        protocol.broadcast_preview(
            self.table,
            object_id,
            hidden or fogged,
            patch,
            self.user.pk,
            self.channel_name,
        )

    def preview_in_fog(self, kind, fog_test, patch, now):
        """Whether the object (``fog_test``: its stored box and whether it is a
        closed path) would lie in unexplored fog after ``patch``. The table's
        fog maps are read once per ``PREVIEW_CACHE_SECONDS``, and again after
        this socket heard that a map-layer object changed."""
        box, closed = fog_test
        box = tuple(
            patch.get(field, value)
            for field, value in zip(protocol.TRANSFORM_FIELDS, box, strict=True)
        )
        nodes = patch.get("data", {}).get("nodes")
        if nodes:
            # A vertex drag: the box as the commit will fit it to the curve.
            grown = protocol.grown_path_box(box, nodes, closed)
            if grown is not None:
                box = grown[0]
        if self.preview_fog is None or self.preview_fog[0] < now:
            self.preview_fog = (now + PREVIEW_CACHE_SECONDS, fog.FogMaps(self.table))
        return self.preview_fog[1].fogged(kind, fog.Box(*box))

    def check_kind_offered(self, kind):
        """Refuse objects of a kind this table's capabilities leave out
        (``dice``, ``paths``, ``gminfo``)."""
        if capabilities.missing_for_kind(kind, self.capabilities):
            raise ProtocolError(
                _("this table does not offer this"), code=capabilities.MISSING
            )

    def check_preview(self, object_id, now):
        """Whether players can't see the object, its kind and its fog test
        (``preview_in_fog``; None for an object the fog never hides); raise if
        this user may not move it."""
        check = self.preview_checks.get(object_id)
        if check is None or check[0] < now:
            try:
                obj = self.get_object({"id": str(object_id)})
                protocol.check_kind_available(obj.kind)
                self.check_player_may_move(obj)
                fog_test = None
                if not obj.hidden_from_players and not fog.never_fogged(obj):
                    closed = isinstance(obj.data, dict) and obj.data.get("closed")
                    fog_test = (protocol._box(obj), closed is True)
                check = (
                    now + PREVIEW_CACHE_SECONDS,
                    obj.hidden_from_players,
                    obj.kind,
                    fog_test,
                    None,
                )
            except ProtocolError as error:
                check = (now + PREVIEW_CACHE_SECONDS, False, None, None, error)
            if len(self.preview_checks) >= PREVIEW_CACHE_SIZE:
                self.preview_checks.clear()
            self.preview_checks[object_id] = check
        _expires, hidden, kind, fog_test, error = check
        if error is not None:
            raise ProtocolError(str(error), code=error.code)
        return hidden, kind, fog_test

    def create_object(self, content):
        """Create an object; with a ``request`` tag the sender alone also hears
        ``object.created`` with the new id, after the upsert."""
        kind = content.get("kind")
        if isinstance(kind, str):
            self.check_kind_offered(kind)
        # Players may create measures, markers and dice (and, if the GM allows,
        # notes and paths, or every kind). The marker's creator owns it; the
        # other kinds use controllers and ``permissions.check_create`` below.
        if kind == TableObject.KIND_GMINFO:
            # Never a player's, not even while they edit everything.
            self.require_gm()
        allowed = None if self.is_gm else permissions.current_permissions(self.table)
        edits_all = allowed is not None and permissions.edits_all(allowed)
        if allowed is not None and not (
            edits_all or permissions.may_create(allowed, kind)
        ):
            self.require_gm()
        if not protocol.kind_creatable(kind):
            raise ProtocolError(_("unknown kind"), code=protocol.KIND_UNAVAILABLE)
        request = None
        if "request" in content:
            request = protocol.clean_request_id(content["request"])
        values = {
            key: value
            for key, value in content.items()
            if key not in ("type", "kind", "request")
        }
        if self.is_gm:
            fields = protocol.CREATE_FIELDS
        elif edits_all:
            fields = protocol.PLAYER_EDIT_FIELDS
        else:
            fields = protocol.PLAYER_CREATE_FIELDS
        # Read once: the new die's default skin and the player's check use it.
        die_skin = dice.die_skin(self.user) if kind == TableObject.KIND_DIE else None

        def check(patch):
            if kind == TableObject.KIND_MARKER:
                # ``operations`` checked the data; the colour is the creator's.
                patch["data"]["color"] = protocol.marker_color(self.user)
            if self.is_gm:
                return
            if kind == TableObject.KIND_MARKER:
                # Its creator owns it (``may_edit_marker``), no controllers.
                return
            if not edits_all:
                defaults = None
                if kind == TableObject.KIND_DIE:
                    # Any sides; the value and skin it shows unless chosen.
                    defaults = protocol.die_data(
                        None,
                        {"sides": patch["data"]["sides"]},
                        default_skin=die_skin,
                    )
                permissions.check_create(
                    allowed,
                    kind,
                    patch.get("name", ""),
                    patch.get("data", {}),
                    defaults=defaults,
                )
            # A player controls what they create, a die too.
            patch["controlled_by"] = [self.user]

        obj = operations.create_object(
            self.table,
            self.user,
            kind,
            values,
            fields=fields,
            check=check,
            die_skin=die_skin,
            as_gm=self.is_gm,
        )
        if request is not None:
            self.reply_after_broadcasts(
                {"type": "object.created", "request": request, "id": str(obj.pk)}
            )

    def reply_after_broadcasts(self, message):
        """Send ``message`` to this socket through the channel layer, so it
        arrives after the broadcasts just sent."""
        async_to_sync(self.channel_layer.send)(
            self.channel_name, {"type": "table.message", "message": message}
        )

    def duplicate_objects(self, content):
        """Copy objects of this table, centred on x/y, on top of everything.

        The copies keep their offsets to each other, their look, links and
        controllers, and get their own copy of any uploaded file (deleting an
        object deletes its file). A linked token's copy shows its source's
        mirrored keys as they are now. Players copy what they may move and delete
        (``player_may_copy_or_delete``) but no object with an uploaded file, so
        they can't multiply what the table stores; their copies are theirs.
        Combat state and explored fog of war are not copied. The host copies
        its own links in ``signals.objects_duplicated``. The sender alone
        hears the new ids, in the order of ``ids``, after the upserts.
        """
        ids = protocol.clean_object_ids(content.get("ids"), protocol.MAX_DUPLICATE)
        point = protocol.clean_point(content)
        request = protocol.clean_request_id(content.get("request"))
        originals = self.table.tableobject_set.filter(pk__in=ids)
        if not self.is_gm:
            originals = originals.visible_to_players()
        originals = {
            obj.pk: obj
            for obj in originals.select_related("table").prefetch_related(
                "controlled_by"
            )
        }
        if len(originals) != len(ids):
            raise protocol.unknown_object()
        for obj in originals.values():
            protocol.check_kind_available(obj.kind)
            self.check_kind_offered(obj.kind)
        if not self.is_gm:
            allowed = permissions.current_permissions(self.table)
            for obj in originals.values():
                if not self.player_may_copy_or_delete(allowed, obj):
                    self.require_gm()
                self.check_player_may_move(obj, allowed)
                if obj.file:
                    raise ProtocolError(
                        _("only the game master may copy uploaded files"),
                        code=protocol.ROLE_DENIED,
                    )
        dx = (
            point["x"]
            - (
                min(obj.x for obj in originals.values())
                + max(obj.x + obj.width for obj in originals.values())
            )
            / 2
        )
        dy = (
            point["y"]
            - (
                min(obj.y for obj in originals.values())
                + max(obj.y + obj.height for obj in originals.values())
            )
            / 2
        )
        copies = []
        with uploads.remove_files_on_error(), transaction.atomic():
            # Before the copies are saved: see fog.lock.
            fog.lock(self.table)
            # A replacement may have removed the files read above.
            files = dict(
                self.table.tableobject_set.filter(pk__in=ids).values_list("pk", "file")
            )
            if len(files) != len(ids):
                raise protocol.unknown_object()
            for source in originals.values():
                source.file = files[source.pk]
            top = self.table.tableobject_set.aggregate(top=Max("z"))["top"]
            stacked = sorted(
                originals.values(), key=lambda obj: (obj.z, obj.created_at)
            )
            z = {obj.pk: (top or 0) + 1 + index for index, obj in enumerate(stacked)}
            for object_id in ids:
                source = originals[object_id]
                data = copy.deepcopy(source.data)
                record = self.shaper.record(source)
                if record is not None and record.mirrored_keys:
                    # The source's mirrored keys as they are now.
                    initial = operations.source_data(self.table, record)
                    for key in record.mirrored_keys:
                        data.pop(key, None)
                        if key in initial:
                            data[key] = initial[key]
                if source.kind == TableObject.KIND_MARKER:
                    # A copy is the copier's marker, in their colour.
                    data = protocol.marker_data(
                        {},
                        {
                            key: data[key]
                            for key in ("group", "style", "navigation", "ext")
                            if key in data
                        },
                    )
                    data["color"] = protocol.marker_color(self.user)
                obj = TableObject(
                    table=self.table,
                    kind=source.kind,
                    name=source.name,
                    x=protocol.clamp(source.x + dx),
                    y=protocol.clamp(source.y + dy),
                    width=source.width,
                    height=source.height,
                    rotation=source.rotation,
                    z=z[object_id],
                    layer=source.layer,
                    hidden=source.hidden,
                    locked=source.locked,
                    source=copy.deepcopy(source.source),
                    data=data,
                    # A copy of an object its kind refused is refused as well (§7.7).
                    unfit=source.unfit,
                    created_by=self.user,
                )
                if source.file:
                    uploads.copy_file(source.file, obj.file)
                obj.save()
                # A marker copy belongs to its creator alone (``may_edit_marker``).
                if source.kind != TableObject.KIND_MARKER:
                    obj.controlled_by.set(
                        source.controlled_by.all() if self.is_gm else [self.user]
                    )
                copies.append(obj)
            # Copied maps reveal around the tokens on them, copies in fog are fogged.
            operations.settle_new_objects(self.table, copies)
            signals.objects_duplicated.send(
                sender=TableObject,
                table=self.table,
                copies=[
                    (originals[object_id], obj)
                    for object_id, obj in zip(ids, copies, strict=True)
                ],
                user=self.user,
            )
        sending = shaping.Shaper(self.table, self.shaper.host)
        for obj in copies:
            protocol.broadcast_upserted(obj, was_hidden=True, shaper=sending)
        self.reply_after_broadcasts(
            {
                "type": "object.duplicated",
                "request": request,
                "ids": [str(obj.pk) for obj in copies],
            }
        )

    def convert_objects(self, content):
        """GM: turn notes into GM info or GM info into hidden notes, in place
        (``convert.convert_objects``). With a ``request`` tag the sender alone
        also hears ``object.converted`` with the ids, after the upserts."""
        self.require_gm()
        ids = protocol.clean_object_ids(content.get("ids"), convert.MAX_CONVERT)
        request = None
        if "request" in content:
            request = protocol.clean_request_id(content["request"])
        objects = convert.convert_objects(self.table, ids, content.get("to"))
        if request is not None:
            self.reply_after_broadcasts(
                {
                    "type": "object.converted",
                    "request": request,
                    "ids": [str(obj.pk) for obj in objects],
                }
            )

    def gather_character_tokens(self, content):
        """GM: place the players' tokens (``permissions.gatherable_character_tokens``)
        around a world point atomically.

        On a battlemap that snaps they take its grid and cells
        (``protocol.gather_boxes``), so it carries them from then on."""
        self.require_gm()
        point = protocol.clean_point(content)
        with transaction.atomic():
            # Keep the same lock order as every table object update: fog, then rows.
            fog.lock(self.table)
            tokens = list(
                permissions.gatherable_character_tokens(self.table)
                .select_for_update(of=("self",))
                .order_by("pk")
            )
            locked = [token for token in tokens if token.locked]
            movable = [token for token in tokens if not token.locked]
            positions = protocol.gather_boxes(self.table, movable, point, locked)
            for token in movable:
                operations.update_object(
                    self.table,
                    token.pk,
                    positions[token.pk],
                    fields=("x", "y", "width", "height"),
                    include_hidden=True,
                    by=self.user.pk,
                )
        self.reply_after_broadcasts(
            {"type": "tokens.gathered", "moved": len(movable), "locked": len(locked)}
        )

    @staticmethod
    def player_may_copy_or_delete(allowed, obj):
        """Whether a player may copy or delete ``obj`` (if they may move it):
        measures always, the kinds they may create, everything while they edit
        everything."""
        return (
            obj.kind == TableObject.KIND_MEASURE
            or permissions.edits_all(allowed)
            or permissions.may_create(allowed, obj.kind)
        )

    def show_showcase(self, content):
        """Show a source's whole picture or an image object to everyone (GM
        only).

        The picture is the provider's for the GM (``source``: a reference,
        ``protocol.source_showcase``) or the image's own file (``id``: an
        image object of this table that players see,
        ``protocol.object_showcase``); the client never names a URL.
        """
        self.require_gm()
        if "id" in content and "source" not in content:
            obj = self.get_object(content)
            protocol.set_showcase(self.table, protocol.object_showcase(obj), obj)
            return
        try:
            ref = SourceRef.from_dict(content.get("source"))
            showcase = protocol.source_showcase(self.table, self.user, ref)
        except (LookupError, TypeError, ValueError):
            raise ProtocolError(_("unknown token source")) from None
        protocol.set_showcase(self.table, showcase)

    def hide_showcase(self, content):
        self.require_gm()
        protocol.set_showcase(self.table, None)

    def delete_object(self, content):
        obj = self.get_object(content)
        # Players may delete the measures they control, like they move them,
        # the notes and paths they control while they may create those, and
        # every object they may move while they edit everything.
        if not self.is_gm:
            allowed = permissions.current_permissions(self.table)
            if not self.player_may_copy_or_delete(allowed, obj):
                self.require_gm()
            self.check_player_may_move(obj, allowed)
        operations.delete_object(
            self.table, obj, reply_to=(self.channel_name, request_of(content))
        )

    def set_die(self, content):
        """Turn a die to ``value`` (1 to its sides); see ``change_die``."""
        self.change_die(content, roll=False)

    def roll_die(self, content):
        """Roll a die: the server draws its value; see ``change_die``."""
        self.change_die(content, roll=True)

    def change_die(self, content, roll):
        """``die.set`` and ``die.roll`` of the die ``id``.

        The GM sets and rolls every die. A player only the unlocked dice they
        see and control (``check_player_may_move``: they placed it, or the GM
        made them a controller; every unlocked die with ``edit_all``) while
        the dice's ``value`` switch is on. Everyone who sees the die hears
        ``object.upserted`` with ``die: {action, value}``
        (``operations.change_die``). More than ``DIE_LIMIT`` per
        ``DIE_WINDOW`` are refused with the code ``DIE_THROTTLED``.
        """
        now = time.monotonic()
        if len(self.die_times) == DIE_LIMIT and now - self.die_times[0] < DIE_WINDOW:
            object_id = content.get("id")
            self.send_error(
                _("Not so fast: wait a moment before you set or roll a die again."),
                DIE_THROTTLED,
                object_id
                if isinstance(object_id, str) and len(object_id) <= 64
                else None,
                request_of(content),
            )
            return
        allowed = None if self.is_gm else permissions.current_permissions(self.table)
        operations.change_die(
            self.table,
            content.get("id"),
            None if roll else content.get("value"),
            roll=roll,
            check=lambda obj: self.check_die_change(obj, allowed),
            include_hidden=self.is_gm,
            by=self.user.pk,
        )
        self.die_times.append(now)

    def roll(self, content):
        """Roll an expression through the game's dice system (``roll``, SPEC
        §6.6), e.g. for a sheet: everyone gets ``dice.rolled``, the sender's
        copy echoes ``request``. A player rolls for a source (``actor``) they
        own, the GM for any; without ``actor`` the roll is the user's own.
        The dice land on ``token`` (``roll_token``), and ``context`` goes to
        the dice system with the server's checked actor and token under
        ``taflor`` (``dice.clean_context``). More than ``DIE_LIMIT`` per
        ``DIE_WINDOW`` are refused, and refused rolls count as well."""
        now = time.monotonic()
        if len(self.roll_times) == DIE_LIMIT and now - self.roll_times[0] < DIE_WINDOW:
            raise ProtocolError(
                _("Not so fast: wait a moment before you roll again."),
                code=ROLL_THROTTLED,
            )
        # Every roll counts, refused ones too: a bad token or context is
        # no way around the limit.
        self.roll_times.append(now)
        if not ROLL_SCHEMA.is_valid(content):
            raise ProtocolError(_("invalid roll"))
        if dice.manual_rolls(self.table) == "all":
            raise ProtocolError(
                pgettext(
                    "table", "This game rolls real dice: roll and enter the result"
                ),
                code=protocol.ROLL_MANUAL,
            )
        actor, name, color = None, None, dice.ROLLER
        if "actor" in content:
            actor = SourceRef.from_dict(content["actor"])
            record = self.shaper.record(actor)
            if not self.is_gm and (
                record is None or self.user.pk not in record.owner_user_ids
            ):
                # Unknown sources too: players can't probe for them.
                raise ProtocolError(
                    _("you may not roll for this character"),
                    code=protocol.ROLE_DENIED,
                )
            if record is None:
                raise ProtocolError(_("unknown token source"))
            name = record.name
            # The row shows the colour of the source's player, as the sheet's.
            color = dice.owner_color(record)
        token = self.roll_token(content["token"], actor) if "token" in content else None
        try:
            context = dice.clean_context(content.get("context"), actor, token)
        except ValueError:
            raise ProtocolError(_("invalid roll context")) from None
        try:
            result = dice.roll_expression(self.table, content["expression"], context)
        except ValueError:
            raise ProtocolError(_("this cannot be rolled")) from None
        message = dice.roll_message(
            result,
            self.user,
            name=name,
            header=content.get("label", ""),
            description=content.get("description", ""),
            actor=actor,
            color_user_id=color,
        )
        dice.record_roll(self.table, self.user, actor, result, message, token=token)
        dice.broadcast_roll(
            self.table,
            message,
            token=token,
            reply_to=(self.channel_name, request_of(content)),
        )

    def roll_token(self, object_id, actor):
        """The token a ``roll`` lands on: a token of this table the sender
        sees, and for a player one they control or one whose source is the
        roll's ``actor``. Anything else is unknown (``object.unknown``), so
        a hidden token can't be told from a missing one (SPEC §6.3)."""
        token = operations.get_object(self.table, object_id, include_hidden=self.is_gm)
        if token.kind != TableObject.KIND_TOKEN:
            raise protocol.unknown_object()
        if self.is_gm:
            return token
        if actor is not None and token.source == actor.as_dict():
            return token
        if shaping.controls(token, self.user, self.shaper):
            return token
        raise protocol.unknown_object()

    def report_plugin_error(self, content):
        """Log an error a plugin's guard caught (``plugin.error``, SPEC §6.6)
        for the server's health screen; never broadcast. Every role may send
        it; more than ``PLUGIN_ERROR_LIMIT`` per ``PLUGIN_ERROR_WINDOW`` are
        dropped silently."""
        if not PLUGIN_ERROR_SCHEMA.is_valid(content):
            raise ProtocolError(_("invalid plugin error report"))
        now = time.monotonic()
        if (
            len(self.plugin_error_times) == PLUGIN_ERROR_LIMIT
            and now - self.plugin_error_times[0] < PLUGIN_ERROR_WINDOW
        ):
            return
        self.plugin_error_times.append(now)
        logger.warning(
            # %r: the client's text, escaped, can't start a log line of its own.
            "Table %s, user %s: plugin %s %s failed in %s (%s times): %r",
            self.table.pk,
            self.user.pk if self.user else None,
            content["plugin"],
            content["version"],
            content["where"],
            content.get("count", 1),
            content["message"][:PLUGIN_ERROR_MAX_MESSAGE],
        )
        plugin_errors.record(self.table.pk, content)

    def check_die_change(self, obj, allowed):
        """Refuse unless this user may set or roll the die ``obj`` (``allowed``:
        a player's permissions): the GM every die, a player the unlocked dice
        they control while the dice's ``value`` switch is on; with ``edit_all``
        every unlocked die they see, whatever the switch."""
        if self.is_gm:
            return
        if obj.locked:
            raise ProtocolError(_("This die is locked."), code=protocol.OBJECT_LOCKED)
        try:
            self.check_player_may_move(obj, allowed)
        except ProtocolError:
            raise ProtocolError(
                _(
                    "Only the game master and whoever controls a die may set or roll it."
                ),
                code=protocol.ROLE_DENIED,
            ) from None
        permissions.check_die_change(allowed)

    def ping(self, content):
        """Show a world position to everyone, GM and players alike.

        Pings beyond ``PING_LIMIT`` per ``PING_WINDOW`` are dropped without
        an error, like thinned-out previews; the client throttles the same way.
        """
        if not self.is_gm and not permissions.current_permissions(self.table)["ping"]:
            raise ProtocolError(
                _("The game master has switched pings off."), code=protocol.ROLE_DENIED
            )
        point = protocol.clean_point(content)
        now = time.monotonic()
        if (
            len(self.ping_times) == PING_LIMIT
            and now - self.ping_times[0] < PING_WINDOW
        ):
            return
        self.ping_times.append(now)
        protocol.broadcast_ping(
            self.table,
            {
                **point,
                "by": self.user.pk,
                "name": self.presence["name"],
                "gm": self.is_gm,
                "style": preferences.ping_style(self.user),
            },
            exclude=self.channel_name,
        )

    def presence_ping(self, content):
        """A heartbeat: answer ``presence.pong`` with the client's ``t`` at once,
        keep this socket at the table and store the round trip time the client
        measured last (``rtt``, ms). Pings closer than
        ``presence.PING_MIN_INTERVAL`` are dropped without an answer.
        """
        stamp = content.get("t")
        if (
            isinstance(stamp, bool)
            or not isinstance(stamp, int | float)
            or not abs(stamp) < 1e15
        ):
            raise ProtocolError(_("t must be a number"))
        rtt = presence.clean_rtt(content.get("rtt"))
        now = time.monotonic()
        if (
            self.presence_at is not None
            and now - self.presence_at < presence.PING_MIN_INTERVAL
        ):
            return
        self.presence_at = now
        self.send_json({"type": "presence.pong", "t": stamp})
        people = presence.heartbeat(self.table, self.channel_name, self.presence, rtt)
        if people is not None:
            presence.broadcast(self.table, people)

    def ruler(self, content):
        """Show a measurement in progress to everyone else; nothing is stored.

        ``from``/``to`` are world points; ``clear`` ends the measurement.
        Updates closer than ``RULER_MIN_INTERVAL`` are dropped silently, a
        clear always passes.
        """
        message = {
            "by": self.user.pk,
            "name": self.presence["name"],
            "gm": self.is_gm,
        }
        if content.get("clear") is True:
            message["clear"] = True
            self.ruler_at = None
        else:
            start, end = content.get("from"), content.get("to")
            if not isinstance(start, dict) or not isinstance(end, dict):
                raise ProtocolError(_("from and to must be points"))
            message["from"] = protocol.clean_point(start)
            message["to"] = protocol.clean_point(end)
            now = time.monotonic()
            if self.ruler_at is not None and now - self.ruler_at < RULER_MIN_INTERVAL:
                return
            self.ruler_at = now
        protocol.broadcast_ruler(self.table, message, exclude=self.channel_name)

    def cursor(self, content):
        """Show this user's mouse pointer to everyone else; nothing is stored.

        Dropped silently while the GM has switched ghost cursors off, and
        when it comes sooner than ``CURSOR_MIN_INTERVAL`` after the last one.
        """
        if not self.cursors:
            return
        point = protocol.clean_point(content)
        now = time.monotonic()
        if self.cursor_at is not None and now - self.cursor_at < CURSOR_MIN_INTERVAL:
            return
        self.cursor_at = now
        self.cursor_shown = True
        protocol.broadcast_cursor(
            self.table,
            {
                "type": "cursor",
                **point,
                "by": self.user.pk,
                "name": self.presence["name"],
                "gm": self.is_gm,
                "style": self.current_cursor_style(now),
            },
            exclude=self.channel_name,
        )

    def current_cursor_style(self, now):
        """The user's cursor style, read again every ``CURSOR_STYLE_SECONDS``."""
        if (
            self.cursor_style is None
            or now - self.cursor_style[0] > CURSOR_STYLE_SECONDS
        ):
            self.cursor_style = (now, preferences.cursor_style(self.user))
        return self.cursor_style[1]

    def leave_cursor(self, content):
        """The pointer left the table (or the tab was hidden): others drop it."""
        if not self.cursor_shown:
            return
        self.cursor_shown = False
        self.cursor_at = None
        protocol.broadcast_cursor(
            self.table,
            {"type": "cursor.leave", "by": self.user.pk},
            exclude=self.channel_name,
        )

    def pull_view(self, content):
        """Bring every player's camera to the rectangle the GM sees.

        With ``x`` and ``y`` (a point the GM picked, e.g. by right-click)
        the rectangle keeps its size but is centred on that point.
        """
        self.require_gm()
        rect = protocol.clean_rect(content.get("rect"))
        if "x" in content or "y" in content:
            rect = protocol.centre_rect(rect, content.get("x"), content.get("y"))
        now = time.monotonic()
        if (
            self.view_pulled_at is not None
            and now - self.view_pulled_at < VIEW_PULL_MIN_INTERVAL
        ):
            return
        self.view_pulled_at = now
        protocol.broadcast_view_pull(self.table, rect, self.user.pk)

    def update_table(self, content):
        """GM: change the table's name, cloth, battlemap defaults or start view."""
        self.require_gm()
        self.table = operations.update_table(self.table, content.get("patch"))
        self.cursors = table_settings.cursors_enabled(self.table)

    def update_table_ext(self, content):
        """GM: replace what a plugin keeps on the table (``table.ext``)."""
        self.table = table_settings.set_ext(
            self.table,
            content.get("plugin"),
            content.get("value"),
            self.is_gm,
            reply_to=(self.channel_name, request_of(content)),
        )

    def set_saved_views(self, content):
        """Replace this user's own saved views; their sockets get them back."""
        saved_views.replace_saved_views(
            self.table, self.user, content.get("saved_views")
        )

    def reset_fog(self, content):
        """GM: explore a battlemap's fog of war afresh (see ``fog.py``)."""
        self.require_gm()
        operations.reset_fog(self.table, self.get_object(content))

    def remove_battlemap(self, content):
        """GM: make a battlemap a plain image again (``operations.remove_battlemap``)."""
        self.require_gm()
        operations.remove_battlemap(self.table, self.get_object(content))

    def add_to_combat(self, content):
        combat.add(self.table, content.get("token_ids"), self.user, self.is_gm)

    def remove_from_combat(self, content):
        combat.remove(self.table, content.get("token_ids"), self.user, self.is_gm)

    def roll_initiative(self, content):
        """Roll initiative as the token's source says (``combat.initiative_spec``).

        The rolls show in the dice tray and the host's roll log, in the
        colour of the token's player. When the game rolls initiative with real
        dice (``dice.manual_rolls``) nothing is rolled and one ``combat.manual``
        without a token asks the client to enter them all by hand. A token
        without a way to roll (no spec, ``InitiativeSpec.manual``, an
        expression the dice can't roll) gets a ``combat.manual`` of its own,
        and the others still roll.
        """
        combatants = combat.combatants_to_roll(
            self.table, content, self.user, self.is_gm
        )
        if not combatants:
            return
        manual_text = pgettext("table", "Roll your dice and enter the result")
        if dice.manual_rolls(self.table) != "none":
            self.send_error(manual_text, combat.MANUAL, None, request_of(content))
            return
        # The rolls of one request share a card in the dice tray.
        batch = str(uuid.uuid4()) if len(combatants) > 1 else None
        by_hand = []
        for combatant in combatants:
            token = combatant.token
            spec = combat.initiative_spec(token, self.shaper)
            result = None
            if spec is not None and not spec.manual:
                try:
                    result = dice.roll_expression(self.table, spec.expression)
                except ValueError:
                    result = None
            if result is None or result.total is None:
                by_hand.append(token)
                continue
            message = dice.roll_message(
                result,
                self.user,
                name=token.name,
                header=_("Initiative"),
                description=spec.label,
                actor=token.source_ref,
                color_user_id=dice.owner_color(self.shaper.record(token)),
            )
            message["initiative"] = True
            dice.record_roll(
                self.table, self.user, token.source_ref, result, message, token=token
            )
            dice.broadcast_roll(
                self.table, message, token=token, batch=batch, initiative=True
            )
            # Checked again under the combat's lock: of two quick rolls for
            # one token, only the first is stored.
            combat.store_initiative(
                self.table, token.pk, result.total, keep_rolled=True
            )
        for token in by_hand:
            self.send_error(
                manual_text, combat.MANUAL, str(token.pk), request_of(content)
            )

    def set_initiative(self, content):
        combat.set_initiative(self.table, content, self.user, self.is_gm)

    def begin_combat(self, content):
        combat.begin(self.table, self.is_gm)

    def next_turn(self, content):
        combat.step(self.table, 1, self.user, self.is_gm)

    def previous_turn(self, content):
        combat.step(self.table, -1, self.user, self.is_gm)

    def activate_combatant(self, content):
        combat.activate(self.table, content.get("token_id"), self.is_gm)

    def end_combat(self, content):
        combat.end(self.table, self.is_gm)

    # -- documents (§6.6): the handlers are in documents/socket.py ----------------------

    def handle_doc(self, content):
        self.docs.handle(content)

    def doc_event(self, event):
        """A change of the game's documents (``documents.fanout``)."""
        if self.docs is None or not self.is_still_member():
            return
        with translation.override(self.language), locks.using(self.plugin_lock):
            self.docs.event(event)

    def table_archived(self, event):
        """The game was archived (``archived.close_tables``): access ends."""
        if not self.removed:
            self.deny(game_archived=True)

    def table_deleted(self, event):
        """The table was deleted (``api.delete_table``): access ends."""
        if not self.removed:
            self.deny(table_deleted=True)

    def table_message(self, event):
        if event.get("exclude") == self.channel_name:
            return
        if not self.is_still_member():
            return
        message = event["message"]
        # A reply's request tag goes only to the socket that asked (§6.6 roll).
        reply_to = event.get("reply_to")
        if reply_to is not None and reply_to[0] == self.channel_name and reply_to[1]:
            message = {**message, "request": reply_to[1]}
        # What the table's capabilities leave out is not sent either (§6.4).
        if capabilities.missing_for_message(message["type"], self.capabilities):
            return
        if message["type"] == "table.updated":
            self.cursors = message["table"]["settings"]["cursors"] is not False
        elif message["type"] == "cursor" and not self.cursors:
            return
        changed = None
        if message["type"] == "object.upserted":
            changed = message["object"]["id"]
            if message["object"].get("layer") == TableObject.LAYER_MAP:
                # A map moved, or its fog changed: the previews read the fog anew.
                self.preview_fog = None
        elif message["type"] == "object.deleted":
            changed = message["id"]
            self.preview_fog = None
        if changed is not None:
            self.preview_checks.pop(uuid.UUID(changed), None)
            # The players got the object as it is now.
            self.preview_fogged.discard(uuid.UUID(changed))
        self.send_json(message)
