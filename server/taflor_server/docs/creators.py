"""Creating table objects through the object list: one creator per ``kind``.

Writing ``/tables/<id>/objects/index.md`` creates an object. The ``kind``
field picks a creator; the object list's intro shows each creator with its
fields, so a creator documents itself. The core registers the creators below;
a host or a server extension adds its own with ``register_creator`` (a token
from the host's sources, a host's plot item), named by any ``kind`` it likes.

Every kind takes the ``COMMON_FIELDS``. ``create_object`` checks them, asks
the creator for the object's size at the parsed position, turns ``position``
into a box (``docs.placement``) and hands the creator its own fields and the
``values`` every object gets: the box plus ``name``, ``hidden``, ``locked``
and ``layer``. The creator makes the object through the operations (the
socket's cleaning, broadcast to open tables after the commit, ``api``) as its last
step and returns it. ``ProtocolError`` and ``UploadError`` become a
``ValidationError`` (``operation_errors``), so creators just call the
operations.

Positions here are top-left corners, like everything the documents show and
the database stores. ``api.create_object`` takes the top-left corner
for notes, maps, measures and paths, but the *centre* for tokens, props, GM
info and dice: their creators pass ``centred(values)``, with ``width`` and
``height``, so the operation keeps the placed box.
"""

import math

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404

from taflor_server import api, convert, dice, path_styles, props, protocol
from taflor_server.models import TableObject
from taflor_server.protocol import MAX_COORDINATE, ProtocolError
from taflor_server.table_settings import grid_defaults

from .core import choices, inline, operation_errors
from .kinds import MAX_NOTE_CHARACTERS, color_ok, die_sides, die_value, note_keys
from .placement import POSITION_HINT, parse_position, place, spot
from .texts import DICE_RULE, DIE_BASICS, DIE_SET_AND_ROLL, DIE_SIDES_TEXT

LAYERS = tuple(layer for layer, _label in TableObject.LAYER_CHOICES)
MAX_NAME = TableObject._meta.get_field("name").max_length
COMMON_FIELDS = {
    "kind": "What to create; one of the kinds below.",
    "name": f"The object's name, up to {MAX_NAME} characters (optional).",
    "position": POSITION_HINT,
    "hidden": "true hides the object from the players until the game master "
    "reveals it (default false).",
    "locked": "true keeps players and accidental drags from moving it (default false).",
    "layer": "map, objects or tokens, bottom to top (default: the kind's layer).",
}

_creators = {}


class Creator:
    """Creates the table objects of one ``kind``.

    ``fields`` are the creator's own ``{name: hint}`` besides the
    ``COMMON_FIELDS``; ``required`` names those that must be given.
    """

    kind = None
    description = ""
    fields = {}
    required = ()
    layer = TableObject.LAYER_OBJECTS

    def size(self, table, fields, position):
        """``(width, height)`` in px of the new object, before it is placed.

        ``position`` is the parsed position (``docs.placement``), so tokens
        and props can take the grid of the map there (``placement.grid_under``,
        ``placement.spot``) like the table's drop does.
        """
        raise NotImplementedError

    def intro(self):
        """What the object list's intro says about this kind."""
        return self.description

    def create(self, table, user, fields, values):
        """Create, save and broadcast the object; return it.

        ``fields`` are the creator's own fields as given, ``values`` the box
        (``x, y, width, height, rotation``) and the common ``name``,
        ``hidden``, ``locked`` and ``layer``. Make the object with one
        operation, as the last step.
        """
        raise NotImplementedError


def register_creator(creator_class, *, replace=False):
    """Register a ``Creator`` subclass under its ``kind``; usable as a decorator.

    A kind registered twice raises, unless ``replace`` says the new creator
    takes the old one's place on purpose (a host's image creator with more
    fields).
    """
    if creator_class.kind in _creators and not replace:
        raise ValueError(f"the kind {creator_class.kind!r} has a creator already")
    _creators[creator_class.kind] = creator_class()
    return creator_class


def unregister_creator(kind):
    """Take back the creator of ``kind`` (for tests and extensions that stop)."""
    _creators.pop(kind, None)


def creator(kind):
    """The creator of ``kind``, or None."""
    return _creators.get(kind) if isinstance(kind, str) else None


