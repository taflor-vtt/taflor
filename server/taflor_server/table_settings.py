"""Settings of a whole table: name, table cloth (colour, image, pattern),
defaults for new battlemaps, the start view, the animated effect, what
players may create and change (``permissions``) and whether everyone's ghost
cursors are shared (``cursors``).

The GM changes them with the websocket message ``table.update`` (the cloth
image through ``table:cloth``); everyone gets ``table.updated`` with the
table dict, ``{id, name, settings, ext}`` (SPEC §6.4). ``ext`` is what plugins
keep on the table (``table.ext``), stored under ``Table.settings["ext"]``. ``grid_defaults`` fill a battlemap's grid when it is switched on
for the first time, and the grid of a map a host's ``table_created`` lays out. ``start_view``
is where the camera starts: the world point in the middle of the screen and
the zoom, so it suits any screen size.
"""

import functools
import json
import math
import re

from django.db import transaction
from django.utils.translation import gettext as _

from taflor_server.permissions import clean_permissions
from taflor_server.protocol import (
    PAYLOAD_TOO_LARGE,
    PLUGIN_DISABLED,
    ROLE_DENIED,
    ProtocolError,
    check_storable,
    clean_amount,
    clean_unit,
    group_send,
)

COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
MIN_GRID_SIZE = 8
MAX_GRID_SIZE = 1000
GRID_DEFAULTS = {
    "size": 64,
    "color": "#000000",
    "opacity": 0.4,
    "unit": "m",
    "amount": 1,
}
# ``table.update``: ``{name?, settings?}``; the settings the GM may change.
# ``cloth_image_url`` is sent but read-only (the cloth image is uploaded).
TABLE_FIELDS = ("name", "settings")
SETTINGS_FIELDS = (
    "background_color",
    "pattern",
    "grid_defaults",
    "start_view",
    "effect",
    "player_permissions",
    "cursors",
)
READ_ONLY_SETTINGS = ("cloth_image_url",)
# ``Table.settings["ext"]``: per plugin id, what the plugin keeps on the table.
EXT_KEY = "ext"
PLUGIN_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{1,31}")
MAX_EXT_BYTES = 64 * 1024
# The cloth's patterns: those the bundled plugins contribute to
# ``clothPatterns`` (``plugins/cloth-patterns/``, the client's registry of the
# same name) and ``image``, the uploaded cloth image repeated on the table.
PATTERN_IMAGE = "image"


def pattern_keys():
    """The keys a table's pattern may have: the game's plugins'
    (``locks.ids``) and the uploaded image."""
    from taflor_server import locks

    return (*locks.ids("clothPatterns"), PATTERN_IMAGE)


def __getattr__(name):
    # ``PATTERNS``, which hosts read (PhaseSix's table docs), follows the bundled
    # plugins: the same tuple as ``pattern_keys()``.
    if name == "PATTERNS":
        return pattern_keys()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _with_games_names(function):
    """Run ``function(table)`` with the lock of the table's game, so that what
    the table stores is checked against that game's names wherever it is read
    (a view, the host API, a broadcast after the commit), not only in a
    socket's message.

    Only a stored name that no bundled plugin has needs the lock: a bundled
    one is valid in every game (``locks.Lock.registry_ids``). So a game without
    installed plugins costs no query, even if ``table`` came without its game."""

    @functools.wraps(function)
    def wrapper(table):
        from taflor_server import locks

        if _stores_unbundled_names(table):
            return locks.for_table(function)(table)
        return function(table)

    return wrapper


def _stores_unbundled_names(table):
    from taflor_server import bundled

    settings = table.settings or {}
    for setting, key, registry, own in (
        ("effect", "kind", "tableEffects", "none"),
        ("pattern", "key", "clothPatterns", PATTERN_IMAGE),
    ):
        stored = settings.get(setting)
        name = stored.get(key) if isinstance(stored, dict) else None
        if isinstance(name, str) and name != own and name not in bundled.ids(registry):
            return True
    return False


# ``color`` None: derived from the background colour on the client.
PATTERN_DEFAULTS = {
    "enabled": False,
    "key": "cloth-patterns:linen",
    "color": None,
    "opacity": 0.3,
    "scale": 1.0,
}
MIN_PATTERN_SCALE = 0.25
MAX_PATTERN_SCALE = 4
# The camera's zoom limits (``Camera.js`` MIN_SCALE, MAX_SCALE).
MIN_VIEW_SCALE = 0.1
MAX_VIEW_SCALE = 6
MAX_VIEW_COORD = 1e6


