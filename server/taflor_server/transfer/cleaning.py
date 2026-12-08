"""An archive's tables and objects through the checks a create runs (SPEC §11.4, §7.7).

The importer calls these twice: while it checks the archive, for the problems, and while it
writes, for the cleaned values it stores. Both run under the new game's lock
(``locks.using``), so the names a table may give are the game's plugins'.

- ``clean_object``: the fields as ``protocol.clean_patch`` takes them, ``data.ext`` as
  ``protocol.clean_ext``, then the data of its kind as a create checks it: a note's look, a
  marker's group and style, a path, a measure, a prop's keys, GM info, a die
  (``operations._complete_new``), and a plugin kind's ``dataSchema`` and layer
  (``plugin_kinds.clean_new``). A marker and GM info keep their box rules (``marker_box``,
  ``fixed_box``), GM info stays hidden. Only tokens keep a source. An object of a kind the
  game's lock doesn't load (``<plugin>:<name>`` of a plugin that isn't installed or is off)
  keeps its data as it is: the table shows a fallback for it, as after the plugin's removal.
  Any other kind is refused.
- ``clean_table``: the background colour and start view, and the stored settings
  (``grid_defaults``, ``pattern``, ``effect``, ``player_permissions``, ``cursors``) through
  ``table_settings.clean_settings_patch``. ``ext`` keeps what each plugin keeps on the table,
  bounded as ``set_ext`` bounds it. Other keys are left out.

Not run: the data-key policies (``protocol.apply_data_policies``). A token keeps the keys its
old source mirrored when it loses that source, which no policy covers any more, and the
policies refuse such keys. Its data is still held to the protocol's size and depth.

A ``ProtocolError`` says what is wrong; the importer names the object with it.
"""

import json
import re

from django.utils.translation import gettext as _

from taflor_server import (
    locks,
    operations,
    plugin_kinds,
    props,
    protocol,
    table_settings,
)
from taflor_server.data_policies import EXT
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError

#: The object fields ``clean_patch`` checks.
FIELDS = (*protocol.TRANSFORM_FIELDS, "z", "name", "data", "hidden", "locked", "layer")
#: What ``Table.settings`` stores besides ``ext`` (``table_settings.apply_table_patch``).
STORED_SETTINGS = (
    "grid_defaults",
    "pattern",
    "effect",
    "player_permissions",
    "cursors",
)
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_SOURCELESS = (
    TableObject.KIND_MARKER,
    TableObject.KIND_GMINFO,
    TableObject.KIND_DIE,
)


def clean_object(table, item, *, fitting=True):
    """The object ``item`` of an archive cleaned as a create cleans it: its fields
    (``FIELDS``) with the cleaned ``data``. ``fitting=False``: a plugin kind's own checks
    (layer, ``dataSchema``) are left out, for an object stored ``unfit`` (``kind_recheck``)."""
    kind = item["kind"]
    patch = protocol.clean_patch(table, {name: item[name] for name in FIELDS}, FIELDS)
    data = patch["data"]
    if EXT in data:
        data[EXT] = protocol.clean_ext(data[EXT])
    if item["source"] is not None and kind in _SOURCELESS:
        raise ProtocolError(_("only tokens link a token source"))
    if kind == TableObject.KIND_NOTE:
        patch["data"] = protocol.note_data(data)
    elif kind == TableObject.KIND_PROP:
        if not isinstance(data.get("prop"), str):
            raise ProtocolError(_("unknown prop"))
        # The prop it names stays, offered or not, as on the table it came from.
        patch["data"] = props.prop_data(table, {"prop": data["prop"]}, data)
    elif kind == TableObject.KIND_MEASURE:
        if patch["layer"] != TableObject.LAYER_OBJECTS:
            raise ProtocolError(_("measures lie on the objects layer"))
        patch["data"] = protocol.measure_data({}, data)
    elif kind == TableObject.KIND_PATH:
        patch["data"] = protocol.path_data({}, data)
    elif kind == TableObject.KIND_MARKER:
        patch = _marker(patch, data)
    elif kind == TableObject.KIND_GMINFO:
        operations.check_gminfo_fields(patch)
        patch["hidden"] = True
        patch["data"] = protocol.gminfo_data(None, data)
        patch = protocol.fixed_box(_box(patch), patch, protocol.GMINFO_SIZE)
    elif kind == TableObject.KIND_DIE:
        patch["data"] = protocol.die_data(None, data)
    else:
        spec = protocol.kind_spec(kind)
        if spec is not None:
            if fitting:
                patch = plugin_kinds.clean_new(spec, patch)
        elif not protocol.kind_available(kind) and not _of_a_missing_plugin(kind):
            raise ProtocolError(_("unknown kind"))
    return patch


def _of_a_missing_plugin(kind):
    """Whether ``kind`` names a kind of a plugin the game's lock doesn't load
    (``<plugin>:<name>``): its objects are kept for a fallback (§5.2)."""
    plugin, _colon, name = kind.partition(":")
    return (
        bool(name)
        and protocol.PLUGIN_ID.fullmatch(plugin) is not None
        and plugin not in locks.current().ids()
    )


def _box(patch):
    return {key: patch[key] for key in protocol.TRANSFORM_FIELDS}


def _marker(patch, data):
    """A marker's group and style, and the colour its creator gave it (``#rrggbb`` or
    none), with its box valid for its group."""
    data = dict(data)
    color = data.pop("color", None)
    if color is not None and not (isinstance(color, str) and _COLOR.fullmatch(color)):
        raise ProtocolError(_("color must be a colour like #1a2b3c"))
    cleaned = protocol.marker_data({}, data)
    if color is not None:
        cleaned["color"] = color
    patch["data"] = cleaned
    return protocol.marker_box(_box(patch), patch, cleaned["group"])


def clean_table(table, record):
    """A table record's ``background_color``, ``start_view`` and ``settings``, cleaned as
    ``table.update`` cleans them."""
    settings = record["settings"]
    if not isinstance(settings, dict):
        raise ProtocolError(_("settings must be a non-empty object"))
    patch = {key: settings[key] for key in STORED_SETTINGS if key in settings}
    patch["background_color"] = record["background_color"]
    if record["start_view"] is not None:
        patch["start_view"] = record["start_view"]
    cleaned = table_settings.clean_settings_patch(table, patch)
    stored = {key: cleaned[key] for key in STORED_SETTINGS if key in cleaned}
    if table_settings.EXT_KEY in settings:
        stored[table_settings.EXT_KEY] = _ext(settings[table_settings.EXT_KEY])
    return {
        "background_color": cleaned["background_color"],
        "start_view": cleaned.get("start_view"),
        "settings": stored,
    }


def _ext(value):
    """``Table.settings["ext"]``: ``{plugin id: object}``, each as ``set_ext`` bounds it."""
    if not isinstance(value, dict):
        raise ProtocolError(_("value must be an object or null"))
    for plugin, kept in value.items():
        if not (
            isinstance(plugin, str) and table_settings.PLUGIN_ID_RE.fullmatch(plugin)
        ):
            raise ProtocolError(_("unknown plugin"))
        if not isinstance(kept, dict):
            raise ProtocolError(_("value must be an object or null"))
        size = len(json.dumps(kept, separators=(",", ":")).encode())
        if size > table_settings.MAX_EXT_BYTES:
            raise ProtocolError(_("value is too large"))
    return value