def creators():
    """The registered creators, in registration order."""
    return list(_creators.values())


def centred(values):
    """``values`` with ``x``/``y`` moved from the box's top-left corner to its centre."""
    return {
        **values,
        "x": values["x"] + values["width"] / 2,
        "y": values["y"] + values["height"] / 2,
    }


def get_table_object(table, object_id):
    """The object ``object_id`` of ``table`` (hidden ones included); 404 when unknown."""
    try:
        return api.get_object(table, object_id)
    except ProtocolError:
        raise Http404("No such object on this table.") from None


def common_values(fields, creator):
    """The checked ``name``, ``hidden``, ``locked`` and ``layer`` of a new object."""
    name = fields.get("name", "")
    if not isinstance(name, str):
        raise ValidationError("name: expected a string")
    if len(name.strip()) > MAX_NAME:
        raise ValidationError(f"name: at most {MAX_NAME} characters")
    values = {"name": name.strip()}
    for flag in ("hidden", "locked"):
        value = fields.get(flag, False)
        if not isinstance(value, bool):
            raise ValidationError(f"{flag}: expected true or false")
        values[flag] = value
    layer = fields.get("layer", creator.layer)
    if layer not in LAYERS:
        raise ValidationError(f"layer: one of {', '.join(LAYERS)}")
    values["layer"] = layer
    return values


def own_fields(fields, creator):
    """The creator's own fields of ``fields``, checked for unknown and missing ones."""
    kind = creator.kind
    own = {name: value for name, value in fields.items() if name not in COMMON_FIELDS}
    unknown = sorted(set(own) - set(creator.fields))
    if unknown:
        writable = [*COMMON_FIELDS, *creator.fields]
        raise ValidationError(
            f"unknown field '{unknown[0]}' for a {kind}; writable: {', '.join(writable)}"
        )
    missing = [name for name in creator.required if name not in own]
    if missing:
        raise ValidationError(f"{missing[0]}: required for a {kind}")
    return own


def create_object(table, user, fields):
    """Create an object on ``table`` from the written ``fields``; return it."""
    if not _creators:
        raise ValidationError("No kind of object can be created here yet.")
    if not isinstance(fields, dict):
        raise ValidationError("'fields' must be an object of field values.")
    found = creator(fields.get("kind"))
    if found is None:
        raise ValidationError(f"kind: one of {', '.join(sorted(_creators))}")
    own = own_fields(fields, found)
    values = common_values(fields, found)
    position = parse_position(fields.get("position"))
    with transaction.atomic(), operation_errors():
        width, height = found.size(table, own, position)
        values.update(place(table, position, width, height))
        return found.create(table, user, own, values)


def creator_help():
    """The object list's intro: the common fields and every creator's own."""
    if not _creators:
        return "No kind of object can be created here yet."
    common = "\n".join(f"* `{name}`: {hint}" for name, hint in COMMON_FIELDS.items())
    parts = [
        "Write to this list to create an object. Every kind takes:\n\n" + common,
    ]
    for found in creators():
        lines = [f"### {found.kind}", found.intro().strip()]
        own = [
            f"* `{name}`{' (required)' if name in found.required else ''}: {hint}"
            for name, hint in found.fields.items()
        ]
        lines.append("\n".join(own) or "No fields of its own.")
        parts.append("\n\n".join(line for line in lines if line))
    return "\n\n".join(parts)


# -- the core's creators ------------------------------------------------------


def _choice(fields, name, values):
    value = fields[name]
    if value not in values:
        raise ValidationError(f"{name}: one of {choices(values)}")
    return value


def _color(fields):
    if not color_ok(fields["color"]):
        raise ValidationError("color: expected a colour like #1a2b3c")
    return fields["color"]


def _text(fields, limit):
    text = fields.get("text", "")
    if not isinstance(text, str):
        raise ValidationError("text: expected a string")
    if len(text) > limit:
        raise ValidationError(f"text: at most {limit} characters")
    return text.strip()


