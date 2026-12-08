"""Namespaced messages ``x.<id>.<name>`` of plugins and server extensions (SPEC §6.6, §7.11).

A plugin manifest declares its messages under ``messages`` (``relay``, or ``query`` of 1.x), and a
server extension registers its own in ``registry.messages`` (``command``, or ``relay``). The socket
(``consumers.TableConsumer``) hands every message whose type starts with ``x.`` to ``handle``,
which refuses it unless:

- ``<id>`` is enabled for the game, and the message is declared there: by a plugin of the game's
  lock (``declared``) or by a server extension the game has (``extensions.enabled_ids``).
  ``plugin.disabled`` for a bundled plugin or an active extension the game has off,
  ``message.unregistered`` for any other name, and for a ``query`` until 1.x (§14.5).
- the sender's role is one of the message's ``roles`` (``role.viewer`` for a viewer, else
  ``role.denied``),
- the socket sent fewer than the message's ``rate`` (``rate.limited``), by default
  ``DEFAULT_RATE`` and never more than ``RATE_CEILING`` a second,
- the payload is at most ``PAYLOAD_MAX_BYTES`` as JSON (``payload.too_large``) and valid against
  the declared schema (``payload.invalid``), within the check budget of the plugin kinds.

The wire shapes (``protocol/v3/client/x-message.json``, ``server/x-message.json``):

- the client sends ``{"type": "x.<id>.<name>", "payload"?: any, "request"?: tag}``,
- a ``relay`` goes to ``all`` (the sender too), ``gm`` or the ``others`` as
  ``{"type", "payload", "by": user id or null}``, and a ``command`` goes to the extension's
  handler, which returns a reply or None,
- with a ``request`` the sender gets ``{"type": "message.done", "request", "reply"?}`` once the
  server took it, or the ``error`` that echoes the tag.
"""

import json
import logging
import posixpath
import re
import time
from collections import deque
from dataclasses import dataclass, field

from django.db import transaction
from django.utils.translation import gettext as _

from taflor_server import bundled, plugin_kinds

logger = logging.getLogger(__name__)

#: The largest payload, encoded as compact JSON.
PAYLOAD_MAX_BYTES = 64 * 1024
#: The rate of a message that declares none: ``(count, seconds)``.
DEFAULT_RATE = (10, 1.0)
#: The most messages of one type a socket may send a second, whatever the message declares.
RATE_CEILING = 50
#: A namespaced wire type (``common/v1.json`` ``namespacedType``).
TYPE_RE = re.compile(r"x\.([a-z0-9][a-z0-9-]{1,31})\.([a-z0-9][a-z0-9-]{0,31})")
RATE_RE = re.compile(r"([1-9][0-9]{0,5})/([sm])")
MODES = ("relay", "command", "query")
TARGETS = ("all", "gm", "others")
ROLES = ("gm", "player", "viewer")
#: The keys a client's namespaced message may have.
CLIENT_KEYS = frozenset({"type", "payload", "request"})


@dataclass(frozen=True)
class MessageSpec:
    """One declared message ``type`` (``x.<id>.<name>``) of ``owner`` (a plugin or extension id).

    ``to`` is a relay's target, ``roles`` who may send it, ``validator`` its payload's schema
    (``plugin_kinds.counted_validator``), ``rate`` ``(count, seconds)`` and ``handler`` a
    command's function (``registry.messages``)."""

    type: str
    owner: str
    mode: str
    roles: frozenset
    validator: object = field(compare=False, repr=False)
    to: str | None = None
    rate: tuple = DEFAULT_RATE
    handler: object = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class Message:
    """What a command's handler gets: the message's ``type`` and ``payload``, the ``table`` it
    came from, the sender (``user``, anonymous for a visitor) and their ``role``."""

    type: str
    payload: object
    table: object
    user: object
    role: str


def parse_rate(text):
    """``"<n>/s"`` or ``"<n>/m"`` as ``(count, seconds)``, capped at ``RATE_CEILING`` a second;
    None for anything else. Without a rate: ``DEFAULT_RATE``."""
    if text is None:
        return DEFAULT_RATE
    match = RATE_RE.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        return None
    count, seconds = int(match[1]), 1.0 if match[2] == "s" else 60.0
    if count / seconds > RATE_CEILING:
        return (RATE_CEILING, 1.0)
    return (count, seconds)


def schema_validator(schema, size=None):
    """``(validator, problems)`` of a payload's JSON Schema, with the bounds of a plugin kind's
    ``dataSchema`` (``plugin_kinds.schema_problems``)."""
    problems = plugin_kinds.schema_problems(schema, size=size)
    if problems:
        return None, problems
    return plugin_kinds.counted_validator(schema), []


