"""The doc-kind registry (SPEC §9.3 ``doc_kinds``): what the table documents
know about the objects of each kind.

A ``KindDoc`` gives a kind its section in the object list, the ``data`` keys
an object document's write may change (with the hints its ``fields`` show),
the parts it adds to an object's summary line, its extra checks and the
fields that act instead of changing a value (``roll``, ``reset_fog``). The
core registers the core kinds and the bundled plugins' (whose server halves
are the core's); a server extension or a host registers its own with
``register_kind``. An object of an unregistered kind (a plugin that is gone)
is listed under "Other" and takes only the common fields.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError

from taflor_server import api, convert, dice, path_styles, protocol
from taflor_server.models import TableObject
from taflor_server.table_settings import COLOR_RE

from .core import choices, flag, operation_errors

COLOR_HINT = "a colour like #1a2b3c"
# The text a note's or GM info's ``data.text`` may hold.
MAX_NOTE_CHARACTERS = protocol.MAX_DATA_BYTES // 4 - 256


@dataclass(frozen=True)
class Action:
    """A write field of an object document that acts instead of changing a value.

    ``run(table, obj, value, user)`` acts on the object (``value`` is what was
    written) and returns the text the write's answer gets, like "; it rolled
    a 17", or None to do nothing (``"roll": false``). An action ``alone`` must
    be written without other fields (``convert_to``); the others run after the
    write's other fields, in registration order.
    """

    hint: str
    run: Callable
    alone: bool = False


@dataclass(frozen=True)
class KindDoc:
    """What the documents know about the objects of ``kind``.

    ``data_keys``: ``{key: hint}`` of the ``data`` an object write may change,
    or a function returning it (for hints that list a catalogue). ``body_key``:
    the data key shown as the document's body. ``summary(obj, data)``: the
    parts its summary line gets after the kind and source. ``check_data(obj,
    data)``: checks (and may complete) a write's ``data`` after the common
    checks; returns it. ``fixed``: object fields its documents leave out.
    ``field_hints``: hints replacing the common ones. ``actions``: ``{name:
    Action}``.
    """

    kind: str
    title: str
    data_keys: dict | Callable = field(default_factory=dict)
    body_key: str | None = None
    summary: Callable | None = None
    check_data: Callable | None = None
    fixed: tuple = ()
    field_hints: dict = field(default_factory=dict)
    actions: dict = field(default_factory=dict)

    def keys(self):
        return self.data_keys() if callable(self.data_keys) else dict(self.data_keys)


_kinds = {}


def register_kind(entry):
    """Register ``entry`` (a ``KindDoc``); a kind registered twice raises."""
    if entry.kind in _kinds:
        raise ValueError(f"the kind {entry.kind!r} has documents already")
    _kinds[entry.kind] = entry
    return entry


def unregister_kind(kind):
    """Take back ``kind``'s entry (for tests and extensions that stop)."""
    _kinds.pop(kind, None)


def kind_doc(kind):
    """The ``KindDoc`` of ``kind``, or None."""
    return _kinds.get(kind)


def kind_docs():
    """Every registered ``KindDoc``, in registration order."""
    return list(_kinds.values())


# -- the core's kinds ---------------------------------------------------------

GRID_KEYS = (
    "enabled",
    "size",
    "offsetX",
    "offsetY",
    "color",
    "opacity",
    "unit",
    "amount",
    "snap",
)
GRID_HINT = (
    "the battlemap grid, changed key by key: enabled (true/false), size (px), "
    f"offsetX, offsetY (px), color ({COLOR_HINT}), opacity (0 to 1), unit (m, "
    "km, ft or mi), amount (the distance of one cell), snap (true/false, default true: "
    "tokens moved onto the map in play snap to its cells); tokens on the map "
    "keep their cells"
)
FOG_KEYS = ("enabled", "range", "style")
RESET_FOG_HINT = (
    "true explores the battlemap's fog of war afresh: the explored part is "
    "cleared, and only what the player characters' tokens on it see now is "
    "explored again. Map layer only."
)
REMOVE_BATTLEMAP_HINT = (
    "true makes the battlemap a plain image again: it moves to the bottom of the "
    "objects layer and loses its grid, its fog of war and the explored part; the "
    "tokens on it stay where they are."
)
ROLL_HINT = (
    "true rolls the die: the server draws its value (1 to its sides), and open "
    "tables see it tumble. Like a roll on the table, it is no campaign roll and "
    "never explodes."
)
CONVERT_HINTS = {
    TableObject.KIND_NOTE: f'"{TableObject.KIND_GMINFO}" turns the note into GM '
    "info pinned 24 px into it: its name without a trailing (GM) or (SL) is the "
    "heading, the text stays, its look and size go. Write it alone.",
    TableObject.KIND_GMINFO: '"note" turns it into a hidden note whose '
    "top-left corner lies 24 px left of and above the pin, sized for the "
    "text; icon and section go. Write it alone.",
}
DIE_SIDES_TEXT = ", ".join(map(str, protocol.DIE_SIDES))