class NoteCreator(Creator):
    kind = TableObject.KIND_NOTE
    description = (
        "A note with a Markdown text, sized to fit it. Its look is optional; "
        "without one it is a sticky note."
    )

    @property
    def fields(self):
        hints = note_keys()
        return {
            "text": f"The Markdown text, up to {MAX_NOTE_CHARACTERS} characters.",
            "style": "The paper: " + hints["style"].removeprefix("the paper: ") + ".",
            "color": "The paper's colour, like #1a2b3c (default: the paper's).",
            "font": f"The font: {hints['font']}.",
            "size": f"The text size: {choices(protocol.NOTE_SIZES)} (default m).",
            "align": f"The alignment: {hints['align']}.",
            "ink": f"A label's text colour: {choices(protocol.note_inks())}.",
        }

    def size(self, table, fields, position):
        text = _text(fields, MAX_NOTE_CHARACTERS)
        if fields.get("style") == protocol.NOTE_LABEL:
            size = (
                _choice(fields, "size", protocol.NOTE_SIZES)
                if "size" in fields
                else None
            )
            return protocol.label_size(text, size)
        return convert.NOTE_WIDTH, convert.note_height(text)

    def create(self, table, user, fields, values):
        data = {"text": _text(fields, MAX_NOTE_CHARACTERS)}
        for name, options in (
            ("style", protocol.note_styles()),
            ("font", protocol.note_fonts()),
            ("size", protocol.NOTE_SIZES),
            ("align", protocol.NOTE_ALIGNS),
            ("ink", protocol.note_inks()),
        ):
            if name in fields:
                data[name] = _choice(fields, name, options)
        if "color" in fields:
            data["color"] = _color(fields)
        return api.create_object(table, user, self.kind, {**values, "data": data})


class GmInfoCreator(Creator):
    kind = TableObject.KIND_GMINFO
    description = (
        "GM info: text only the game master sees, such as secrets, background, "
        "scene notes or reminders, as a pin with its name as the heading; a "
        "click opens its text. Leave out hidden: it is always hidden from the "
        "players, and its document doesn't take hidden either. It lies on the "
        "objects layer and marks the centre of its box."
    )
    fields = {
        "text": f"The Markdown text, up to {protocol.GMINFO_MAX_TEXT} characters.",
        "icon": f"Its sigil: {choices(protocol.GMINFO_ICONS)} (default info).",
        "section": "true makes it the heading of a part of the table, such as a "
        "chapter or a map, that stays readable zoomed out (default false).",
    }

    def size(self, table, fields, position):
        return protocol.GMINFO_SIZE, protocol.GMINFO_SIZE

    def create(self, table, user, fields, values):
        data = {"text": _text(fields, protocol.GMINFO_MAX_TEXT)}
        if "icon" in fields:
            data["icon"] = _choice(fields, "icon", protocol.GMINFO_ICONS)
        if "section" in fields:
            if not isinstance(fields["section"], bool):
                raise ValidationError("section: expected true or false")
            data["section"] = fields["section"]
        # The operation takes the anchor (the box's centre), like for tokens.
        return api.create_object(
            table, user, self.kind, {**centred(values), "data": data}
        )


def _coordinate(name, value):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationError(f"{name}: expected a number")
    if not math.isfinite(value) or abs(value) > MAX_COORDINATE:
        raise ValidationError(
            f"{name}: must be from {-MAX_COORDINATE} to {MAX_COORDINATE}"
        )
    return float(value)


def auto_handles(points, index, closed):
    """The ``in``/``out`` handles the client's pen tool gives a smooth node.

    The tangent runs from the previous to the next node, a third of the way
    to each (``autoHandles`` in the paths plugin's ``pathGeometry.js``).
    """
    count = len(points)
    x, y = points[index]
    prev = points[index - 1] if index > 0 or (closed and count > 2) else None
    after = (
        points[(index + 1) % count]
        if index < count - 1 or (closed and count > 2)
        else None
    )
    start, end = prev or (x, y), after or (x, y)
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy) or 1
    dx, dy = dx / length, dy / length

    def reach(other):
        return math.hypot(other[0] - x, other[1] - y) / 3 if other else 0

    back, ahead = reach(prev), reach(after)
    return (
        [-dx * back, -dy * back] if back else None,
        [dx * ahead, dy * ahead] if ahead else None,
    )


