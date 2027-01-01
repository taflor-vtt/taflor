"""Validation of table object changes and the broadcasts that follow them.

The websocket consumer and the upload view share this module, so both send
exactly the same messages and filter hidden objects the same way. "Hidden"
for players means hidden by the GM or in unexplored fog of war
(``TableObject.hidden_from_players``).
"""

import functools
import json
import math
import re
import time
import uuid
from types import SimpleNamespace
from urllib.parse import parse_qs

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.core.cache import cache
from django.utils import timezone
from django.utils.translation import gettext as _

from taflor_server import data_policies as policy_registry
from taflor_server import hooks, path_styles, shaping
from taflor_server.host import (
    ROLE_GM,
    ROLE_PLAYER,
    DataKeyPolicy,
    SourceRef,
    get_host,
    policies_for,
)
from taflor_server.models import PLUGIN_ID_RE, TableObject

# What this consumer and the table's JavaScript speak (``protocolVersion.js``
# holds the same number; a test keeps them equal). Raise both in every change
# after which old table JavaScript and the new consumer, or the reverse, no
# longer work together: a client with another version is not served, it
# reloads the page and so gets the matching JavaScript (see the README,
# "Protocol version"). Version 2: the object shape of SPEC §6.5 (``source``,
# ``owner``, ``meta`` instead of PhaseSix's ids). Version 3: every plugin's
# kinds and catalogue ids are ``<plugin>:<name>``, the base plugins' too; bare
# names are the core's (N1).
PROTOCOL_VERSION = 3
# Close code for a client that speaks another version; it reloads instead of
# reconnecting.
CLOSE_PROTOCOL = 4426

TRANSFORM_FIELDS = ("x", "y", "width", "height", "rotation")
UPDATE_FIELDS = (*TRANSFORM_FIELDS, "z", "name", "data")
GM_ONLY_FIELDS = ("hidden", "locked", "layer", "controlled_by")
GM_FIELDS = (*UPDATE_FIELDS, *GM_ONLY_FIELDS)
PLAYER_FIELDS = TRANSFORM_FIELDS
# A new token's source: ``{provider, kind, id}`` of one of the host's token
# source providers (SPEC §5.4); the provider's record fills the token.
SOURCE_FIELD = "source"
CREATE_FIELDS = (*GM_FIELDS, SOURCE_FIELD)
CREATE_KINDS = (
    TableObject.KIND_NOTE,
    TableObject.KIND_TOKEN,
    TableObject.KIND_MAP,
    TableObject.KIND_MEASURE,
    TableObject.KIND_PROP,
    TableObject.KIND_PATH,
    TableObject.KIND_MARKER,
    TableObject.KIND_GMINFO,
    TableObject.KIND_DIE,
)
# Players create measures, notes, paths and dice as the table's ``permissions``
# allow, and may change the content of those they control; hidden, locked,
# layer and controllers stay with the GM.
PLAYER_CREATE_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
PLAYER_MEASURE_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
MEASURE_SHAPES = ("line", "circle", "cone", "rect")
MEASURE_DEFAULTS = {"shape": "line", "color": "#e8b04a"}
MEASURE_CONE_ANGLE = 60
# Players may reshape and restyle the paths they control, and change the notes
# they control, as far as the table's ``permissions`` allow.
PLAYER_PATH_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
PLAYER_NOTE_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
PLAYER_MARKER_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
# Players may change the dice they control as far as the table's
# ``permissions`` allow; setting and rolling are messages of their own.
PLAYER_DIE_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
# While the GM lets players edit everything (``permissions.edits_all``) they
# change and create any object like the GM, but for the GM's fields and the
# source a new token links (which would reveal hidden NPCs and foes).
PLAYER_EDIT_FIELDS = UPDATE_FIELDS


# -- error codes (SPEC §6.3, protocol/v3/error.json) --------------------------
#: An invalid message or value: the default of ``ProtocolError``.
PAYLOAD_INVALID = "payload.invalid"
#: A value over a limit (list length, text, data size).
PAYLOAD_TOO_LARGE = "payload.too_large"
#: A change to an object whose kind is not available (§5.2).
KIND_UNAVAILABLE = "kind.unavailable"
#: Not JSON (a JSON value that is no object is ``payload.invalid``).
JSON_INVALID = "json.invalid"
#: A message type the server doesn't know.
TYPE_UNKNOWN = "type.unknown"
#: A viewer sent a message only members may send.
ROLE_VIEWER = "role.viewer"
#: The sender's role or rights don't allow it.
ROLE_DENIED = "role.denied"
#: An HTTP write without a valid CSRF token: reload the page for a new one (§6.9;
#: ``csrf.csrf_failure``, the standalone host's).
CSRF_FAILED = "csrf.failed"
#: No such object, or one hidden from the sender: a player can't tell them apart.
OBJECT_UNKNOWN = "object.unknown"
#: The object is locked.
OBJECT_LOCKED = "object.locked"
#: Too many die changes in a short time.
DIE_THROTTLED = "die.throttled"
#: Too many tosses in a short time.
FLING_THROTTLED = "fling.throttled"
#: The roll is up to the player: roll by hand and enter the result.
COMBAT_MANUAL = "combat.manual"
#: The game rolls with real dice (``manual_rolls`` "all", SPEC §8.5): the
#: server rolls nothing for ``roll``.
ROLL_MANUAL = "roll.manual"
#: No combat is running, or it has not started yet.
COMBAT_INACTIVE = "combat.inactive"
#: The table lacks the capability (``capabilities.MISSING``).
CAPABILITY_MISSING = "capability.missing"
#: Too many messages of a kind in a short time.
RATE_LIMITED = "rate.limited"
#: The plugin or extension is not enabled for the game.
PLUGIN_DISABLED = "plugin.disabled"
#: The server failed: a bug, never a refusal by rule.
INTERNAL_ERROR = "internal.error"
#: A library keeps the object already (``operations.AlreadyKept``, §6.9): HTTP 409,
#: with what it kept.
KEEP_ALREADY = "keep.already"
#: Every core code; the list of ``protocol/v3/error.json`` (codes nothing
#: sends yet included: documents and namespaced messages).
ERROR_CODES = frozenset(
    {
        PAYLOAD_INVALID,
        PAYLOAD_TOO_LARGE,
        KIND_UNAVAILABLE,
        JSON_INVALID,
        TYPE_UNKNOWN,
        ROLE_VIEWER,
        ROLE_DENIED,
        CSRF_FAILED,
        OBJECT_UNKNOWN,
        OBJECT_LOCKED,
        DIE_THROTTLED,
        FLING_THROTTLED,
        COMBAT_MANUAL,
        ROLL_MANUAL,
        COMBAT_INACTIVE,
        CAPABILITY_MISSING,
        RATE_LIMITED,
        PLUGIN_DISABLED,
        INTERNAL_ERROR,
        KEEP_ALREADY,
        "doc.invalid",
        "doc.conflict",
        "doc.forbidden",
        "message.unregistered",
    }
)
PLUGIN_ID = re.compile(PLUGIN_ID_RE.removeprefix("^").removesuffix("$"))


def kind_available(kind):
    """Whether objects of ``kind`` may be created and changed: the core's
    kinds, the bundled base plugins', the server extensions' enabled for the
    current game (``registry.object_kinds``) and the plugin kinds of the
    current game's lock (``locks.kinds``, §7.7). Objects of other kinds (a
    plugin or extension that is gone or off) are kept and sent unchanged
    (§5.2)."""
    return (
        kind in TableObject.CORE_KINDS
        or kind in TableObject.BUNDLED_KINDS
        or kind_spec(kind) is not None
    )


def kind_creatable(kind):
    """Whether ``object.create`` makes objects of ``kind``: the core kinds
    but images and maps (uploaded), the server extensions' and the plugin
    kinds of the current game's lock."""
    return kind in CREATE_KINDS or (
        isinstance(kind, str) and kind_spec(kind) is not None
    )


def kind_spec(kind):
    """The ``plugin_kinds.KindSpec`` of ``kind`` for the current game: a
    server extension's (``registry.object_kinds``, enabled for the game),
    else the plugin kind in the game's lock, else None (a core or base kind,
    or one the game doesn't have)."""
    if (
        not isinstance(kind, str)
        or kind in TableObject.CORE_KINDS
        or kind in TableObject.BUNDLED_KINDS
    ):
        return None
    from taflor_server import locks, registry

    lock = locks.current()
    return registry.object_kinds.spec(kind, lock) or locks.kinds().get(kind)


def kind_specs():
    """``{kind: KindSpec}`` of every kind ``kind_spec`` knows for the current
    game: the plugin kinds of its lock, and the server extensions' over them."""
    from taflor_server import extensions, locks, registry

    found = dict(locks.kinds())
    lock = locks.current()
    found.update(registry.object_kinds.entries(extensions.enabled_ids(lock)))
    return found


def check_kind_available(kind):
    """Refuse a change to an object of ``kind`` unless it is available."""
    if not kind_available(kind):
        raise ProtocolError(
            _("objects of this kind can't be changed here"), code=KIND_UNAVAILABLE
        )


def data_policies(table, kind, source):
    """``{key: DataKeyPolicy}`` of the policies that cover an object of
    ``kind`` with ``source`` at ``table`` (SPEC §5.3): the host's providers',
    the server extensions' and the core's, in that order. The keys a token's
    source mirrors (``SourceRecord.mirrored_keys``) are its provider's: a
    patch to them goes to ``apply_token_patch`` (``controller``) unless the
    provider declared them otherwise."""
    shaper = shaping.Shaper(table)
    found = policies_for(shaper.write_policies(), kind, source)
    record = shaper.record(source) if source else None
    for key in record.mirrored_keys if record is not None else ():
        found.setdefault(key, DataKeyPolicy(kind, key))
    return found


def clean_ext(value):
    """``data.ext``: ``{plugin id: its part}``. What a part is, ``check_ext_parts`` says."""
    if not isinstance(value, dict) or not all(
        isinstance(key, str) and PLUGIN_ID.fullmatch(key) for key in value
    ):
        raise ProtocolError(
            _("ext maps plugin ids to their data"), code=PAYLOAD_INVALID
        )
    return value


def check_ext_parts(ext, stored=None):
    """Refuse a part of ``ext`` that is neither an object nor None (SPEC §5.3). Until 1.12.0
    the server took any JSON value, so the one ``stored`` may be sent back."""
    for plugin_id, part in ext.items():
        if isinstance(part, dict | None):
            continue
        if stored is None or plugin_id not in stored or stored[plugin_id] != part:
            raise ProtocolError(
                _("ext.%(plugin)s must be an object or null") % {"plugin": plugin_id},
                code=PAYLOAD_INVALID,
            )