def _number(field, value, low, high):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProtocolError(_("%(field)s must be a number") % {"field": field})
    if not math.isfinite(value) or not low <= value <= high:
        raise ProtocolError(_("%(field)s is out of range") % {"field": field})
    return value


def _color(field, value):
    if not isinstance(value, str) or not COLOR_RE.fullmatch(value):
        raise ProtocolError(
            _("%(field)s must be a colour like #1a2b3c") % {"field": field}
        )
    return value.lower()


def grid_defaults(table):
    """The table's defaults for new grids, complete and valid."""
    stored = (table.settings or {}).get("grid_defaults")
    defaults = dict(GRID_DEFAULTS)
    if isinstance(stored, dict):
        for key, value in stored.items():
            try:
                defaults[key] = clean_grid_default(key, value)
            except ProtocolError:
                pass
    return defaults


def clean_grid_default(key, value):
    if key == "size":
        return _number("size", value, MIN_GRID_SIZE, MAX_GRID_SIZE)
    if key == "color":
        return _color("color", value)
    if key == "opacity":
        return _number("opacity", value, 0, 1)
    if key == "unit":
        return clean_unit(value)
    if key == "amount":
        return clean_amount(value)
    raise ProtocolError(_("unknown field %(field)s") % {"field": key})


def clean_pattern_value(key, value):
    if key == "enabled":
        if not isinstance(value, bool):
            raise ProtocolError(_("%(field)s must be a boolean") % {"field": "enabled"})
        return value
    if key == "key":
        if value not in pattern_keys():
            raise ProtocolError(_("unknown pattern"))
        return value
    if key == "color":
        return None if value is None else _color("color", value)
    if key == "opacity":
        return round(_number("opacity", value, 0, 1), 2)
    if key == "scale":
        return round(_number("scale", value, MIN_PATTERN_SCALE, MAX_PATTERN_SCALE), 2)
    raise ProtocolError(_("unknown field %(field)s") % {"field": key})


def pattern(table):
    """The cloth's pattern, complete and valid (``PATTERN_DEFAULTS`` fill in)."""
    return {**PATTERN_DEFAULTS, **stored_pattern(table)}


@_with_games_names
def stored_pattern(table):
    """The keys of the cloth's pattern the table set itself, valid ones only;
    ``pattern`` fills in the others."""
    stored = (table.settings or {}).get("pattern")
    result = {}
    if isinstance(stored, dict):
        for key, value in stored.items():
            try:
                result[key] = clean_pattern_value(key, value)
            except ProtocolError:
                pass
    return result


def pattern_unset(table):
    """The settings of ``table`` it never set, as ``"pattern.<key>"`` in the
    order of ``PATTERN_DEFAULTS``: the client may take the skin's default
    pattern for them (its ``defaults.pattern``, SPEC §7.6)."""
    stored = stored_pattern(table)
    return [f"pattern.{key}" for key in PATTERN_DEFAULTS if key not in stored]


def clean_pattern(table, value):
    """A (partial) pattern change merged over the keys the table set: a key
    it never set stays unset (``pattern_unset``)."""
    if not isinstance(value, dict):
        raise ProtocolError(_("pattern must be an object"))
    merged = stored_pattern(table)
    for key, item in value.items():
        merged[key] = clean_pattern_value(key, item)
    return merged


def clean_start_view(value):
    """A start view ``{x, y, scale}``, rounded; ``None`` clears it."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"x", "y", "scale"}:
        raise ProtocolError(_("start_view must be an object with x, y and scale"))
    return {
        "x": round(_number("x", value["x"], -MAX_VIEW_COORD, MAX_VIEW_COORD), 2),
        "y": round(_number("y", value["y"], -MAX_VIEW_COORD, MAX_VIEW_COORD), 2),
        "scale": round(
            _number("scale", value["scale"], MIN_VIEW_SCALE, MAX_VIEW_SCALE), 4
        ),
    }


def start_view(table):
    """The table's start view, or ``None`` if it has none or it is broken."""
    try:
        return clean_start_view(table.start_view)
    except ProtocolError:
        return None


# ---- Animated table effect (B2) -------------------------------------------------
# ``settings["effect"]``: which animated effect plays over the table, on which
# layer and how strongly; see ``static/table/js/TableEffects.js``. The effects
# are the ``tableEffects`` registry's (SPEC §7.6): those the bundled plugins
# declare (``effects-weather``, ``-magic``, ``-water``, ``-wonders`` and
# ``sea-pack``). The core has none of its own, only ``none``.