class PathCreator(Creator):
    kind = TableObject.KIND_PATH
    description = (
        "A line or curve: a route, a river, a connection. Give its shape as "
        "nodes; position places the top-left corner of the box around them."
    )
    required = ("nodes",)

    @property
    def fields(self):
        styles = path_styles.path_styles()
        markers = path_styles.path_markers()
        default_style = protocol.PATH_DEFAULTS["style"]
        return {
            "nodes": f"{protocol.PATH_MIN_NODES} to {protocol.PATH_MAX_NODES} points, "
            'each {"col": c, "row": r} (cells of the table grid, fractions allowed) '
            'or {"x": px, "y": px}; only their distances count, so [{"col": 0, '
            '"row": 0}, {"col": 4, "row": 2}] is a line 4 cells right and 2 down.',
            "smooth": "true curves the line through the nodes (like the pen tool), "
            "false (default) draws straight segments.",
            "closed": "true joins the last node to the first (default false).",
            "style": f"{choices(styles)} (default {default_style}).",
            "color": "A colour like #1a2b3c (default: the style's).",
            "width": "The line width in px, 1 to 80 (default: the style's).",
            "start": f"The start marker: {choices(markers)} (default none).",
            "end": f"The end marker: {choices(markers)} (default none).",
            "label": f"A text along the path, up to {protocol.PATH_MAX_LABEL} characters.",
            "label_side": f"{choices(protocol.PATH_LABEL_SIDES)} (default above).",
        }

    def points(self, table, fields):
        """The nodes as ``(x, y)`` px, before they are moved into the box."""
        nodes = fields["nodes"]
        if not isinstance(nodes, list) or not (
            protocol.PATH_MIN_NODES <= len(nodes) <= protocol.PATH_MAX_NODES
        ):
            raise ValidationError(
                f"nodes: a list of {protocol.PATH_MIN_NODES} to "
                f"{protocol.PATH_MAX_NODES} points"
            )
        size = grid_defaults(table)["size"]
        points = []
        for number, node in enumerate(nodes):
            name = f"nodes[{number}]"
            if isinstance(node, dict) and set(node) == {"col", "row"}:
                point = (
                    _coordinate(f"{name}.col", node["col"]) * size,
                    _coordinate(f"{name}.row", node["row"]) * size,
                )
            elif isinstance(node, dict) and set(node) == {"x", "y"}:
                point = (
                    _coordinate(f"{name}.x", node["x"]),
                    _coordinate(f"{name}.y", node["y"]),
                )
            else:
                raise ValidationError(
                    f'{name}: expected {{"col": c, "row": r}} or {{"x": px, "y": px}}'
                )
            points.append(point)
        return points

    def flag(self, fields, name):
        value = fields.get(name, False)
        if not isinstance(value, bool):
            raise ValidationError(f"{name}: expected true or false")
        return value

    def shape(self, table, fields):
        """``(nodes, width, height)``: the nodes in px from the box's corner."""
        points = self.points(table, fields)
        closed = self.flag(fields, "closed")
        smooth = self.flag(fields, "smooth")
        nodes = []
        for index, (x, y) in enumerate(points):
            handles = auto_handles(points, index, closed) if smooth else (None, None)
            nodes.append((x, y, *handles))
        xs, ys = [], []
        for x, y, handle_in, handle_out in nodes:
            xs.append(x)
            ys.append(y)
            for handle in (handle_in, handle_out):
                if handle:
                    xs.append(x + handle[0])
                    ys.append(y + handle[1])
        left, top = min(xs), min(ys)
        local = [
            {
                "x": round(x - left, 2),
                "y": round(y - top, 2),
                "in": [round(v, 2) for v in handle_in] if handle_in else None,
                "out": [round(v, 2) for v in handle_out] if handle_out else None,
                "type": "smooth" if smooth else "corner",
            }
            for x, y, handle_in, handle_out in nodes
        ]
        return local, max(max(xs) - left, 1), max(max(ys) - top, 1)

    def size(self, table, fields, position):
        _nodes, width, height = self.shape(table, fields)
        return width, height

    def create(self, table, user, fields, values):
        nodes, _width, _height = self.shape(table, fields)
        data = {"nodes": nodes, "closed": self.flag(fields, "closed")}
        for name, options in (
            ("style", path_styles.path_styles()),
            ("start", path_styles.path_markers()),
            ("end", path_styles.path_markers()),
            ("label_side", protocol.PATH_LABEL_SIDES),
        ):
            if name in fields:
                data[name] = _choice(fields, name, options)
        if "color" in fields:
            data["color"] = _color(fields)
        if "width" in fields:
            data["width"] = fields["width"]
        if "label" in fields:
            if not isinstance(fields["label"], str):
                raise ValidationError("label: expected a string")
            if len(fields["label"]) > protocol.PATH_MAX_LABEL:
                raise ValidationError(
                    f"label: at most {protocol.PATH_MAX_LABEL} characters"
                )
            data["label"] = fields["label"]
        return api.create_object(table, user, self.kind, {**values, "data": data})