def fog_hint():
    return (
        "the battlemap's fog of war, changed key by key: enabled (true/false), range "
        "(how far a player character's token reveals, in the grid's unit; default 6 "
        f"cells), style ({choices(protocol.fog_styles())}). While it is on, players see "
        "only what their characters' tokens explored, and what the GM alone controls "
        "stays hidden from them in unexplored fog; it needs the grid"
    )


def image_keys():
    return {
        "grid": GRID_HINT,
        "fog": fog_hint(),
        "effect": "an animated effect over the image: {kind, intensity} or null",
        "imageFrame": "a frame around the image by name, or null",
    }


#: How a note's box grows with its text (``note_growth``).
NOTE_GROWTH = (
    f"a paper note up to {convert.NOTE_HEIGHTS[1]} px high, which the table makes "
    "taller where a longer text needs it, and a label in both directions"
)


def note_fit(data):
    """The box ``(width, height)`` that fits a note with ``data``: a paper note's
    fixed width and the height of its text, a label's box around its text."""
    text = data.get("text") if isinstance(data.get("text"), str) else ""
    if data.get("style") == protocol.NOTE_LABEL:
        size = data.get("size") if data.get("size") in protocol.NOTE_SIZES else None
        return protocol.label_size(text, size)
    return convert.NOTE_WIDTH, convert.note_height(text)


def note_growth(obj, data):
    """The ``width`` and ``height`` a note's box grows to when a write gives it
    the data ``data``: in each direction where its new text needs more room
    than its old one did and more than the box has. A box the game master sized
    by hand keeps its size until the text outgrows it, and it never shrinks."""
    old = obj.data if isinstance(obj.data, dict) else {}
    new = {**old, **data}
    if new.get("text") == old.get("text"):
        return {}
    grown = {}
    for name, before, after in zip(
        ("width", "height"), note_fit(old), note_fit(new), strict=True
    ):
        if after > before and after > getattr(obj, name):
            grown[name] = after
    return grown


def note_keys():
    return {
        "text": f"the note's Markdown text, up to {MAX_NOTE_CHARACTERS} characters; "
        f"a text that needs more room grows the box to fit it ({NOTE_GROWTH}), a "
        "box never shrinks, and a write that gives width or height keeps that size",
        "color": f"a paper's colour, {COLOR_HINT}",
        "style": f"the paper: {choices(protocol.note_styles())}; label is no paper, "
        "only the outlined text, to name what lies on a map or picture (size the box "
        "to the text); a label without font, size or align shows "
        f"{protocol.LABEL_DEFAULTS['font']}, {protocol.LABEL_DEFAULTS['size']} and "
        f"{protocol.LABEL_DEFAULTS['align']}",
        "font": choices(protocol.note_fonts()),
        "size": f"the text size: {choices(protocol.NOTE_SIZES)} (s 14 px to 4xl 112 "
        "px, scaling with the map; 2xl to 4xl are headings for a room or a region)",
        "align": choices(protocol.NOTE_ALIGNS),
        "ink": f"a label's text colour: {choices(protocol.note_inks())} (each is "
        "outlined in the opposite tone)",
    }