def write_ext(table, kind, source, stored, ext, is_gm, *, as_server=False):
    """The ``ext`` of a ``data`` patch as it goes over the ``stored`` data, checked and
    merged by the plugins' ``dataPolicies`` (``data_policies.written_ext``), or None when it
    changes nothing. A server write (``as_server``) is only checked."""
    ext = clean_ext(ext)
    stored = stored.get(policy_registry.EXT) if isinstance(stored, dict) else None
    stored = stored if isinstance(stored, dict) else {}
    if as_server:
        check_ext_parts(ext, stored)
        return ext
    rules = shaping.Shaper(table).ext_rules()
    seen = stored
    if not is_gm:
        seen = policy_registry.visible_ext(kind, source, stored, rules)
    check_ext_parts(ext, seen)

    @functools.cache
    def permissions_now():
        from taflor_server import permissions

        return permissions.current_permissions(table)

    def allowed(switch):
        return permissions_now().get(switch) is True

    written = policy_registry.written_ext(
        kind, source, stored, ext, rules, is_gm=is_gm, allowed=allowed
    )
    # As JSON: in Python True is 1.
    unchanged = json.dumps(written, sort_keys=True) == json.dumps(
        stored, sort_keys=True
    )
    return None if unchanged else written


def unknown_data_keys(patch, known):
    """The keys of a ``data`` patch its kind doesn't know, sorted. ``ext`` is every
    kind's (§5.3): ``clean_ext`` checks it and ``set_fields`` merges it."""
    return sorted(set(patch) - set(known) - {policy_registry.EXT})


def with_ext(data, patch):
    """A kind's checked ``data`` with the ``ext`` of ``patch``, if it has one."""
    if policy_registry.EXT in patch:
        data[policy_registry.EXT] = patch[policy_registry.EXT]
    return data


def apply_data_policies(
    table, kind, source, patch, is_gm, *, as_server=False, stored=None
):
    """Check ``patch["data"]`` against the data-key policies, in place.
    ``stored``: the object's data, None for a new one.

    A key without a policy is refused, except ``ext`` (the plugins'
    namespaces, whose own policies ``write_ext`` applies). Keys a policy reserves for the server
    (``writable_by="server"``, kept in step with the source) are never
    written by a client: the stored value stays (``apply_patch`` merges).
    ``as_server`` is the host's own write through ``api``, which may write
    them; never set it for a patch that came from a client.
    Keys for the GM (``writable_by="gm"``) are dropped from a player's
    patch, even while they edit everything. A key that switches other keys
    off for players (``hidden_by``) must be a boolean. ``controller`` and
    ``player-permission`` keys are left to the caller's checks (whether the
    user may change the object at all; ``permissions.check_update``).
    A plugin kind's keys without a policy belong to its ``dataSchema``, and
    its ``playerFields`` say which ones a player may change (§7.7): they
    pass here like ``controller`` keys.
    """
    data = patch.get("data")
    if not isinstance(data, dict) or not data:
        return patch
    policies = data_policies(table, kind, source)
    switches = {policy.hidden_by for policy in policies.values() if policy.hidden_by}
    kept = {}
    plugin_kind = None
    for key, value in data.items():
        policy = policies.get(key)
        if policy is None:
            if key == policy_registry.EXT:
                value = write_ext(
                    table, kind, source, stored, value, is_gm, as_server=as_server
                )
                if value is None:
                    continue
            else:
                if plugin_kind is None:
                    plugin_kind = kind_spec(kind) is not None
                if not plugin_kind:
                    raise ProtocolError(
                        _("no data key %(key)s on this kind of object") % {"key": key},
                        code=PAYLOAD_INVALID,
                    )
        elif policy.writable_by == "server" and not as_server:
            continue
        elif policy.writable_by == "gm" and not is_gm:
            continue
        if key in switches and not isinstance(value, bool):
            raise ProtocolError(_("%(field)s must be true or false") % {"field": key})
        kept[key] = value
    patch["data"] = kept
    return patch


PATH_DATA_KEYS = (
    "nodes",
    "closed",
    "style",
    "color",
    "width",
    "spacing",
    "opacity",
    "start",
    "end",
    "label",
    "label_side",
    "motion",
    "motion_speed",
)
PATH_NODE_KEYS = ("x", "y", "in", "out", "type")
PATH_NODE_TYPES = ("smooth", "corner")
PATH_LABEL_SIDES = ("above", "below")
# color, width and spacing default to the style's own values on the client.
PATH_DEFAULTS = {
    "closed": False,
    "style": "paths:solid",
    "opacity": 1.0,
    "start": "none",
    "end": "none",
    "label": "",
    "label_side": "above",
    "motion": "none",
    "motion_speed": 1.0,
}
PATH_MIN_NODES = 2
PATH_MAX_NODES = 200
PATH_RANGES = {
    "width": (1, 80),
    "spacing": (0.25, 4),
    "opacity": (0.1, 1),
    "motion_speed": (0.25, 4),
}
PATH_MAX_LABEL = 120
# A note's paper, font, text size, alignment and a text label's ink; see
# static/table/js/objects/noteStyles.js. The papers, fonts and inks are those of the bundled
# ``papers`` plugin (``note_styles()``, ``note_fonts()``, ``note_inks()``; ``NOTE_STYLES``,
# ``NOTE_FONTS`` and ``NOTE_INKS`` read the same), then the core's. "label" is no paper but
# the core note kind's: the text alone, outlined, to name what lies on a map; its colour is
# the ink.
NOTE_LABEL = "label"
# Text sizes in world px (s to xl for papers, 2xl to 4xl headings to name a room or a
# region on a map); the client's NOTE_SIZES, and "m" for a note without one.
NOTE_SIZE_PX = {
    "s": 14,
    "m": 18,
    "l": 24,
    "xl": 32,
    "2xl": 48,
    "3xl": 72,
    "4xl": 112,
}
NOTE_SIZES = tuple(NOTE_SIZE_PX)
NOTE_ALIGNS = ("left", "center", "right", "justify")
# What a text label without its own font, size or alignment shows (noteStyles.js): a player
# who may set only a note's style still makes a label that looks like one.
LABEL_DEFAULTS = {"font": "papers:oldprint", "size": "xl", "align": "center"}
# The letters a line of a text label's box holds at least and at most (``label_size``).
LABEL_MIN_LETTERS = 4
LABEL_MAX_LETTERS = 40
# A marker's group (``data.group``) and the group of the ``markerStyles``
# registry its styles name (``marker-<group>``, the client's ``groups``).
MARKER_GROUPS = {"position": "marker-position", "effect": "marker-effect"}
# The seafaring marker styles by group: the bundled sea-pack plugin's code
# registers them, so their groups are named here (the ``markers`` plugin's come
# with its data, ``styles.json``).
SEA_MARKER_STYLES = {
    "position": ("sea-pack:anchor", "sea-pack:jollyroger"),
    "effect": ("sea-pack:whirlpool", "sea-pack:seaspray"),
}


# The style a new marker of a group gets when its creator names none.
DEFAULT_MARKER_STYLES = {"position": "markers:pin", "effect": "markers:fire"}


def marker_style_group(name, definition):
    """The marker group (``MARKER_GROUPS``) of the style ``name``: the one its
    ``definition`` in a data file names, sea-pack's by ``SEA_MARKER_STYLES``.
    None when neither says so, e.g. for a style only a plugin's code registers."""
    for group, names in SEA_MARKER_STYLES.items():
        if name in names:
            return group
    named = definition.get("group") if isinstance(definition, dict) else None
    for group, registry in MARKER_GROUPS.items():
        if named == registry:
            return group
    return None


def marker_styles():
    """``{group: (style, ...)}``: the game's marker styles (``locks.ids``,
    ``locks.data``) by their group (``marker_style_group``). The first of a
    group is its default: ``DEFAULT_MARKER_STYLES``, whichever plugin loads
    first, else the first in load order.

    A style without a known group is left out, so no marker can take it and
    the others work on. The system check ``taflor_server.W002`` names those of
    the bundled and the host's plugins (``bundled.check_marker_styles``)."""
    from taflor_server import locks

    styles = {group: [] for group in MARKER_GROUPS}
    data = locks.data("markerStyles")
    for name in locks.ids("markerStyles"):
        group = marker_style_group(name, data.get(name, (None, None))[1])
        if group is not None:
            styles[group].append(name)
    return {
        # The sort is stable: the default first, the rest as they load.
        group: tuple(sorted(names, key=lambda n: n != DEFAULT_MARKER_STYLES[group]))
        for group, names in styles.items()
    }