def effect_kinds():
    """Every effect id the server accepts: ``none`` and the game's plugins'
    (``locks.ids``)."""
    from taflor_server import locks

    return ("none", *locks.ids("tableEffects"))


#: The bundled plugins' ids at server start (``effect_kinds()`` follows
#: ``bundled.using`` in tests and the game's lock); PhaseSix's table docs list them.
EFFECT_KINDS = effect_kinds()


def clean_effect_kind(value):
    """An effect id; ``ProtocolError`` for anything else."""
    if isinstance(value, str) and value in effect_kinds():
        return value
    raise ProtocolError(_("unknown effect"))


EFFECT_LAYERS = ("below", "above")
EFFECT_DEFAULTS = {"kind": "none", "layer": "below", "intensity": 0.6}
MIN_EFFECT_INTENSITY = 0.1


def clean_effect_value(key, value):
    if key == "kind":
        return clean_effect_kind(value)
    if key == "layer":
        if value not in EFFECT_LAYERS:
            raise ProtocolError(_("layer must be below or above"))
        return value
    if key == "intensity":
        return round(_number("intensity", value, MIN_EFFECT_INTENSITY, 1), 2)
    raise ProtocolError(_("unknown field %(field)s") % {"field": key})


@_with_games_names
def table_effect(table):
    """The table's animated effect, complete and valid."""
    stored = (table.settings or {}).get("effect")
    effect = dict(EFFECT_DEFAULTS)
    if isinstance(stored, dict):
        for key, value in stored.items():
            try:
                effect[key] = clean_effect_value(key, value)
            except ProtocolError:
                pass
    return effect


def clean_effect(table, value):
    """The table's effect after the partial ``value``."""
    if not isinstance(value, dict):
        raise ProtocolError(_("effect must be an object"))
    effect = table_effect(table)
    for key, part in value.items():
        effect[key] = clean_effect_value(key, part)
    return effect


# ---- Ghost cursors (GC2) ------------------------------------------------------------
# ``settings["cursors"]``: whether the players' and the GM's mouse pointers are
# shown to everyone at the table (``consumers.TableConsumer.cursor``).
CURSORS_DEFAULT = True


def cursors_enabled(table):
    """Whether the table shares ghost cursors (on unless the GM switched them off)."""
    stored = (table.settings or {}).get("cursors")
    return stored if isinstance(stored, bool) else CURSORS_DEFAULT


# ----------------------------------------------------------------------------------


@_with_games_names
def table_settings(table):
    """The table's settings as the client gets them (``tableSettings``)."""
    from taflor_server.permissions import player_permissions

    return {
        "background_color": table.background_color,
        "cloth_image_url": table.cloth_image.url if table.cloth_image else None,
        "pattern": pattern(table),
        "grid_defaults": grid_defaults(table),
        "start_view": start_view(table),
        "effect": table_effect(table),
        "player_permissions": player_permissions(table),
        "cursors": cursors_enabled(table),
        # What the table never set, which the page's skin may fill in.
        "unset": pattern_unset(table),
    }


def table_ext(table):
    """What plugins keep on the table, per plugin id; broken entries are left out."""
    stored = (table.settings or {}).get(EXT_KEY)
    if not isinstance(stored, dict):
        return {}
    return {
        plugin: value
        for plugin, value in stored.items()
        if isinstance(plugin, str)
        and PLUGIN_ID_RE.fullmatch(plugin)
        and isinstance(value, dict)
    }


def clean_table_patch(table, patch):
    """Validate a ``table.update`` patch ``{name?, settings?}``; returns the
    cleaned values, the settings among them flat. The names are checked
    against the lock of the table's game (``locks.for_table``)."""
    from taflor_server import locks

    return locks.for_table(_clean_table_patch)(table, patch)


def _clean_table_patch(table, patch):
    if not isinstance(patch, dict) or not patch:
        raise ProtocolError(_("patch must be a non-empty object"))
    cleaned = {}
    for field, value in patch.items():
        if field not in TABLE_FIELDS:
            raise ProtocolError(_("unknown field %(field)s") % {"field": field})
        if field == "name":
            if not isinstance(value, str) or not value.strip():
                raise ProtocolError(_("name must not be empty"))
            max_length = table._meta.get_field("name").max_length
            cleaned["name"] = value.strip()[:max_length]
        else:
            cleaned.update(clean_settings_patch(table, value))
    return cleaned