def path_keys():
    return {
        "nodes": "2 to 200 nodes {x, y, in, out, type} in px from the box's "
        "top-left corner; in/out are [dx, dy] handles or null, type smooth or corner",
        "closed": "true joins the last node to the first",
        "style": choices(path_styles.path_styles()),
        "color": COLOR_HINT,
        "width": "the line width in px, 1 to 80",
        "spacing": "the stamp spacing, 0.25 to 4",
        "opacity": "0.1 to 1",
        "start": f"the start marker: {choices(path_styles.path_markers())}",
        "end": f"the end marker: {choices(path_styles.path_markers())}",
        "label": f"a text along the path, up to {protocol.PATH_MAX_LABEL} characters",
        "label_side": choices(protocol.PATH_LABEL_SIDES),
        "motion": choices(path_styles.path_motions()),
        "motion_speed": "0.25 to 4",
    }


def die_keys():
    return {
        "sides": f"the number of sides: {DIE_SIDES_TEXT}; a die with fewer "
        "sides keeps its value if it can show it, else it shows its new highest",
        "value": "the value it shows, a whole number from 1 to its sides; open "
        'tables turn it to that face (write "roll": true for a random one)',
        "skin": f"its dice skin: {choices(dice.SKINS)}",
    }


def die_sides(name, value):
    """``value`` if a die can have that many sides (``protocol.die_data``)."""
    try:
        return protocol.die_data(None, {"sides": value})["sides"]
    except protocol.ProtocolError:
        raise ValidationError(
            f"{name}: a whole number, one of {DIE_SIDES_TEXT}"
        ) from None


def die_value(name, value, sides):
    """``value`` if a die of ``sides`` can show it (``protocol.die_value``)."""
    try:
        return protocol.die_value(value, sides)
    except protocol.ProtocolError:
        raise ValidationError(
            f"{name}: a whole number from 1 to {sides} for a d{sides}"
        ) from None


def _check_die(obj, data):
    sides = protocol.die_sides(obj.data)
    if "sides" in data:
        sides = die_sides("data.sides", data["sides"])
    if "value" in data:
        die_value("data.value", data["value"], sides)
    if "skin" in data and data["skin"] not in dice.SKINS:
        raise ValidationError(f"data.skin: one of {choices(dice.SKINS)}")
    return data


def _check_gminfo(obj, data):
    if "icon" in data and data["icon"] not in protocol.GMINFO_ICONS:
        raise ValidationError(f"data.icon: one of {choices(protocol.GMINFO_ICONS)}")
    return data


def _check_token(obj, data):
    if "shape" in data and data["shape"] not in ("round", "square"):
        raise ValidationError("data.shape: round or square")
    frame = data.get("frame")
    if frame is not None:
        known = token_frames(obj.table.game)
        if frame not in known:
            raise ValidationError(
                f"data.frame: unknown frame {frame!r}; one of {choices(known)}, or "
                "null for the frame its player or the game master chose"
            )
    return data


def token_frames(game):
    """The frames a token of ``game`` may have: the core's plain ring, then
    those of the game's plugins (``protocol.clean_token_frame``)."""
    from taflor_server import locks
    from taflor_server.preferences import DEFAULT_TOKEN_FRAME

    with locks.using_game(game):
        return [DEFAULT_TOKEN_FRAME, *locks.ids("tokenFrames")]


def _summary_die(obj, data):
    return [
        f"d{protocol.die_sides(data)} showing {data.get('value')}, skin {data.get('skin')}"
    ]


def _summary_gminfo(obj, data):
    parts = ["section"] if data.get("section") else []
    return [*parts, f"icon {data.get('icon', 'info')}"]


def _roll(table, obj, value, user):
    if not flag("roll", value):
        return None
    with operation_errors():
        obj = api.change_die(table, obj.pk, roll=True, by=user.pk)
    return f"; it rolled a {obj.data['value']}"


def _reset_fog(table, obj, value, user):
    if not flag("reset_fog", value):
        return None
    with operation_errors():
        api.reset_fog(table, obj)
    return "; its fog of war is explored afresh"


def _remove_battlemap(table, obj, value, user):
    if not flag("remove_battlemap", value):
        return None
    with operation_errors():
        api.remove_battlemap(table, obj)
    return "; it is a plain image now"