def spec_of(owner, entry, read):
    """The ``MessageSpec`` of a manifest's ``messages`` entry of plugin ``owner``, or None, logged,
    when it can't be used. ``read(path)`` gives a file of the plugin as bytes, or None."""
    if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
        return None
    message_type = f"x.{owner}.{entry['name']}"
    path = entry.get("schema")
    raw = read(posixpath.normpath(path)) if isinstance(path, str) else None
    problems = ["its schema is missing"] if raw is None else []
    validator = None
    if raw is not None:
        try:
            schema = json.loads(raw)
        except ValueError:
            problems = ["its schema is no JSON"]
        else:
            validator, problems = schema_validator(schema, size=len(raw))
    rate = parse_rate(entry.get("rate"))
    if rate is None:
        problems.append("its rate is not '<n>/s' or '<n>/m'")
    mode = entry.get("mode")
    roles = entry.get("roles")
    if mode not in ("relay", "query"):
        problems.append("a manifest declares relay or query messages")
    if mode == "relay" and entry.get("to", "all") not in TARGETS:
        problems.append("its target is not all, gm or others")
    if not isinstance(roles, list) or not roles or not set(roles) <= set(ROLES):
        problems.append("its roles are not gm, player or viewer")
    if problems:
        logger.warning("message %s left out: %s", message_type, "; ".join(problems))
        return None
    return MessageSpec(
        message_type,
        owner,
        mode,
        frozenset(roles),
        validator,
        to=entry.get("to", "all") if mode == "relay" else None,
        rate=rate,
    )


def from_manifest(plugin, manifest, read):
    """``{type: MessageSpec}`` of the plugin ``plugin``'s manifest ``messages``."""
    found = {}
    for entry in manifest.get("messages", ()):
        spec = spec_of(plugin, entry, read)
        if spec is not None:
            found[spec.type] = spec
    return found


def bundled_messages():
    """``{type: MessageSpec}`` of the bundled plugins' messages, once per bundle."""

    def compute():
        found = {}
        for plugin in bundled.plugins():
            folder = plugin.folder.resolve()

            def read(path, folder=folder):
                file = (folder / path).resolve()
                if not file.is_relative_to(folder) or not file.is_file():
                    return None
                return file.read_bytes()

            found.update(from_manifest(plugin.id, plugin.manifest, read))
        return found

    return bundled.derived("plugin-messages", compute)


def declared(lock):
    """``{type: MessageSpec}`` the plugins of ``lock`` declare (``Lock.messages``); the bundled
    plugins' without a lock."""
    return bundled_messages() if lock is None else lock.messages()


def find(lock, message_type):
    """``(spec, None)`` for the message ``message_type`` a game with ``lock`` has, else
    ``(None, code)``: ``plugin.disabled`` or ``message.unregistered``."""
    from taflor_server import protocol, registry

    match = TYPE_RE.fullmatch(message_type)
    if match is None:
        return None, "message.unregistered"
    spec = declared(lock).get(message_type)
    if spec is None and registry.messages:
        spec = registry.messages.spec(message_type, lock)
    if spec is not None:
        return spec, None
    if _disabled(lock, match[1]):
        return None, protocol.PLUGIN_DISABLED
    return None, "message.unregistered"


def _disabled(lock, owner):
    """Whether ``owner`` is a plugin or an active extension the instance knows that the game
    with ``lock`` doesn't have. An extension is enabled with the plugin its descriptor names,
    an instance-wide one everywhere (``extensions.enabled_ids``). An installed plugin the game
    has off isn't known here without a query: its messages are unregistered."""
    from taflor_server import extensions

    if owner in (bundled.plugin_ids() if lock is None else lock.ids()):
        return False
    if owner in bundled.plugin_ids():
        return True
    active = extensions.active()
    if any(owner == ext.plugin for ext in active):
        return True
    return any(owner == ext.id for ext in active) and owner not in (
        extensions.enabled_ids(lock)
    )