CREATE_DEFAULTS = {
    TableObject.KIND_NOTE: {
        "width": 240,
        "height": 180,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_TOKEN: {
        "width": 100,
        "height": 100,
        "layer": TableObject.LAYER_TOKENS,
    },
    TableObject.KIND_MAP: {
        "width": 1024,
        "height": 1024,
        "layer": TableObject.LAYER_MAP,
    },
    TableObject.KIND_MEASURE: {
        "width": 320,
        "height": 8,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_PROP: {
        "width": 64,
        "height": 64,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_PATH: {
        "width": 200,
        "height": 100,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_MARKER: {
        "width": 64,
        "height": 64,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_GMINFO: {
        "width": 32,
        "height": 32,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_DIE: {
        "width": 64,
        "height": 64,
        "layer": TableObject.LAYER_OBJECTS,
    },
}
# A position marker has this fixed size; an effect marker covers an area its
# creator or the GM resizes within these bounds (``marker_box``).
MARKER_SIZE = 64
MARKER_EFFECT_MIN = 32
MARKER_EFFECT_MAX = 4000
# Carried like measures: they keep their size in metres, never cells.
# Paths too, but a map carries a path only when it lies completely on the map
# (``battlemap_under_box``).
METRIC_KINDS = (TableObject.KIND_MEASURE, TableObject.KIND_PROP, TableObject.KIND_PATH)

MAX_COORDINATE = 1_000_000
MIN_GRID_CELL = 8.0
# The units of a grid cell's distance, and how many metres one is
# (``UNIT_METRES`` of ``objects/grid.js``).
GRID_UNITS = {"m": 1.0, "km": 1000.0, "ft": 0.3048, "mi": 1609.344}
MAX_GRID_AMOUNT = 1000
MAX_Z = 1_000_000_000
MAX_DATA_BYTES = 64 * 1024
MAX_DATA_DEPTH = 16
# GM info (``gminfo_data``, ``gminfo_patch``): a fixed box around its anchor
# (the box's centre), always hidden, on the objects layer, without
# controllers. ``icon`` picks its sigil, ``section`` makes it a heading for a
# part of the table that stays readable zoomed out.
GMINFO_SIZE = 32
GMINFO_ICONS = ("info", "clue", "person", "secret", "creature", "danger")
GMINFO_DEFAULTS = {"text": "", "icon": "info", "section": False}
# Four bytes per character at most, like a note from the adventure picker.
GMINFO_MAX_TEXT = MAX_DATA_BYTES // 4 - 256
# A placed die (``die_data``): its number of sides, the value it shows (1 to
# sides) and its skin (``dice.SKINS``). A new die shows its highest value in
# its creator's skin; ``DIE_SIZE`` is its box's side unless the message names
# a size. ``die.set`` and ``die.roll`` change the value (``DIE_ACTIONS``).
DIE_SIDES = (4, 6, 8, 10, 12, 20)
DIE_DEFAULT_SIDES = 6
DIE_KEYS = ("sides", "value", "skin")
DIE_SIZE = 64
DIE_SET = "set"
DIE_ROLL = "roll"
# A toss (``object.update`` with ``fling: {ms, roll?}``, see ``clean_fling``):
# a die or 3D object flung over the table. The patch moves and turns it only;
# ``ms`` is how long the clients let it fly (0 to ``FLING_MAX_MS``) and
# ``roll`` rolls a die on the way, as ``die.roll`` does.
FLING_KINDS = (TableObject.KIND_DIE, TableObject.KIND_PROP)
FLING_FIELDS = ("x", "y", "rotation")
FLING_KEYS = ("ms", "roll")
FLING_MAX_MS = 1500

MAX_MEDIA_SECONDS = 1_000_000
PLAYBACK_FLAGS = ("playing", "loop")
LAYERS = {layer for layer, _label in TableObject.LAYER_CHOICES}
# At most this many objects are copied by one ``object.duplicate``.
MAX_DUPLICATE = 50
MAX_REQUEST_ID = 64


def client_protocol_version(query_string):
    """The version a connecting client names in its socket URL (``?v=1``).

    None when it names none: a page loaded before versions existed. A value
    that is no small number reads as 0, which is never a version.
    """
    values = parse_qs(
        (query_string or b"").decode("latin-1"), keep_blank_values=True
    ).get("v")
    if not values:
        return None
    value = values[-1]
    if value.isascii() and value.isdigit() and len(value) <= 6:
        return int(value)
    return 0


class ProtocolError(Exception):
    """A refused message: the text for people and its error code (§6.3),
    ``payload.invalid`` unless the caller names another."""

    def __init__(self, message="", code=PAYLOAD_INVALID):
        super().__init__(message)
        self.code = code or PAYLOAD_INVALID


def unknown_object():
    """The refusal of an id that names no object, or one hidden from the
    sender: the same text and code, so a player can't tell them apart."""
    return ProtocolError(_("unknown object"), code=OBJECT_UNKNOWN)


def clean_object_ids(value, limit):
    """A list of 1..``limit`` distinct object ids (UUIDs), in the given order."""
    if not isinstance(value, list) or not value:
        raise ProtocolError(_("ids must be a list of object ids"))
    if len(value) > limit:
        raise ProtocolError(
            _("at most %(limit)s objects at once") % {"limit": limit},
            code=PAYLOAD_TOO_LARGE,
        )
    try:
        ids = [uuid.UUID(item) for item in value if isinstance(item, str)]
    except ValueError:
        raise unknown_object() from None
    if len(ids) != len(value):
        raise unknown_object()
    if len(set(ids)) != len(ids):
        raise ProtocolError(_("ids must not repeat"))
    return ids


def clean_request_id(value):
    """The client's opaque request tag, echoed in the reply."""
    if not isinstance(value, str) or len(value) > MAX_REQUEST_ID:
        raise ProtocolError(_("request must be a short text"))
    return value


def _number(field, value):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProtocolError(_("%(field)s must be a number") % {"field": field})
    try:
        value = float(value)
    except OverflowError:
        raise ProtocolError(_("%(field)s is out of range") % {"field": field}) from None
    if not math.isfinite(value) or abs(value) > MAX_COORDINATE:
        raise ProtocolError(_("%(field)s is out of range") % {"field": field})
    if field in ("width", "height") and value <= 0:
        raise ProtocolError(_("%(field)s must be positive") % {"field": field})
    return value


def clean_unit(value):
    if not isinstance(value, str) or value not in GRID_UNITS:
        raise ProtocolError(_("unit must be m, km, ft or mi"))
    return value


def clean_amount(value):
    """A grid cell's distance: a number above 0 and up to 1000, 2 decimals."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProtocolError(_("%(field)s must be a number") % {"field": "amount"})
    if not math.isfinite(value) or not 0 < round(value, 2) <= MAX_GRID_AMOUNT:
        raise ProtocolError(_("%(field)s is out of range") % {"field": "amount"})
    return round(value, 2)


def clean_grid_measure(grid):
    """Check a grid's ``unit``, ``amount`` and ``snap`` if given.

    ``unit`` and ``amount`` are the distance of one cell, ``snap`` whether
    objects moved onto the map snap to its cells. The other grid keys are the
    client's business. Missing ones read as ``1 m`` and snapping on.
    """
    grid = dict(grid)
    if "unit" in grid:
        grid["unit"] = clean_unit(grid["unit"])
    if "amount" in grid:
        grid["amount"] = clean_amount(grid["amount"])
    if "snap" in grid and not isinstance(grid["snap"], bool):
        raise ProtocolError(_("%(field)s must be a boolean") % {"field": "snap"})
    return grid


def clean_object_effect(value):
    """Validate an image's ``data.effect`` ``{kind, intensity}``; None removes it.

    The kinds are the table effects' (``table_settings.effect_kinds``); missing
    keys read as no effect at 0.6.
    """
    # table_settings imports this module.
    from taflor_server.table_settings import (
        EFFECT_DEFAULTS,
        MIN_EFFECT_INTENSITY,
        clean_effect_kind,
    )

    if value is None:
        return None
    if not isinstance(value, dict):
        raise ProtocolError(_("effect must be an object"))
    unknown = set(value) - {"kind", "intensity"}
    if unknown:
        raise ProtocolError(
            _("unknown field %(field)s") % {"field": sorted(unknown)[0]}
        )
    kind = clean_effect_kind(value.get("kind", EFFECT_DEFAULTS["kind"]))
    intensity = value.get("intensity", EFFECT_DEFAULTS["intensity"])
    intensity = _in_range("intensity", intensity, MIN_EFFECT_INTENSITY, 1)
    return {"kind": kind, "intensity": round(intensity, 2)}


def image_frames():
    """The frames the GM may put around an image or battlemap (``data.imageFrame``):
    the bundled plugins' (their manifests' ``imageFrames``: image-frames, then
    sea-pack). The client draws them (``objects/imageFrames.js``)."""
    # bundled imports this module, and locks bundled.
    from taflor_server import locks

    return locks.ids("imageFrames")


def clean_image_frame(value):
    """Validate an image's ``data.imageFrame``: a known frame id; None removes it."""
    if value is None:
        return None
    if not isinstance(value, str) or value not in image_frames():
        raise ProtocolError(_("unknown image frame"))
    return value


# The looks of a battlemap's unexplored fog (``data.fog.style``), in picker
# order; the client draws them. Those of the game's plugins (``fog_styles()``,
# ``FOG_STYLES``): fog-styles', then sea-pack's, then the installed ones'. fog-styles' ``plain`` is the
# default.
DEFAULT_FOG_STYLE = "fog-styles:plain"


def _game_ids(registry):
    """The names of the game's plugins (``locks.ids``); ``bundled`` reads the
    manifests with this module's help, so it comes in late."""
    from taflor_server import locks

    return locks.ids(registry)


def fog_styles():
    """The fog styles a map may name."""
    return _game_ids("fogStyles")


def note_styles():
    """The papers a note may name, in the plugins' load order as the client's
    pickers list them, and the text label."""
    return (*_game_ids("notePapers"), NOTE_LABEL)


def note_fonts():
    """The fonts a note may name, in the plugins' load order."""
    return _game_ids("noteFonts")


def note_inks():
    """The inks a text label may name."""
    return _game_ids("noteInks")


_FROM_PLUGINS = {
    "MARKER_STYLES": marker_styles,
    "FOG_STYLES": fog_styles,
    "NOTE_STYLES": note_styles,
    "NOTE_FONTS": note_fonts,
    "NOTE_INKS": note_inks,
    "IMAGE_FRAMES": image_frames,
}


def __getattr__(name):
    # The catalogues the bundled plugins fill, under their old names (hosts and tools read
    # them): read when asked, as the plugins say. The one module ``__getattr__``: a second
    # one would replace this.
    if name in _FROM_PLUGINS:
        return _FROM_PLUGINS[name]()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# The largest reveal range (``data.fog.range``), in the map grid's unit.
MAX_FOG_RANGE = 1000


def clean_fog(value):
    """Validate a battlemap's ``data.fog`` ``{enabled, range, style}``.

    Each key is optional (see ``fog.py`` for what missing ones mean):
    ``enabled`` a bool, ``range`` the reveal range in the grid's unit (above
    0, up to ``MAX_FOG_RANGE``, 2 decimals), ``style`` one of ``FOG_STYLES``.
    """
    if not isinstance(value, dict):
        raise ProtocolError(_("%(field)s must be an object") % {"field": "fog"})
    unknown = set(value) - {"enabled", "range", "style"}
    if unknown:
        raise ProtocolError(
            _("unknown field %(field)s") % {"field": sorted(unknown)[0]}
        )
    fog = {}
    if "enabled" in value:
        if not isinstance(value["enabled"], bool):
            raise ProtocolError(_("%(field)s must be a boolean") % {"field": "enabled"})
        fog["enabled"] = value["enabled"]
    if "range" in value:
        fog["range"] = round(_in_range("range", value["range"], 0, MAX_FOG_RANGE), 2)
        if fog["range"] <= 0:
            raise ProtocolError(_("%(field)s is out of range") % {"field": "range"})
    if "style" in value:
        fog["style"] = _choice("fog style", value["style"], fog_styles())
    return fog


def measure_data(current, patch):
    """A measure's whole ``data`` after ``patch``, checked and completed.

    Only ``shape`` (line, circle, cone, rect), ``color`` (#rrggbb), for cones
    ``angle`` (degrees, 1..180), and the plugins' ``ext`` are allowed. Missing
    ones get the defaults: a yellow line, cones 60 degrees wide.
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = unknown_data_keys(patch, ("shape", "color", "angle"))
    if unknown:
        raise ProtocolError(
            _("unknown measure data %(keys)s") % {"keys": ", ".join(unknown)}
        )
    data = {**MEASURE_DEFAULTS, **(current or {}), **patch}
    if data["shape"] not in MEASURE_SHAPES:
        raise ProtocolError(_("shape must be line, circle, cone or rect"))
    color = data["color"]
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ProtocolError(_("color must be a colour like #1a2b3c"))
    if "angle" in data:
        angle = data["angle"]
        if isinstance(angle, bool) or not isinstance(angle, int | float):
            raise ProtocolError(_("%(field)s must be a number") % {"field": "angle"})
        if not math.isfinite(angle) or not 1 <= angle <= 180:
            raise ProtocolError(_("%(field)s is out of range") % {"field": "angle"})
    elif data["shape"] == "cone":
        data["angle"] = MEASURE_CONE_ANGLE
    return data


def _in_range(field, value, low, high):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProtocolError(_("%(field)s must be a number") % {"field": field})
    if not math.isfinite(value) or not low <= value <= high:
        raise ProtocolError(_("%(field)s is out of range") % {"field": field})
    return float(value)


def _choice(field, value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ProtocolError(_("unknown %(field)s") % {"field": field})
    return value


def path_nodes(nodes):
    """A path's checked nodes: 2..200 points in box-local px with handles.

    Each node is ``{x, y, in, out, type}``; ``in``/``out`` are ``[dx, dy]``
    offsets from the node or null (missing ones read as null), ``type`` is
    smooth or corner (default corner). Numbers are rounded to 2 decimals.
    """
    if not isinstance(nodes, list):
        raise ProtocolError(_("nodes must be a list"))
    if not PATH_MIN_NODES <= len(nodes) <= PATH_MAX_NODES:
        raise ProtocolError(
            _("a path has %(min)s to %(max)s nodes")
            % {"min": PATH_MIN_NODES, "max": PATH_MAX_NODES}
        )
    cleaned = []
    for node in nodes:
        if not isinstance(node, dict) or set(node) - set(PATH_NODE_KEYS):
            raise ProtocolError(_("invalid path node"))
        point = {axis: round(_number(axis, node.get(axis)), 2) for axis in ("x", "y")}
        for side in ("in", "out"):
            handle = node.get(side)
            if handle is not None:
                if not isinstance(handle, list) or len(handle) != 2:
                    raise ProtocolError(_("invalid path node"))
                handle = [round(_number(side, value), 2) for value in handle]
            point[side] = handle
        point["type"] = _choice("type", node.get("type", "corner"), PATH_NODE_TYPES)
        cleaned.append(point)
    return cleaned


def path_data(current, patch):
    """A path's whole ``data`` after ``patch``, checked and completed.

    See the data contract in ``static/table/js/objects/pathData.js``. Unknown
    keys, styles and markers are refused; ``color``, ``width`` and
    ``spacing`` are optional (the client takes the style's defaults).
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = unknown_data_keys(patch, PATH_DATA_KEYS)
    if unknown:
        raise ProtocolError(
            _("unknown path data %(keys)s") % {"keys": ", ".join(unknown)}
        )
    data = {**PATH_DEFAULTS, **(current or {}), **patch}
    if "nodes" not in data:
        raise ProtocolError(_("a path needs nodes"))
    data["nodes"] = path_nodes(data["nodes"])
    if not isinstance(data["closed"], bool):
        raise ProtocolError(_("%(field)s must be true or false") % {"field": "closed"})
    markers = path_styles.path_markers()
    data["motion"] = _choice("motion", data["motion"], path_styles.path_motions())
    data["style"] = _choice("style", data["style"], path_styles.path_styles())
    data["start"] = _choice("start", data["start"], markers)
    data["end"] = _choice("end", data["end"], markers)
    data["label_side"] = _choice("label_side", data["label_side"], PATH_LABEL_SIDES)
    if "color" in data:
        color = data["color"]
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ProtocolError(_("color must be a colour like #1a2b3c"))
    for field, (low, high) in PATH_RANGES.items():
        if field in data:
            data[field] = _in_range(field, data[field], low, high)
    if not isinstance(data["label"], str):
        raise ProtocolError(_("label must be text"))
    data["label"] = data["label"][:PATH_MAX_LABEL]
    return data


def note_data(patch):
    """A note's ``data`` patch with its look checked.

    ``style``, ``font``, ``size``, ``align`` and ``ink`` must be known ids when present; a
    note without them keeps the original sticky look. ``color`` (a paper's colour) is a
    colour like #1a2b3c or null; it is checked on write only, so notes stored before keep
    theirs (the client draws only a valid one). The text stays as it is.
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    for field, choices in (
        ("style", note_styles()),
        ("font", note_fonts()),
        ("size", NOTE_SIZES),
        ("align", NOTE_ALIGNS),
        ("ink", note_inks()),
    ):
        if field in patch:
            _choice(field, patch[field], choices)
    color = patch.get("color")
    if color is not None and not (
        isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color)
    ):
        raise ProtocolError(_("color must be a colour like #1a2b3c"))
    return patch


def label_size(text, size=None):
    """A box ``(width, height)`` around a text label's ``text`` in ``size`` (a checked id;
    without one, the label's default).

    An estimate from the text's length (a letter is about 0.6 em wide, a line 1.25 em
    high, as table.css sets it): the label wraps at most 40 letters a line. The client
    fits the height to the drawn text after each change (``NoteObject.labelFit``).
    """
    px = NOTE_SIZE_PX[size or LABEL_DEFAULTS["size"]]
    lines = text.splitlines() or [""]
    letters = min(LABEL_MAX_LETTERS, max(LABEL_MIN_LETTERS, *map(len, lines)))
    rows = sum(max(1, -(-len(line) // letters)) for line in lines)
    return round(letters * px * 0.6 + px), round(rows * px * 1.25)


def marker_color(user):
    """The colour a new marker of ``user`` keeps: their chosen one (#rrggbb),
    else None, and every client derives their automatic hue from the
    marker's ``created_by_id`` (userColors.js), like the dice tint."""
    from taflor_server.preferences import preferences

    return preferences(user)["color"] or None


def marker_data(current, patch):
    """A marker's group and style, validated, and ``navigation`` if the patch
    sets it: whether the saved views menu lists the marker (a boolean, off
    when missing; the same for everyone). The client never sends its colour
    (``marker_color``)."""
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = unknown_data_keys(patch, ("group", "style", "navigation"))
    if unknown:
        raise ProtocolError(_("unknown marker field %(field)s") % {"field": unknown[0]})
    marker_styles_by_group = marker_styles()
    group = patch.get("group", current.get("group", "position"))
    if not isinstance(group, str) or group not in marker_styles_by_group:
        raise ProtocolError(_("unknown marker group"))
    styles = marker_styles_by_group[group]
    default_style = current.get("style") if group == current.get("group") else None
    style = patch.get("style", default_style or (styles[0] if styles else None))
    if not isinstance(style, str) or style not in styles:
        raise ProtocolError(_("unknown marker style"))
    data = {"group": group, "style": style}
    if "navigation" in patch:
        if not isinstance(patch["navigation"], bool):
            raise ProtocolError(
                _("%(field)s must be a boolean") % {"field": "navigation"}
            )
        data["navigation"] = patch["navigation"]
    return with_ext(data, patch)


def marker_group(current, patch):
    """The group a marker has after ``patch`` (its data already checked)."""
    data = patch.get("data") if isinstance(patch.get("data"), dict) else {}
    return data.get("group") or current.get("group") or "position"


def marker_box(box, patch, group):
    """``patch`` with a marker's box fields made valid for its ``group``.

    ``box`` holds the marker's x, y, width, height and rotation before the
    patch. A position marker keeps ``MARKER_SIZE`` and no rotation: a patch
    that would change that is put back to it, centred where the marker would
    have been. An effect's width and height are clamped to
    ``MARKER_EFFECT_MIN``..``MARKER_EFFECT_MAX``.
    """
    if group == "position":
        return fixed_box(box, patch, MARKER_SIZE)
    for key in ("width", "height"):
        if key in patch:
            patch[key] = effect_extent(patch[key])
    return patch


def fixed_box(box, patch, size):
    """``patch`` with the box kept ``size`` square and unrotated.

    ``box`` holds the object's x, y, width, height and rotation before the
    patch. A patch that would change the size or rotation is put back to
    them, centred where the object would have been.
    """
    after = {key: patch.get(key, box[key]) for key in TRANSFORM_FIELDS}
    if (after["width"], after["height"], after["rotation"]) != (size, size, 0):
        cx = after["x"] + after["width"] / 2
        cy = after["y"] + after["height"] / 2
        patch.update(
            x=clamp(round(cx - size / 2, 2)),
            y=clamp(round(cy - size / 2, 2)),
            width=size,
            height=size,
            rotation=0,
        )
    return patch


def gminfo_data(current, patch):
    """GM info's ``data`` patch, checked: ``text`` (Markdown, at most
    ``GMINFO_MAX_TEXT`` characters), ``icon`` (one of ``GMINFO_ICONS``) and
    ``section`` (a boolean). Unknown keys are refused. With ``current`` None
    (a new one) the missing keys get ``GMINFO_DEFAULTS``.
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = unknown_data_keys(patch, GMINFO_DEFAULTS)
    if unknown:
        raise ProtocolError(
            _("unknown GM info field %(field)s") % {"field": unknown[0]}
        )
    if "text" in patch:
        if not isinstance(patch["text"], str):
            raise ProtocolError(_("%(field)s must be a string") % {"field": "text"})
        if len(patch["text"]) > GMINFO_MAX_TEXT:
            raise ProtocolError(
                _("the text may have at most %(count)s characters")
                % {"count": GMINFO_MAX_TEXT},
                code=PAYLOAD_TOO_LARGE,
            )
    if "icon" in patch:
        _choice("icon", patch["icon"], GMINFO_ICONS)
    if "section" in patch and not isinstance(patch["section"], bool):
        raise ProtocolError(_("%(field)s must be a boolean") % {"field": "section"})
    if current is None:
        return {**GMINFO_DEFAULTS, **patch}
    return dict(patch)


def die_value(value, sides):
    """``value`` if it is a whole number a die of ``sides`` can show."""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= sides:
        raise ProtocolError(
            _("a d%(sides)s shows a whole number from 1 to %(sides)s")
            % {"sides": sides}
        )
    return value


def die_data(current, patch, default_skin=None):
    """A die's complete ``data`` after ``patch``: ``sides`` (one of
    ``DIE_SIDES``), ``value`` (1 to sides) and ``skin`` (one of
    ``dice.SKINS``). Unknown keys are refused.

    With ``current`` None (a new die) a missing ``sides`` is
    ``DIE_DEFAULT_SIDES``, a missing ``value`` the highest the die shows and a
    missing ``skin`` ``default_skin`` (the creator's) or the default one.
    A die that gets fewer sides keeps its value when it can still show it,
    else it shows its new highest.
    """
    from taflor_server import locks
    from taflor_server.dice import DEFAULT_SKIN

    # The game's skins (``locks.ids``): the bundled ``dice.SKINS`` and its
    # installed plugins'.
    skins = locks.ids("diceSkins")
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = unknown_data_keys(patch, DIE_KEYS)
    if unknown:
        raise ProtocolError(_("unknown die field %(field)s") % {"field": unknown[0]})
    current = current if isinstance(current, dict) else {}
    if "sides" in patch:
        sides = patch["sides"]
        if (
            isinstance(sides, bool)
            or not isinstance(sides, int)
            or sides not in DIE_SIDES
        ):
            raise ProtocolError(_("a die has 4, 6, 8, 10, 12 or 20 sides"))
    else:
        sides = die_sides(current)
    if "value" in patch:
        value = die_value(patch["value"], sides)
    else:
        value = current.get("value")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            value = sides
        value = min(value, sides)
    if "skin" in patch:
        skin = patch["skin"]
        if not isinstance(skin, str) or skin not in skins:
            raise ProtocolError(_("unknown dice skin"))
    else:
        # A stored skin the server no longer knows falls back like a missing one.
        skin = current.get("skin")
        if skin not in skins:
            skin = default_skin if default_skin in skins else DEFAULT_SKIN
    return with_ext({"sides": sides, "value": value, "skin": skin}, patch)


def clean_fling(fling):
    """The ``fling`` hint of an ``object.update``: ``{ms, roll}`` with ``ms`` a
    whole number from 0 to ``FLING_MAX_MS`` and ``roll`` true or left out
    (read as False). Anything else is refused."""
    if not isinstance(fling, dict) or not fling or set(fling) - set(FLING_KEYS):
        raise ProtocolError(_("fling must be an object with ms and optionally roll"))
    ms = fling.get("ms")
    if isinstance(ms, bool) or not isinstance(ms, int) or not 0 <= ms <= FLING_MAX_MS:
        raise ProtocolError(
            _("fling ms must be a whole number from 0 to %(max)s")
            % {"max": FLING_MAX_MS}
        )
    if "roll" in fling and fling["roll"] is not True:
        raise ProtocolError(_("fling roll may only be true"))
    return {"ms": ms, "roll": "roll" in fling}


def check_fling(obj, patch, fling):
    """Refuse a toss of ``obj`` that is no plain flight: only dice and 3D
    objects fly, the patch (not cleaned yet) moves and turns them only, and
    only a die rolls on the way."""
    if obj.kind not in FLING_KINDS:
        raise ProtocolError(_("only dice and 3D objects can be tossed"))
    if not isinstance(patch, dict) or not patch or set(patch) - set(FLING_FIELDS):
        raise ProtocolError(_("a toss changes only x, y and rotation"))
    if fling["roll"] and obj.kind != TableObject.KIND_DIE:
        raise ProtocolError(_("only dice can be set or rolled"))


def die_sides(data):
    """The sides of a stored die, ``DIE_DEFAULT_SIDES`` if its data is broken."""
    sides = data.get("sides") if isinstance(data, dict) else None
    if isinstance(sides, bool) or not isinstance(sides, int) or sides not in DIE_SIDES:
        return DIE_DEFAULT_SIDES
    return sides


def effect_extent(value):
    """An effect's width or height within ``MARKER_EFFECT_MIN``..``MARKER_EFFECT_MAX``."""
    return min(MARKER_EFFECT_MAX, max(MARKER_EFFECT_MIN, value))


def _too_deep(value, depth=0):
    if depth > MAX_DATA_DEPTH:
        return True
    if isinstance(value, dict):
        return any(_too_deep(item, depth + 1) for item in value.values())
    if isinstance(value, list):
        return any(_too_deep(item, depth + 1) for item in value)
    return False


#: What PostgreSQL stores neither in a text column nor in a JSON string: a NUL
#: character and half a surrogate pair (which JSON can escape).
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def check_storable(value):
    """Refuse a JSON value with a text, or a key, the database can't store."""
    waiting = [value]
    while waiting:
        item = waiting.pop()
        if isinstance(item, str):
            if _UNSTORABLE.search(item):
                raise ProtocolError(
                    _("texts can't contain NUL characters or broken Unicode"),
                    code=PAYLOAD_INVALID,
                )
        elif isinstance(item, dict):
            waiting.extend(item)
            waiting.extend(item.values())
        elif isinstance(item, list):
            waiting.extend(item)


def server_time():
    """Server clock in ms since the epoch, the time base of playback."""
    return int(time.time() * 1000)


def default_playback():
    return {
        "playing": False,
        "loop": False,
        "volume": 0.8,
        "position": 0,
        "updated_at": server_time(),
    }


def clean_playback(value):
    """Validate ``data.playback`` and stamp it with the server time.

    Clients compute the current position from ``position`` and the time
    passed since ``updated_at``, so the stamp must come from one clock.
    """
    if not isinstance(value, dict):
        raise ProtocolError(_("playback must be an object"))
    unknown = set(value) - {*PLAYBACK_FLAGS, "volume", "position", "updated_at"}
    if unknown:
        raise ProtocolError(
            _("unknown playback field %(field)s") % {"field": sorted(unknown)[0]}
        )
    for flag in PLAYBACK_FLAGS:
        if flag in value and not isinstance(value[flag], bool):
            raise ProtocolError(
                _("playback %(field)s must be a boolean") % {"field": flag}
            )
    for field, upper in (("volume", 1), ("position", MAX_MEDIA_SECONDS)):
        if field not in value:
            continue
        number = value[field]
        if isinstance(number, bool) or not isinstance(number, int | float):
            raise ProtocolError(
                _("playback %(field)s must be a number") % {"field": field}
            )
        if not 0 <= number <= upper:
            raise ProtocolError(
                _("playback %(field)s is out of range") % {"field": field}
            )
    return {**value, "updated_at": server_time()}


def clean_token_frame(value):
    """A token's own frame (``data.frame``): a known frame id, else None (the
    token follows its player's or the GM's frame)."""
    from taflor_server import locks
    from taflor_server.preferences import DEFAULT_TOKEN_FRAME

    # The core's plain ring, or a frame of the game's plugins.
    known = isinstance(value, str) and (
        value == DEFAULT_TOKEN_FRAME or value in locks.ids("tokenFrames")
    )
    return value if known else None


def _clean_value(table, field, value, participants=None):
    if field in TRANSFORM_FIELDS:
        return _number(field, value)
    if field == "z":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ProtocolError(_("z must be an integer"))
        if abs(value) > MAX_Z:
            raise ProtocolError(_("z is out of range"))
        return value
    if field == "name":
        if not isinstance(value, str):
            raise ProtocolError(_("name must be a string"))
        return value[: TableObject._meta.get_field("name").max_length]
    if field == "data":
        if not isinstance(value, dict):
            raise ProtocolError(_("data must be an object"))
        if _too_deep(value):
            raise ProtocolError(_("data is nested too deeply"), code=PAYLOAD_TOO_LARGE)
        if "playback" in value:
            value = {**value, "playback": clean_playback(value["playback"])}
        if isinstance(value.get("grid"), dict):
            value = {**value, "grid": clean_grid_measure(value["grid"])}
        if "fog" in value:
            value = {**value, "fog": clean_fog(value["fog"])}
        if "effect" in value:
            value = {**value, "effect": clean_object_effect(value["effect"])}
        if "imageFrame" in value:
            value = {**value, "imageFrame": clean_image_frame(value["imageFrame"])}
        if "frame" in value:
            value = {**value, "frame": clean_token_frame(value["frame"])}
        return value
    if field in ("hidden", "locked"):
        if not isinstance(value, bool):
            raise ProtocolError(_("%(field)s must be a boolean") % {"field": field})
        return value
    if field == "layer":
        if not isinstance(value, str) or value not in LAYERS:
            raise ProtocolError(_("unknown layer"))
        return value
    if field == "controlled_by":
        if not isinstance(value, list) or not all(
            isinstance(user_id, int) and not isinstance(user_id, bool)
            for user_id in value
        ):
            raise ProtocolError(_("controlled_by must be a list of user ids"))
        if not set(value) <= (participants or participant_ids)(table):
            raise ProtocolError(_("controlled_by may only name table members"))
        return sorted(set(value))
    if field == SOURCE_FIELD:
        if value is None:
            return None
        try:
            return SourceRef.from_dict(value).as_dict()
        except (TypeError, ValueError):
            raise ProtocolError(_("unknown token source")) from None
    raise ProtocolError(_("unknown field %(field)s") % {"field": field})


def clean_patch(table, patch, allowed_fields, gm_fields=None, participants=None):
    """Validate a patch and return its cleaned values.

    Raises ``ProtocolError`` if the patch is not an object, names a field
    outside ``allowed_fields`` or carries an invalid value. Nothing is applied
    partially. ``gm_fields`` are the fields the GM may send in this message
    (``GM_FIELDS`` for an update, ``CREATE_FIELDS`` for a new object): a
    refused field among them is a matter of rights (``role.denied``), any
    other one an invalid message. ``participants(table)`` gives the members
    ``controlled_by`` may name (``participant_ids`` by default), for a batch
    that asks the host once.
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("patch must be an object"))
    forbidden = sorted(set(patch) - set(allowed_fields))
    if forbidden:
        rights = gm_fields is not None and set(forbidden) <= set(gm_fields)
        raise ProtocolError(
            _("not allowed to change %(fields)s") % {"fields": ", ".join(forbidden)},
            code=ROLE_DENIED if rights else PAYLOAD_INVALID,
        )
    check_storable(patch)
    return {
        field: _clean_value(table, field, value, participants)
        for field, value in patch.items()
    }


def _grid_size(obj):
    grid = obj.data.get("grid") if isinstance(obj.data, dict) else None
    if not isinstance(grid, dict) or grid.get("enabled") is False:
        return None
    size = grid.get("size")
    if isinstance(size, bool) or not isinstance(size, int | float):
        return None
    if not 0 < size <= MAX_COORDINATE:
        return None
    # The client draws no grid finer than this (grid.js MIN_CELL).
    return max(MIN_GRID_CELL, float(size))


def _contains(obj, x, y):
    """Whether world point x/y lies on ``obj``, taking its rotation into account."""
    cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
    angle = math.radians(-obj.rotation)
    dx, dy = x - cx, y - cy
    local_x = dx * math.cos(angle) - dy * math.sin(angle)
    local_y = dx * math.sin(angle) + dy * math.cos(angle)
    return abs(local_x) <= obj.width / 2 and abs(local_y) <= obj.height / 2


def _battlemaps(table):
    """The table's map-layer objects, topmost first, as the battlemap rule visits them."""
    return list(
        table.tableobject_set.filter(layer=TableObject.LAYER_MAP).order_by(
            "-z", "-created_at"
        )
    )


def battlemap_at(maps, x, y, exclude=None, grid_sizes=None):
    """The topmost object of ``maps`` with an enabled grid under x/y, or None.

    ``maps`` come from ``_battlemaps`` (topmost first); ``exclude`` is the pk
    of an object to skip (the token itself). ``grid_sizes`` maps a pk to the
    grid size to assume for that object instead of its own.
    """
    for obj in maps:
        if exclude is not None and obj.pk == exclude:
            continue
        size = (grid_sizes or {}).get(obj.pk) or _grid_size(obj)
        if size and _contains(obj, x, y):
            return obj
    return None


def _corners(obj):
    """The world corners of ``obj``'s rotated box, in order around it (top
    left, top right, bottom right, bottom left before the rotation), so they
    make its outline."""
    cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
    angle = math.radians(obj.rotation)
    cos, sin = math.cos(angle), math.sin(angle)
    half_width, half_height = obj.width / 2, obj.height / 2
    return [
        (cx + dx * cos - dy * sin, cy + dx * sin + dy * cos)
        for dx, dy in (
            (-half_width, -half_height),
            (half_width, -half_height),
            (half_width, half_height),
            (-half_width, half_height),
        )
    ]


def battlemap_under_box(maps, obj, exclude=None, grid_sizes=None):
    """The topmost gridded object of ``maps`` that holds ``obj``'s whole box, or None.

    The rule for paths: unlike tokens (judged by their centre), a path rides
    along with a map only when it lies completely on it. Its box is fitted to
    the curve. Arguments as for ``battlemap_at``.
    """
    corners = _corners(obj)
    for candidate in maps:
        if exclude is not None and candidate.pk == exclude:
            continue
        size = (grid_sizes or {}).get(candidate.pk) or _grid_size(candidate)
        if size and all(_contains(candidate, x, y) for x, y in corners):
            return candidate
    return None


#: How far a path's curve may reach out of its box before the server grows
#: the box (``grown_path_box``): the client fits the box to the curve, and
#: both are rounded to 2 decimals.
PATH_BOX_SLACK = 0.5


def path_segments(nodes, closed):
    """A path's cubic segments ``(p0, p1, p2, p3)`` of ``(x, y)`` points, as
    ``segments`` in ``static/table/js/objects/pathGeometry.js``."""
    count = len(nodes) if closed and len(nodes) > 2 else len(nodes) - 1
    result = []
    for index in range(count):
        a, b = nodes[index], nodes[(index + 1) % len(nodes)]
        out, into = a.get("out"), b.get("in")
        result.append(
            (
                (a["x"], a["y"]),
                (a["x"] + out[0], a["y"] + out[1]) if out else (a["x"], a["y"]),
                (b["x"] + into[0], b["y"] + into[1]) if into else (b["x"], b["y"]),
                (b["x"], b["y"]),
            )
        )
    return result


def _cubic_extrema(p0, p1, p2, p3):
    """The parameters in (0, 1) where one coordinate of a cubic turns."""
    a = -p0 + 3 * p1 - 3 * p2 + p3
    b = 2 * (p0 - 2 * p1 + p2)
    c = p1 - p0
    if abs(a) < 1e-12:
        roots = [-c / b] if abs(b) > 1e-12 else []
    else:
        disc = b * b - 4 * a * c
        roots = []
        if disc >= 0:
            root = math.sqrt(disc)
            roots = [(-b + root) / (2 * a), (-b - root) / (2 * a)]
    return [t for t in roots if 0 < t < 1]


def path_curve_bounds(nodes, closed):
    """``(left, top, right, bottom)`` of a path's curve (not of its handles)
    in box-local px, as ``curveBounds`` in ``pathGeometry.js``."""
    xs = [node["x"] for node in nodes]
    ys = [node["y"] for node in nodes]
    for cubic in path_segments(nodes, closed):
        for axis in (0, 1):
            for t in _cubic_extrema(*(point[axis] for point in cubic)):
                u = 1 - t
                weights = (u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t)
                xs.append(sum(w * p[0] for w, p in zip(weights, cubic, strict=True)))
                ys.append(sum(w * p[1] for w, p in zip(weights, cubic, strict=True)))
    return min(xs), min(ys), max(xs), max(ys)


def grown_path_box(box, nodes, closed):
    """A path's box ``(x, y, width, height, rotation)`` grown to cover its
    curve, and its nodes rebased into it, or None when the curve lies within
    the box already.

    The client fits a path's box to its curve (``fitBox``), but a path from
    the API or a plugin may come with a box that leaves part of the stroke
    out, and the fog decides by the box. The box only grows, and the curve
    stays where it is on the table, its rotation included.
    """
    x, y, width, height, rotation = box
    left, top, right, bottom = path_curve_bounds(nodes, closed)
    slack = PATH_BOX_SLACK
    if (
        left >= -slack
        and top >= -slack
        and right <= width + slack
        and bottom <= height + slack
    ):
        return None
    left, top = min(0.0, left), min(0.0, top)
    right, bottom = max(width, right), max(height, bottom)
    grown_width, grown_height = right - left, bottom - top
    # The new centre in the old local frame, turned into world space.
    dx = left + grown_width / 2 - width / 2
    dy = top + grown_height / 2 - height / 2
    angle = math.radians(rotation or 0)
    cos, sin = math.cos(angle), math.sin(angle)
    centre_x = x + width / 2 + dx * cos - dy * sin
    centre_y = y + height / 2 + dx * sin + dy * cos
    grown = (
        _number("x", round(centre_x - grown_width / 2, 2)),
        _number("y", round(centre_y - grown_height / 2, 2)),
        _number("width", round(grown_width, 2)),
        _number("height", round(grown_height, 2)),
        rotation,
    )
    rebased = [
        {**node, "x": round(node["x"] - left, 2), "y": round(node["y"] - top, 2)}
        for node in nodes
    ]
    return grown, rebased


def scaled_path_nodes(nodes, sx, sy):
    """A path's nodes and handles scaled with its box, rounded to 2 decimals."""

    def handle(value):
        return (
            None
            if value is None
            else [round(value[0] * sx, 2), round(value[1] * sy, 2)]
        )

    return [
        {
            **node,
            "x": round(node["x"] * sx, 2),
            "y": round(node["y"] * sy, 2),
            "in": handle(node.get("in")),
            "out": handle(node.get("out")),
        }
        for node in nodes
    ]


def snap_drop(table, x, y, width, height=None, maps=None):
    """Top left of a new ``width`` × ``height`` token (square without a
    height) dropped at x/y, snapped to the grid of the battlemap there if it
    snaps; None otherwise. ``maps``: the table's ``_battlemaps``, read
    already."""
    battlemap = battlemap_at(_battlemaps(table) if maps is None else maps, x, y)
    if battlemap is None or not _grid_snaps(battlemap):
        return None
    return snap_position(battlemap, _grid_size(battlemap), x, y, width, height or width)


def drop_grid(table, x, y):
    """``(cell size, snap)`` of the battlemap at x/y if it snaps, else None:
    ``snap(left, top, width, height)`` is the top left of that box snapped to
    the map's cells (``snap_position``), for many boxes with one query."""
    battlemap = battlemap_at(_battlemaps(table), x, y)
    if battlemap is None or not _grid_snaps(battlemap):
        return None
    size = _grid_size(battlemap)

    def snap(left, top, width, height):
        return snap_position(
            battlemap, size, left + width / 2, top + height / 2, width, height
        )

    return size, snap


def grid_cell_at(table, x, y, maps=None):
    """Cell size of the topmost gridded map-layer object under x/y, or None.
    ``maps``: the table's ``_battlemaps``, read already."""
    obj = battlemap_at(_battlemaps(table) if maps is None else maps, x, y)
    return None if obj is None else _grid_size(obj)


def _round_half_up(value):
    """``Math.round`` of JavaScript, so server and client count cells alike."""
    return math.floor(value + 0.5)


def scaled_token_box(obj, old_size, new_size):
    """``(x, y, width, height)`` of a token moved from a grid of ``old_size`` to ``new_size``.

    A token covers ``n = max(1, round(width / old_size))`` cells, one without
    an old grid (``old_size`` None). It becomes ``n`` new cells wide, keeps
    its aspect and its centre. Values are rounded to 2 decimals like the
    client's.
    """
    cells = max(1, _round_half_up(obj.width / old_size)) if old_size else 1
    width = cells * new_size
    height = obj.height * width / obj.width
    cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
    return (
        round(cx - width / 2, 2),
        round(cy - height / 2, 2),
        round(width, 2),
        round(height, 2),
    )


def _grid_offsets(obj, size):
    """The grid's offsets, folded into one cell like the client's ``readGrid``."""
    grid = obj.data.get("grid") if isinstance(obj.data, dict) else None

    def offset(key):
        value = grid.get(key) if isinstance(grid, dict) else None
        if isinstance(value, bool) or not isinstance(value, int | float):
            return 0.0
        return float(value) % size if math.isfinite(value) else 0.0

    return offset("offsetX"), offset("offsetY")


def _to_local(obj, x, y):
    """World point → ``obj``'s local frame (unrotated, origin top left); grid.js ``toLocal``."""
    angle = math.radians(-obj.rotation)
    dx, dy = x - (obj.x + obj.width / 2), y - (obj.y + obj.height / 2)
    return (
        dx * math.cos(angle) - dy * math.sin(angle) + obj.width / 2,
        dx * math.sin(angle) + dy * math.cos(angle) + obj.height / 2,
    )


def _to_world(obj, x, y):
    """``obj``'s local frame → world point; grid.js ``toWorld``."""
    angle = math.radians(obj.rotation)
    dx, dy = x - obj.width / 2, y - obj.height / 2
    return (
        obj.x + obj.width / 2 + dx * math.cos(angle) - dy * math.sin(angle),
        obj.y + obj.height / 2 + dx * math.sin(angle) + dy * math.cos(angle),
    )


def clamp(value):
    return max(-MAX_COORDINATE, min(MAX_COORDINATE, value))


def _clamp_inside(centre, extent, size):
    """``centre`` moved so an ``extent`` wide token stays within ``0..size`` if it fits."""
    half = min(extent, size) / 2
    return max(half, min(centre, size - half))


def _box(obj):
    return (obj.x, obj.y, obj.width, obj.height, obj.rotation)


def carried_token_box(token, before, after, locked=False, measure=False, turn=True):
    """``(x, y, width, height, rotation)`` of a token on a battlemap that changed.

    ``before`` and ``after`` are the map before and after the change. The
    token keeps its position in cells of the map's grid, measured in the
    map's local frame: ``cellpos = (centre - offset) / size`` on the old
    grid, then ``centre' = offset' + cellpos * size'`` on the new one, with
    the old and the new box. Without an old grid (switched off) the centre
    keeps its relative place on the map instead. So a move translates the
    token, a resize carries it proportionally and a rotation turns it around
    the map, adding the map's rotation delta to its own.

    When the grid size changed, an unlocked token keeps its cell count (see
    ``scaled_token_box``), and one whose cell no longer lies on the map (the
    grid grew) is kept inside the map's box. Otherwise, and always for
    ``locked`` tokens, the size stays. A ``measure`` is never rounded to
    cells: when the grid size changed with the box (a map resize), it scales
    by ``size' / size`` so it keeps measuring the same distance. Without
    ``turn`` the object keeps its own rotation (a position marker stands
    upright). Values are rounded to 2 decimals like the client's; positions
    stay within the coordinate range.
    """
    old_size, new_size = _grid_size(before), _grid_size(after)
    local_x, local_y = _to_local(
        before, token.x + token.width / 2, token.y + token.height / 2
    )
    new_x, new_y = _grid_offsets(after, new_size)
    if old_size:
        old_x, old_y = _grid_offsets(before, old_size)
        local_x = new_x + (local_x - old_x) / old_size * new_size
        local_y = new_y + (local_y - old_y) / old_size * new_size
    else:
        local_x *= after.width / before.width
        local_y *= after.height / before.height
    width, height = token.width, token.height
    if measure:
        if old_size and old_size != new_size and not locked:
            width = round(width * new_size / old_size, 2)
            height = round(height * new_size / old_size, 2)
    elif old_size != new_size and not locked:
        _x, _y, width, height = scaled_token_box(token, old_size, new_size)
        # A bigger grid has fewer cells: tokens beyond them stay on the map's edge.
        local_x = _clamp_inside(local_x, width, after.width)
        local_y = _clamp_inside(local_y, height, after.height)
    cx, cy = _to_world(after, local_x, local_y)
    turned = after.rotation - before.rotation if turn else 0
    rotation = round((token.rotation + turned) % 360, 2)
    return (
        clamp(round(cx - width / 2, 2)),
        clamp(round(cy - height / 2, 2)),
        width,
        height,
        0.0 if rotation == 360 else rotation,
    )


def is_effect_marker(obj):
    """Whether a marker is an area effect (else a position marker)."""
    return isinstance(obj.data, dict) and obj.data.get("group") == "effect"


def _grid_snaps(obj):
    """Whether objects moved onto this battlemap snap to its cells (``grid.snap``)."""
    grid = obj.data.get("grid") if isinstance(obj.data, dict) else None
    return not isinstance(grid, dict) or grid.get("snap") is not False


def snap_position(battlemap, size, x, y, width, height):
    """Top left of a ``width`` × ``height`` box centred on x/y, snapped to the
    battlemap's cells like the client's ``snapPosition``: about one cell or
    larger aligns its edges with grid lines, smaller ones sit in a cell's
    centre."""
    offset_x, offset_y = _grid_offsets(battlemap, size)
    local_x, local_y = _to_local(battlemap, x, y)

    def snap(centre, extent, offset):
        if extent >= size * 0.75:
            return (
                _round_half_up((centre - extent / 2 - offset) / size) * size
                + offset
                + extent / 2
            )
        return math.floor((centre - offset) / size) * size + offset + size / 2

    cx, cy = _to_world(
        battlemap, snap(local_x, width, offset_x), snap(local_y, height, offset_y)
    )
    return round(cx - width / 2, 2), round(cy - height / 2, 2)


def battlemap_changed(before, after):
    """Whether an update of ``before`` to ``after`` carries the tokens on it.

    That is when ``after`` is a map-layer object with an enabled grid and
    its box changed (move, resize, rotation) or its grid size changed,
    including the grid being switched on. Offset, colour and opacity alone
    don't count, nor does switching the grid off.
    """
    if after.layer != TableObject.LAYER_MAP:
        return False
    new = _grid_size(after)
    if new is None:
        return False
    return _box(before) != _box(after) or _grid_size(before) != new


def carry_tokens_on(battlemap, before, include_hidden=True):
    """Carry the tokens on ``battlemap`` along with its change; return them.

    ``before`` is an unsaved copy of the map before the change: a token
    belongs to it when, by the battlemap rule, it is the topmost gridded
    map-layer object under the token's centre, counting the map as gridded
    even if its old grid was off. Each token gets ``carried_token_box``.
    Locked tokens are carried only when the map's box changed, and keep
    their size; hidden ones only with ``include_hidden`` (the GM's
    updates), so a player never shifts what they can't see. Measures, props
    and paths are carried like locked tokens, scaling with a map resize (see
    ``carried_token_box``); a path only when it lies completely on the map
    (``battlemap_under_box``), and its nodes scale with its box. Call inside the
    transaction that saves the map; the tokens are locked in ``pk`` order.
    """
    table = battlemap.table
    box_changed = _box(before) != _box(battlemap)
    maps = [before if obj.pk == battlemap.pk else obj for obj in _battlemaps(table)]
    # Plugin and extension kinds with carriedByMaps (§7.7): "token" ones as
    # tokens, "measure" ones as measures.
    carried_kinds = {
        kind: spec.carried for kind, spec in kind_specs().items() if spec.carried
    }
    as_tokens = tuple(kind for kind, how in carried_kinds.items() if how == "token")
    sizes = {battlemap.pk: _grid_size(before) or _grid_size(battlemap)}
    tokens = (
        TableObject.objects.select_for_update(of=("self",))
        .filter(table=table)
        .filter(
            # A grid-only change rescales unlocked tokens; a box change
            # carries every token, measure and prop on the map.
            kind__in=(
                TableObject.KIND_TOKEN,
                TableObject.KIND_MARKER,
                *METRIC_KINDS,
                *carried_kinds,
            )
            if box_changed
            else (TableObject.KIND_TOKEN, *as_tokens)
        )
        .filter(**({} if include_hidden else {"hidden": False}))
        .filter(**({} if box_changed else {"locked": False}))
        .select_related("table")
        .prefetch_related("controlled_by")
        # A stable lock order, so concurrent carries can't deadlock.
        .order_by("pk")
    )
    changed = []
    now = timezone.now()
    fields = ("x", "y", "width", "height", "rotation")
    reshaped = False
    for token in tokens:
        if token.kind == TableObject.KIND_PATH:
            on = battlemap_under_box(maps, token, exclude=token.pk, grid_sizes=sizes)
        else:
            cx, cy = token.x + token.width / 2, token.y + token.height / 2
            on = battlemap_at(maps, cx, cy, exclude=token.pk, grid_sizes=sizes)
        if on is not before:
            continue
        # An effect marker scales with the map like a measure; a position
        # marker only moves, at its size and upright.
        effect = token.kind == TableObject.KIND_MARKER and is_effect_marker(token)
        position = token.kind == TableObject.KIND_MARKER and not effect
        box = carried_token_box(
            token,
            before,
            battlemap,
            locked=token.locked or position,
            measure=token.kind in METRIC_KINDS
            or token.kind == TableObject.KIND_MARKER
            or carried_kinds.get(token.kind) == "measure",
            turn=not position,
        )
        if effect and (box[2], box[3]) != (
            effect_extent(box[2]),
            effect_extent(box[3]),
        ):
            # A map scaled a lot keeps its effects within their bounds, centred.
            width, height = effect_extent(box[2]), effect_extent(box[3])
            box = (
                round(box[0] + (box[2] - width) / 2, 2),
                round(box[1] + (box[3] - height) / 2, 2),
                width,
                height,
                box[4],
            )
        if box == _box(token):
            continue
        if token.kind == TableObject.KIND_PATH and box[2:4] != (
            token.width,
            token.height,
        ):
            # A path's nodes are box-local px: they scale with its box.
            token.data = {
                **token.data,
                "nodes": scaled_path_nodes(
                    token.data.get("nodes", []),
                    box[2] / token.width,
                    box[3] / token.height,
                ),
            }
            reshaped = True
        for field, value in zip(fields, box, strict=True):
            setattr(token, field, value)
        token.modified_at = now
        changed.append(token)
    saved = [*fields, "modified_at", *(("data",) if reshaped else ())]
    TableObject.objects.bulk_update(changed, saved)
    hooks.objects_changed(changed, saved)
    return changed


def participant_ids(table):
    """The ids of the table's GMs and players (``TableHost.members``)."""
    return {
        member.user_id
        for member in get_host().members(table)
        if member.role in (ROLE_GM, ROLE_PLAYER)
    }


def apply_patch(obj, patch):
    """Apply a cleaned patch to ``obj`` and save it."""
    controlled_by = set_fields(obj, patch)
    obj.save()
    if controlled_by is not None:
        obj.controlled_by.set(controlled_by)


def set_fields(obj, patch):
    """Apply a cleaned patch to ``obj`` without saving it, and return its
    ``controlled_by`` (None: not in the patch), which needs a saved object."""
    controlled_by = patch.pop("controlled_by", None)
    for field, value in patch.items():
        if field == "data":
            merged = {**obj.data, **value}
            if policy_registry.EXT in value:
                # One plugin's namespace at a time; None removes it.
                ext = obj.data.get(policy_registry.EXT)
                ext = {**(ext if isinstance(ext, dict) else {}), **value["ext"]}
                merged["ext"] = {
                    key: item for key, item in ext.items() if item is not None
                }
            if len(json.dumps(merged)) > MAX_DATA_BYTES:
                raise ProtocolError(_("data is too large"), code=PAYLOAD_TOO_LARGE)
            obj.data = merged
        else:
            setattr(obj, field, value)
    return controlled_by


def group_send(group, message, exclude=None, reply_to=None):
    """Send ``message`` to the sockets of ``group`` but ``exclude`` (a
    channel name). ``reply_to`` ``(channel name, request)``: that socket's
    copy carries ``request``, no other socket sees it."""
    event = {"type": "table.message", "message": message, "exclude": exclude}
    if reply_to is not None:
        event["reply_to"] = list(reply_to)
    async_to_sync(get_channel_layer().group_send)(group, event)


def broadcast_upserted(
    obj,
    was_hidden=False,
    by=None,
    die=None,
    fling=None,
    shaper=None,
    controllers=None,
    reply_to=None,
):
    """Send ``obj`` to the GM, and to the players only while they may see it.

    ``was_hidden``: whether it was hidden from players before the change
    (hidden or fogged). Players get ``object.deleted`` when it has just become
    hidden from them, so a hidden object never stays on (or reaches) a
    player's screen. ``by``: the id of the user whose ``object.update`` this
    is, like a preview's; the clients draw a moved token's trail in that
    user's colour and style. ``die``: ``{action, value}`` after ``die.set``
    or ``die.roll`` (and a toss that rolls), so clients turn or tumble the
    die. ``fling``: ``{ms}`` after a toss, so clients let it fly to its box.
    The GM's message carries the GM's shape, the players' (viewers included)
    the players' (``shaping``: from the cache, without asking the host).
    ``shaper``: one ``shaping.Shaper`` of the table for a batch of objects,
    so the batch reads the game's plugin lock once.
    ``controllers``: its ``controller_ids()`` where a batch read them
    together; else read once here for both shapes. ``reply_to``: whose copy,
    the upsert or the deletion, carries a request (``group_send``).
    """
    table = obj.table
    shaper = shaper or shaping.Shaper(table)
    if controllers is None:
        controllers = obj.controller_ids()
    extra = {}
    if by is not None:
        extra["by"] = by
    if die is not None:
        extra["die"] = die
    if fling is not None:
        extra["fling"] = fling
    broadcast_gm_upserted(
        obj, shaper=shaper, controllers=controllers, reply_to=reply_to, **extra
    )
    if not obj.hidden_from_players:
        shape = shaper.shape(obj, False, controllers)
        group_send(
            table.players_group,
            {"type": "object.upserted", "object": shape, **extra},
            reply_to=reply_to,
        )
    elif not was_hidden:
        group_send(
            table.players_group,
            {"type": "object.deleted", "id": str(obj.pk)},
            reply_to=reply_to,
        )


def broadcast_gm_upserted(obj, shaper=None, controllers=None, reply_to=None, **extra):
    """Send ``obj`` in the GM's shape to the GM group alone, e.g. after
    something only the GM sees of it changed. ``controllers``: its
    ``controller_ids()``, if the caller read them."""
    shaper = shaper or shaping.Shaper(obj.table)
    group_send(
        obj.table.gm_group,
        {
            "type": "object.upserted",
            "object": shaper.shape(obj, True, controllers),
            **extra,
        },
        reply_to=reply_to,
    )


def broadcast_deleted(table, object_id, was_hidden, reply_to=None):
    """Tell everyone ``object_id`` is gone; players only if they could see it.
    ``reply_to``: whose copy carries a request (``group_send``)."""
    message = {"type": "object.deleted", "id": str(object_id)}
    group_send(table.gm_group, message, reply_to=reply_to)
    if not was_hidden:
        group_send(table.players_group, message, reply_to=reply_to)


# A forgotten showcase expires after a long session; reconnects within it see it.
SHOWCASE_SECONDS = 12 * 60 * 60


def _showcase_key(table_id):
    return f"table:{table_id}:showcase"


def _cached_showcase(table_id):
    """The cached ``{"showcase": payload, "object": {id, file} | None}``, or
    None. The showcase and the image it watches share one cache entry, so an
    eviction drops both together, never the watch alone."""
    value = cache.get(_showcase_key(table_id))
    return value if isinstance(value, dict) and "showcase" in value else None


def get_showcase(table):
    """The image the GM currently shows everyone, or None.

    It lives in the shared cache for ``SHOWCASE_SECONDS``, so every web
    process and every reconnect sees it; it doesn't need to survive a cache
    flush.
    """
    value = _cached_showcase(table.pk)
    return value["showcase"] if value else None


def showcase_object(table_id):
    """The image object the current showcase shows, as ``set_showcase`` kept
    it: ``{key, id, file}`` (the showcase's key, the object's pk as text and
    its file's name), or None while it shows no object."""
    value = _cached_showcase(table_id)
    if not value or not value.get("object"):
        return None
    return {"key": value["showcase"]["key"], **value["object"]}


def source_showcase(table, user, ref):
    """The showcase of the source ``ref``'s whole picture as ``user`` may see
    it (``TokenSourceProvider.image``): ``{key, kind, name, image_url}``, a
    new ``key`` each time (§6.6). Without a picture ``image_url`` is None and
    clients show a card with the name's initial; LookupError for a source the
    provider doesn't know."""
    host = get_host()
    provider = host.token_provider(table, ref.provider)
    if provider is None:
        raise LookupError(ref)
    record = host.resolve(table, ref)
    url = provider.image(table, ref, user, SHOWCASE_IMAGE_SIZE)
    return new_showcase(ref.kind, record.name, url or None)


def image_shown_to_players(obj):
    """Whether players see all of the image object ``obj`` on the table, so
    the showcase may show it to them.

    Not while it is hidden or in unexplored fog (``hidden_from_players``),
    while it is a battlemap whose own fog isn't explored everywhere, or, on
    the map layer (never ``fogged``), while any part of it lies under the
    unexplored fog of the battlemap there.
    """
    from taflor_server import fog

    if obj.hidden_from_players:
        return False
    if fog.is_active(obj) and not fog.Mask.of(obj).fully_explored():
        return False
    return not (
        obj.layer == TableObject.LAYER_MAP and fog.FogMaps(obj.table).box_fogged(obj)
    )


def object_showcase(obj):
    """The showcase of the image object ``obj``: its own file, under its name
    (``{key, kind: "image", name, image_url}``).

    Players get it, so it shows only an image they see on the table
    (``image_shown_to_players``); ``showcase_guard`` closes it once that
    changes. ProtocolError for any other kind, an image without a file and an
    image players don't see.
    """
    if obj.kind != obj.KIND_IMAGE:
        raise ProtocolError(_("only an image can be shown to everyone"))
    url = obj.get_url()
    if not url:
        raise ProtocolError(_("this image has no picture to show"))
    if not image_shown_to_players(obj):
        raise ProtocolError(
            _("players don't see all of this image: reveal it to them first"),
            code=ROLE_DENIED,
        )
    return new_showcase(obj.KIND_IMAGE, obj.name, url)


def new_showcase(kind, name, image_url):
    """A showcase payload (§6.6): the ``key`` is new for every showcase, so
    clients tell a new one from the same one again."""
    return {
        "key": uuid.uuid4().hex,
        "kind": kind,
        "name": name,
        "image_url": image_url,
    }


#: The size a showcase asks its source's picture in: the longest side in px
#: (a provider doesn't enlarge a smaller picture).
SHOWCASE_IMAGE_SIZE = 1600


def set_showcase(table, showcase, obj=None):
    """Show ``showcase`` (``source_showcase``, ``object_showcase``) to
    everyone, or hide it. ``obj`` is the image object it shows, if any:
    ``showcase_guard`` watches it and hides the showcase when players no
    longer see the image, it goes or its file changes. Both go into one
    cache entry (``_cached_showcase``)."""
    if showcase is None:
        cache.delete(_showcase_key(table.pk))
    else:
        watched = None if obj is None else {"id": str(obj.pk), "file": obj.file.name}
        cache.set(
            _showcase_key(table.pk),
            {"showcase": showcase, "object": watched},
            timeout=SHOWCASE_SECONDS,
        )
    message = {"type": "showcase", "showcase": showcase}
    group_send(table.gm_group, message)
    group_send(table.players_group, message)


def hide_from_players(table, object_id):
    """Tell the players ``object_id`` is gone, as when it moves into the fog:
    a preview took it there."""
    group_send(table.players_group, {"type": "object.deleted", "id": str(object_id)})


def show_to_players(table, object_id):
    """Give the players ``object_id`` back as it is stored, unless it is hidden
    from them: a preview that took it into the fog came out again, or ended."""
    obj = (
        TableObject.objects.filter(table=table, pk=object_id)
        .select_related("table")
        .prefetch_related("controlled_by")
        .first()
    )
    if obj is None or obj.hidden_from_players:
        return
    shape = shaping.Shaper(table).shape(obj, False, obj.controller_ids())
    group_send(table.players_group, {"type": "object.upserted", "object": shape})


def broadcast_preview(table, object_id, hidden, patch, user_id, exclude):
    message = {
        "type": "object.preview",
        "id": str(object_id),
        "patch": patch,
        "by": user_id,
    }
    group_send(table.gm_group, message, exclude=exclude)
    if not hidden:
        group_send(table.players_group, message, exclude=exclude)


def clean_point(content):
    """The world position of a ping."""
    return {"x": _number("x", content.get("x")), "y": _number("y", content.get("y"))}


def clean_rect(value):
    """A world rectangle ``{x, y, width, height}``; width and height are > 0."""
    if not isinstance(value, dict):
        raise ProtocolError(_("rect must be an object"))
    return {
        field: _number(field, value.get(field))
        for field in ("x", "y", "width", "height")
    }


def centre_rect(rect, x, y):
    """``rect`` moved so its centre lies on x/y, kept inside the coordinate range."""
    x, y = _number("x", x), _number("y", y)
    width, height = rect["width"], rect["height"]
    return {
        "x": max(-MAX_COORDINATE, min(x - width / 2, MAX_COORDINATE - width)),
        "y": max(-MAX_COORDINATE, min(y - height / 2, MAX_COORDINATE - height)),
        "width": width,
        "height": height,
    }


def gather_token_positions(tokens, point, locked=(), gap=24):
    """Free-form rings for PC/pet tokens, clear of each other and locked tokens.

    A token's half-diagonal encloses even a rotated box. Ring spacing uses the
    largest such radius on each ring, so no grid or pairwise placement search
    is needed. Larger tokens take the inner rings. The formation's bounding
    centre is the requested point unless a locked token blocks that space.
    """
    if not tokens:
        return {}

    def radius(token):
        return math.hypot(token.width, token.height) / 2

    ordered = sorted(tokens, key=lambda token: (-radius(token), str(token.pk)))
    fixed = [
        (token.x + token.width / 2, token.y + token.height / 2, radius(token))
        for token in locked
    ]
    placed = []
    previous_radius = previous_token_radius = 0
    offset = 0
    ring_number = 1
    while offset < len(ordered):
        count = min(6 * ring_number, len(ordered) - offset)
        ring = ordered[offset : offset + count]
        largest = max(radius(token) for token in ring)
        spacing = 2 * largest + gap
        own_radius = spacing / (2 * math.sin(math.pi / count)) if count > 1 else 0
        ring_radius = max(
            own_radius,
            previous_radius + previous_token_radius + largest + gap if offset else 0,
        )
        while True:
            positions = [
                (
                    point["x"]
                    + ring_radius
                    * math.cos(-math.pi / 2 + 2 * math.pi * index / count),
                    point["y"]
                    + ring_radius
                    * math.sin(-math.pi / 2 + 2 * math.pi * index / count),
                )
                for index in range(count)
            ]
            blocked = [
                math.hypot(fx - point["x"], fy - point["y"]) + fr + largest + gap
                for (cx, cy), token in zip(positions, ring, strict=True)
                for fx, fy, fr in fixed
                if math.hypot(cx - fx, cy - fy) < radius(token) + fr + gap
            ]
            if not blocked:
                break
            ring_radius = max(ring_radius + gap, *blocked)
            if ring_radius > 2 * MAX_COORDINATE:
                raise ProtocolError(_("formation is too large"))
        placed.extend(zip(ring, positions, strict=True))
        previous_radius, previous_token_radius = ring_radius, largest
        offset += count
        ring_number += 1

    if fixed:
        shift_x = shift_y = 0
    else:
        left = min(cx - radius(token) for token, (cx, _cy) in placed)
        right = max(cx + radius(token) for token, (cx, _cy) in placed)
        top = min(cy - radius(token) for token, (_cx, cy) in placed)
        bottom = max(cy + radius(token) for token, (_cx, cy) in placed)
        shift_x = point["x"] - (left + right) / 2
        shift_y = point["y"] - (top + bottom) / 2
    boxes = {
        token.pk: {
            "x": cx + shift_x - token.width / 2,
            "y": cy + shift_y - token.height / 2,
        }
        for token, (cx, cy) in placed
    }
    for axis in ("x", "y"):
        low = -MAX_COORDINATE - min(box[axis] for box in boxes.values())
        dimension = "width" if axis == "x" else "height"
        high = MAX_COORDINATE - max(
            boxes[token.pk][axis] + getattr(token, dimension) for token in tokens
        )
        if low > high:
            raise ProtocolError(_("formation is too large"))
        shift = max(low, min(0, high))
        for box in boxes.values():
            box[axis] += shift
    if fixed and any(
        math.hypot(
            boxes[token.pk]["x"] + token.width / 2 - fx,
            boxes[token.pk]["y"] + token.height / 2 - fy,
        )
        < radius(token) + fr + gap
        for token in tokens
        for fx, fy, fr in fixed
    ):
        raise ProtocolError(_("formation is too large"))
    return boxes


def gather_boxes(table, tokens, point, locked=()):
    """Where the GM's gather puts ``tokens``: ``{pk: patch}``.

    Free-form rings around ``point`` (``gather_token_positions``). When
    ``point`` lies on a battlemap that snaps, the tokens belong to it: each
    takes its grid like a token dragged onto it (``scaled_token_box``, its
    size unchanged if it is on that map already) and lands on its cells
    (``snap_position``), so the map carries them from then on.
    """
    maps = _battlemaps(table)
    target = battlemap_at(maps, point["x"], point["y"])
    size = _grid_size(target) if target is not None else None
    if target is None or not _grid_snaps(target):
        return gather_token_positions(tokens, point, locked)
    sized = []
    for token in tokens:
        cx, cy = token.x + token.width / 2, token.y + token.height / 2
        here = battlemap_at(maps, cx, cy, exclude=token.pk)
        if here is not None and here.pk == target.pk:
            width, height = token.width, token.height
        else:
            from_size = _grid_size(here) if here is not None else None
            _x, _y, width, height = scaled_token_box(token, from_size, size)
        sized.append(
            SimpleNamespace(
                pk=token.pk,
                x=cx - width / 2,
                y=cy - height / 2,
                width=width,
                height=height,
            )
        )
    positions = gather_token_positions(sized, point, locked)
    boxes = {}
    for token in sized:
        x, y = positions[token.pk]["x"], positions[token.pk]["y"]
        x, y = snap_position(
            target,
            size,
            x + token.width / 2,
            y + token.height / 2,
            token.width,
            token.height,
        )
        boxes[token.pk] = {
            "x": clamp(x),
            "y": clamp(y),
            "width": token.width,
            "height": token.height,
        }
    return boxes


def broadcast_ping(table, ping, exclude):
    """Send a ping to everyone at the table except the pinging socket.

    A ping only carries a position, who sent it and the sender's ping style
    (``preferences.PING_STYLES``), so players may get the GM's pings and
    each other's.
    """
    message = {"type": "ping", **ping}
    group_send(table.gm_group, message, exclude=exclude)
    group_send(table.players_group, message, exclude=exclude)


def broadcast_ruler(table, ruler, exclude):
    """Send a measurement in progress to everyone at the table but its sender.

    Like a ping it carries only points and who measures, so players may get
    the GM's and each other's.
    """
    message = {"type": "ruler", **ruler}
    group_send(table.gm_group, message, exclude=exclude)
    group_send(table.players_group, message, exclude=exclude)


def broadcast_cursor(table, cursor, exclude):
    """Send a ghost cursor (``cursor``) or its end (``cursor.leave``) to
    everyone at the table but its sender; nothing is stored."""
    group_send(table.gm_group, cursor, exclude=exclude)
    group_send(table.players_group, cursor, exclude=exclude)


def broadcast_view_pull(table, rect, user_id):
    """Move every player's camera to the world rectangle the GM sees."""
    group_send(table.players_group, {"type": "view.pull", "rect": rect, "by": user_id})