def clean_settings_patch(table, patch):
    """Validate the ``settings`` of a ``table.update`` patch."""
    if not isinstance(patch, dict) or not patch:
        raise ProtocolError(_("settings must be a non-empty object"))
    cleaned = {}
    for field, value in patch.items():
        if field in READ_ONLY_SETTINGS:
            raise ProtocolError(_("%(field)s is read-only") % {"field": field})
        if field not in SETTINGS_FIELDS:
            raise ProtocolError(_("unknown field %(field)s") % {"field": field})
        if field == "background_color":
            cleaned["background_color"] = _color("background_color", value)
        elif field == "pattern":
            cleaned["pattern"] = clean_pattern(table, value)
        elif field == "start_view":
            cleaned["start_view"] = clean_start_view(value)
        elif field == "effect":
            cleaned["effect"] = clean_effect(table, value)
        elif field == "player_permissions":
            cleaned["player_permissions"] = clean_permissions(table, value)
        elif field == "cursors":
            if not isinstance(value, bool):
                raise ProtocolError(
                    _("%(field)s must be a boolean") % {"field": "cursors"}
                )
            cleaned["cursors"] = value
        else:
            if not isinstance(value, dict):
                raise ProtocolError(_("grid_defaults must be an object"))
            merged = grid_defaults(table)
            for key, default in value.items():
                merged[key] = clean_grid_default(key, default)
            cleaned["grid_defaults"] = merged
    return cleaned


def apply_table_patch(table, cleaned):
    """Save cleaned ``table.update`` values."""
    fields = []
    for field in ("name", "background_color", "start_view"):
        if field in cleaned:
            setattr(table, field, cleaned[field])
            fields.append(field)
    stored = {
        key: cleaned[key]
        for key in (
            "grid_defaults",
            "pattern",
            "effect",
            "player_permissions",
            "cursors",
        )
        if key in cleaned
    }
    if stored:
        table.settings = {**(table.settings or {}), **stored}
        fields.append("settings")
    table.save(update_fields=[*fields, "modified_at"])


def broadcast_table(table, reply_to=None):
    """Send the table dict to everyone at the table. ``reply_to``: see
    ``protocol.group_send``."""
    message = {"type": "table.updated", "table": table.as_dict()}
    group_send(table.gm_group, message, reply_to=reply_to)
    group_send(table.players_group, message, reply_to=reply_to)


def enabled_plugins(table):
    """The plugin ids the table's game loads (its plugin lock, SPEC §7.2):
    the lock its socket sent (``locks.using``), else ``locks.resolve``."""
    from taflor_server import locks

    lock = locks.current() or locks.resolve(table.game)
    return frozenset(lock.ids())


def set_ext(table, plugin, value, is_gm, reply_to=None):
    """GM: replace what ``plugin`` keeps on the table (``table.ext``), or
    remove it with ``value`` None, and tell everyone. Returns the saved table.
    ``reply_to`` ``(channel name, request)``: the sender's copy carries the request."""
    if not is_gm:
        raise ProtocolError(_("only the game master may do this"), code=ROLE_DENIED)
    if not isinstance(plugin, str) or not PLUGIN_ID_RE.fullmatch(plugin):
        raise ProtocolError(_("unknown plugin"))
    if value is not None and not isinstance(value, dict):
        raise ProtocolError(_("value must be an object or null"))
    if value is not None:
        size = len(json.dumps(value, separators=(",", ":")).encode())
        if size > MAX_EXT_BYTES:
            raise ProtocolError(_("value is too large"), code=PAYLOAD_TOO_LARGE)
        check_storable(value)
    if plugin not in enabled_plugins(table):
        raise ProtocolError(
            _("the plugin %(plugin)s is not enabled for this game")
            % {"plugin": plugin},
            code=PLUGIN_DISABLED,
        )
    from taflor_server.models import Table

    with transaction.atomic():
        table = Table.objects.select_for_update().get(pk=table.pk)
        settings = dict(table.settings or {})
        ext = table_ext(table)
        if value is None:
            ext.pop(plugin, None)
        else:
            ext[plugin] = value
        settings[EXT_KEY] = ext
        table.settings = settings
        table.save(update_fields=["settings", "modified_at"])
        transaction.on_commit(lambda: broadcast_table(table, reply_to=reply_to))
    return table


# Same defaults as the client's grid.js, but switched off until the GM fits it.
DEFAULT_GRID = {
    "enabled": False,
    "size": 64,
    "offsetX": 0,
    "offsetY": 0,
    "color": "#000000",
    "opacity": 0.4,
    "unit": "m",
    "amount": 1,
}


def default_grid(table):
    """``DEFAULT_GRID`` with the table's defaults for new battlemaps."""
    return {**DEFAULT_GRID, **grid_defaults(table)}