class DieCreator(Creator):
    kind = TableObject.KIND_DIE
    description = (
        f"{DIE_BASICS} It is a square of {protocol.DIE_SIZE} px whose top-left "
        f"corner goes to position. {DIE_SET_AND_ROLL} {DICE_RULE}"
    )

    @property
    def fields(self):
        return {
            "sides": f"The number of sides: {DIE_SIDES_TEXT} (default "
            f"{protocol.DIE_DEFAULT_SIDES}).",
            "value": "The value it shows, a whole number from 1 to its sides "
            "(default: its highest).",
            "skin": f"Its dice skin (default: your own dice skin): {choices(dice.SKINS)}.",
        }

    def size(self, table, fields, position):
        return protocol.DIE_SIZE, protocol.DIE_SIZE

    def create(self, table, user, fields, values):
        data = {}
        sides = protocol.DIE_DEFAULT_SIDES
        if "sides" in fields:
            sides = data["sides"] = die_sides("sides", fields["sides"])
        if "value" in fields:
            data["value"] = die_value("value", fields["value"], sides)
        if "skin" in fields:
            data["skin"] = _choice(fields, "skin", dice.SKINS)
        return api.create_object(
            table, user, self.kind, {**centred(values), "data": data}
        )


def table_props(table):
    """The props ``table`` offers, as the prop creator accepts them: a list of
    ``{"identifier", "name"}`` in library order, each name in the active
    language and on one line (``core.inline``: imported props are named after
    their source's titles). They are the active props the host lets the table
    have (``TableHost.table_props``), so a host's document can list what a
    writer may give as ``prop``.

    It checks no role: a host calls it for the table's game master, after
    ``gm_table``."""
    return [
        {"identifier": prop.identifier, "name": inline(prop.name)}
        for prop in props.offered(table)
    ]


class PropCreator(Creator):
    kind = TableObject.KIND_PROP
    description = (
        "A 3D object of the prop library, named after it. On a battlemap it "
        f"has its real size in the map's grid, else {props.DEFAULT_SIZE} px. Like "
        'tokens, it lands on a map only with {"on": ...}.'
    )
    fields = {
        "prop": "The prop's identifier as the table's library lists it, such as "
        '"lantern".',
        "light": "false switches off the light of a prop that gives light "
        "(default true).",
    }
    required = ("prop",)

    def prop(self, table, fields):
        try:
            return props.available_prop(table, fields["prop"])
        except ProtocolError:
            raise ValidationError(
                f"prop: no prop {fields['prop']!r} in this table's library"
            ) from None

    def size(self, table, fields, position):
        prop = self.prop(table, fields)
        at = spot(table, position)
        side = props.DEFAULT_SIZE if at is None else props.box_size(table, prop, *at)
        return side, side

    def create(self, table, user, fields, values):
        prop = self.prop(table, fields)
        data = {"prop": prop.identifier}
        if "light" in fields:
            if not isinstance(fields["light"], bool):
                raise ValidationError("light: expected true or false")
            data["light"] = fields["light"]
        patch = {**centred(values), "data": data}
        if not patch["name"]:
            # The prop's name.
            del patch["name"]
        return api.create_object(table, user, TableObject.KIND_PROP, patch)


for _creator in (NoteCreator, GmInfoCreator, PathCreator, DieCreator, PropCreator):
    register_creator(_creator)