class Throttle:
    """A socket's sending times per message type (``MessageSpec.rate``)."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.times = {}

    def allows(self, spec):
        """Whether the socket may send one more of ``spec``; counts it if so."""
        count, seconds = spec.rate
        times = self.times.get(spec.type)
        if times is None or times.maxlen != count:
            times = self.times[spec.type] = deque(maxlen=count)
        now = self.clock()
        if len(times) == count and now - times[0] < seconds:
            return False
        times.append(now)
        return True


def handle(socket, content, request=None):
    """Check and deliver the namespaced message ``content`` of ``socket`` (a ``TableConsumer``);
    ``ProtocolError`` refuses it. ``request``: its valid ``request`` tag, which ``message.done``
    echoes."""
    from taflor_server import protocol
    from taflor_server.protocol import ProtocolError

    message_type = content["type"]
    spec, code = find(socket.plugin_lock, message_type)
    if spec is None:
        if code == protocol.PLUGIN_DISABLED:
            raise ProtocolError(
                _("the plugin %(plugin)s is not enabled for this game")
                % {"plugin": message_type.split(".")[1]},
                code=code,
            )
        raise ProtocolError(_("no such message"), code="message.unregistered")
    if spec.mode == "query":
        raise ProtocolError(
            _("query messages come with a later version"), code="message.unregistered"
        )
    if socket.role not in spec.roles:
        if socket.is_viewer:
            raise ProtocolError(
                _("viewers cannot send this"), code=protocol.ROLE_VIEWER
            )
        raise ProtocolError(_("your role may not send this"), code=protocol.ROLE_DENIED)
    unknown = set(content) - CLIENT_KEYS
    if unknown:
        raise ProtocolError(
            _("unknown field %(field)s") % {"field": sorted(unknown)[0]}
        )
    if not socket.message_throttle.allows(spec):
        raise ProtocolError(
            _("Not so fast: wait a moment before you send this again."),
            code=protocol.RATE_LIMITED,
        )
    payload = content.get("payload")
    check_payload(spec, payload)
    if spec.mode == "relay":
        relay(socket.table, spec, payload, socket.user, exclude=socket.channel_name)
        reply = None
    else:
        reply = run_command(socket, spec, payload)
    if request is not None:
        done = {"type": "message.done", "request": request}
        if reply is not None:
            done["reply"] = reply
        socket.send_json(done)


def _size(value):
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def check_payload(spec, payload):
    """Refuse ``payload`` past ``PAYLOAD_MAX_BYTES`` or off ``spec``'s schema."""
    from taflor_server import protocol
    from taflor_server.protocol import ProtocolError

    if _size(payload) > PAYLOAD_MAX_BYTES:
        raise ProtocolError(
            _("the payload is larger than %(size)s KiB")
            % {"size": PAYLOAD_MAX_BYTES // 1024},
            code=protocol.PAYLOAD_TOO_LARGE,
        )
    try:
        error = plugin_kinds.first_error(
            spec.validator, payload, budget=plugin_kinds.CHECK_BUDGET
        )
    except plugin_kinds.OutOfBudget:
        raise ProtocolError(
            _("the payload is too large to check"), code=protocol.PAYLOAD_TOO_LARGE
        ) from None
    if error is not None:
        path = error.json_path
        if len(path) > plugin_kinds.PATH_MAX_CHARS:
            path = path[: plugin_kinds.PATH_MAX_CHARS - 1] + "…"
        raise ProtocolError(
            _("the payload doesn't match %(type)s at %(path)s")
            % {"type": spec.type, "path": path}
        )


def relay(table, spec, payload, user, exclude=None):
    """Send a relay message to its target at ``table``: ``all``, ``gm`` or the ``others`` than
    the socket ``exclude``."""
    from taflor_server.protocol import group_send

    message = {
        "type": spec.type,
        "payload": payload,
        "by": user.pk if getattr(user, "is_authenticated", False) else None,
    }
    others = exclude if spec.to == "others" else None
    group_send(table.gm_group, message, exclude=others)
    if spec.to != "gm":
        group_send(table.players_group, message, exclude=others)


def run_command(socket, spec, payload):
    """Run a command's handler in one transaction and return its reply (JSON, at most
    ``PAYLOAD_MAX_BYTES``), or None."""
    from taflor_server import protocol
    from taflor_server.protocol import ProtocolError

    message = Message(spec.type, payload, socket.table, socket.user, socket.role)
    with transaction.atomic():
        reply = spec.handler(message)
    if reply is None:
        return None
    try:
        size = _size(reply)
    except (TypeError, ValueError):
        logger.error("The command %s replied with no JSON: %r", spec.type, reply)
        raise ProtocolError(_("invalid reply"), code=protocol.INTERNAL_ERROR) from None
    if size > PAYLOAD_MAX_BYTES:
        logger.error("The command %s replied with %s bytes", spec.type, size)
        raise ProtocolError(_("invalid reply"), code=protocol.INTERNAL_ERROR)
    return reply