def _convert(table, obj, value, user):
    target = convert.TARGETS[obj.kind]
    if value != target:
        raise ValidationError(f'convert_to: "{target}" for a {obj.kind}')
    with operation_errors():
        convert.convert_objects(table, [obj.pk], target)
    what = "GM info" if target == TableObject.KIND_GMINFO else "a hidden note"
    return f"; it is {what} now"


IMAGE_ACTIONS = {
    "reset_fog": Action(RESET_FOG_HINT, _reset_fog),
    "remove_battlemap": Action(REMOVE_BATTLEMAP_HINT, _remove_battlemap),
}
PLAYBACK = {"playback": "{playing, loop, volume, position}: the shared playback"}

CORE_KINDS = (
    KindDoc(TableObject.KIND_MAP, "Maps", image_keys, actions=IMAGE_ACTIONS),
    KindDoc(TableObject.KIND_IMAGE, "Images", image_keys, actions=IMAGE_ACTIONS),
    KindDoc(
        TableObject.KIND_TOKEN,
        "Tokens",
        {
            "border": f"{{color ({COLOR_HINT}), width, style: solid, double, dashed or glow}}",
            "shape": "round or square",
            "frame": "a frame around the token by name, or null for the frame its "
            "player or the game master chose; an unknown name is refused with the "
            "names the game knows",
        },
        check_data=_check_token,
    ),
    KindDoc(
        TableObject.KIND_PROP,
        "Props",
        {
            "prop": "the prop's identifier (see sources.md)",
            "light": "true/false: whether its light shines",
        },
    ),
    KindDoc(
        TableObject.KIND_NOTE,
        "Notes",
        note_keys,
        body_key="text",
        actions={
            "convert_to": Action(
                CONVERT_HINTS[TableObject.KIND_NOTE], _convert, alone=True
            )
        },
    ),
    KindDoc(TableObject.KIND_PATH, "Paths", path_keys),
    KindDoc(TableObject.KIND_AUDIO, "Audio", PLAYBACK),
    KindDoc(TableObject.KIND_VIDEO, "Video", PLAYBACK),
    KindDoc(
        TableObject.KIND_MEASURE,
        "Measures",
        {
            "shape": choices(protocol.MEASURE_SHAPES),
            "color": COLOR_HINT,
            "angle": "a cone's width in degrees, 1 to 180",
        },
    ),
    KindDoc(TableObject.KIND_MARKER, "Markers"),
    KindDoc(
        TableObject.KIND_GMINFO,
        "GM info",
        {
            "text": "the Markdown text the game master reads when opening it, up to "
            f"{protocol.GMINFO_MAX_TEXT} characters",
            "icon": f"its sigil: {choices(protocol.GMINFO_ICONS)}",
            "section": "true makes it the heading of a part of the table (a chapter, "
            "a map) that stays readable zoomed out",
        },
        body_key="text",
        summary=_summary_gminfo,
        check_data=_check_gminfo,
        # Always hidden, never resized: its centre is the point it is pinned to.
        fixed=("hidden", "layer", "width", "height", "rotation"),
        field_hints={
            "position": "Moves the pin. Like every object, its box's top-left corner "
            f"goes to the position; the pin marks the centre of its {protocol.GMINFO_SIZE} "
            "px box. "
        },
        actions={
            "convert_to": Action(
                CONVERT_HINTS[TableObject.KIND_GMINFO], _convert, alone=True
            )
        },
    ),
    KindDoc(
        TableObject.KIND_DIE,
        "Dice",
        die_keys,
        summary=_summary_die,
        check_data=_check_die,
        actions={"roll": Action(ROLL_HINT, _roll)},
    ),
)

for _entry in CORE_KINDS:
    register_kind(_entry)


def check_text(obj, data, limit):
    if not isinstance(data["text"], str):
        raise ValidationError("data.text: expected a string")
    if len(data["text"]) > limit:
        raise ValidationError(f"data.text: at most {limit} characters")


def color_ok(value):
    return isinstance(value, str) and COLOR_RE.fullmatch(value)
