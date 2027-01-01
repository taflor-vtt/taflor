"""Tables as documents: a table with its settings and objects, its object list
and its objects one by one.

Only the table's game master reads them (``gm_table``), because they show
hidden objects, GM info and every token source. A player or viewer gets a
403, anyone else a 404.

Writes go through the operations of ``taflor_server.api``, so they are checked like the
socket's messages and reach open tables after the commit: writing a table
changes its settings, writing the object list creates an object
(``docs.creators``), writing an object changes it (the ``data`` keys of its
``KindDoc``) and deleting it removes it.

A battlemap's fog of war shows in its summary line and as ``fog`` in its
document; its ``data.fog`` is written like its grid, key by key, and
``reset_fog`` explores it afresh. ``remove_battlemap`` makes a battlemap a
plain image again. Objects in unexplored fog show ``fogged``. GM info is
listed apart from the layers.
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.http import Http404
from django.urls import path

from taflor_server import api, protocol
from taflor_server.host import display_name
from taflor_server.models import Table, TableObject
from taflor_server.permissions import player_permissions
from taflor_server.protocol import ProtocolError
from taflor_server.table_settings import (
    EFFECT_LAYERS,
    clean_table_patch,
    cursors_enabled,
    effect_kinds,
    grid_defaults,
    pattern,
    pattern_keys,
    start_view,
    table_effect,
)

from .core import (
    Doc,
    Entry,
    absolute_url,
    bullet,
    choices,
    document,
    flag,
    gm_table,
    index,
    link_label,
    object_path,
    objects_path,
    operation_errors,
    refuse_unknown,
    table_path,
)
from .creators import (
    LAYERS,
    MAX_NAME,
    create_object,
    creator_help,
    get_table_object,
)
from .host import get_doc_host
from .kinds import (
    FOG_KEYS,
    GRID_KEYS,
    MAX_NOTE_CHARACTERS,
    check_text,
    color_ok,
    kind_doc,
    kind_docs,
    note_growth,
)
from .layout import (
    Layout,
    cell,
    map_fog,
    map_grid,
    object_title,
    px,
    token_source,
)
from .placement import POSITION_HINT, parse_position, place
from .texts import DICE_HELP, TABLE_HOLDS

LAYER_TITLES = {
    TableObject.LAYER_MAP: "Map layer",
    TableObject.LAYER_OBJECTS: "Objects layer",
    TableObject.LAYER_TOKENS: "Tokens layer",
}
OTHER_TITLE = "Other"
# The table document lists at most this many objects; the object list has all.
OVERVIEW_LIMIT = 300
MAX_TABLE_NAME = Table._meta.get_field("name").max_length
TABLE_LIST_FIELDS = {
    "name": f"The new table's name, up to {MAX_TABLE_NAME} characters "
    "(default: the campaign's or plot's name).",
}
OBJECT_FIELDS = {
    "name": f"The object's name, up to {MAX_NAME} characters.",
    "hidden": "true hides it from the players, false reveals it.",
    "locked": "true keeps players and accidental drags from moving it.",
    "layer": f"{choices(LAYERS)}, bottom to top.",
    "position": "Moves the object, keeping its size. " + POSITION_HINT,
    "x": "The top-left corner's x in px (instead of position).",
    "y": "The top-left corner's y in px (instead of position).",
    "width": "The width in px.",
    "height": "The height in px.",
    "rotation": "The rotation in degrees, clockwise around the centre.",
}

_documents = []


def table_fields():
    """The fields a table document's write takes, with their hints."""
    return {
        "name": f"The table's name, up to {MAX_TABLE_NAME} characters.",
        "background_color": "The table's colour, like #1b1d22.",
        "grid_defaults": "The grid new battlemaps get, changed key by key: size (px, "
        "8 to 1000), color (#rrggbb), opacity (0 to 1), unit (m, km, ft or mi) and amount "
        "(the distance of one cell). size is also the cell of the table grid "
        "positions are given in.",
        "pattern": "The cloth pattern, changed key by key: enabled (true/false), key "
        f"({choices(pattern_keys())}), color (#rrggbb, or null to follow the "
        "background), opacity (0 to 1), scale (0.25 to 4).",
        "effect": "The animated effect, changed key by key: kind "
        f"({choices(effect_kinds())}), layer ({choices(EFFECT_LAYERS)} the objects), "
        "intensity (0.1 to 1).",
        "start_view": "Where the table opens: {x, y, scale} (the world px in the "
        "middle of the screen, zoom 0.1 to 6), {col, row, scale} (the centre of "
        "that cell of the table grid) or null to show everything.",
        "cursors": "true shares everyone's mouse pointer at the table, false not.",
    }


def register_document(route, doc_class, name):
    """Serve ``doc_class`` at ``route`` (below ``tables/``) with the route ``name``.

    For documents of a table besides the core's: a host's ``sources.md``
    (``table-sources``, which the table document then links as ``sources``),
    an extension's own. A name registered twice raises.

    Register before the host's urlconf is imported: a urlconf that copies
    ``urlpatterns`` (``*api.docs.urlpatterns``) misses a later one. An app's
    ``ready()`` is the place.
    """
    if not route.startswith("tables/"):
        raise ValueError(f"a table document lies below tables/: {route!r}")
    if any(entry.name == name for entry in urlpatterns):
        raise ValueError(f"the document {name!r} is registered already")
    entry = path(route, doc_class, name=name)
    _documents.append(entry)
    urlpatterns.append(entry)
    return entry


def unregister_document(name):
    """Take back the document ``name`` (for tests and extensions that stop)."""
    for entry in [e for e in _documents if e.name == name]:
        _documents.remove(entry)
        urlpatterns.remove(entry)


def registered(name):
    return any(entry.name == name for entry in _documents)


def table_objects(table):
    return table.tableobject_set.select_related("table").order_by("z", "created_at")


def table_entry(table):
    count = getattr(table, "object_count", None)
    if count is None:
        count = table.tableobject_set.count()
    return Entry(table_path(table), table.name, f"{count} objects")


def tables_index(title, tables, intro=""):
    """A host's list of tables (a campaign's, a plot's): one entry per table
    with its object count, under "Tables"."""
    if hasattr(tables, "annotate"):
        tables = tables.annotate(object_count=Count("tableobject"))
    return index(title, {"Tables": [table_entry(table) for table in tables]}, intro)


def table_name(fields, default):
    """The checked ``name`` of a new table, ``default`` when not given."""
    refuse_unknown(fields, TABLE_LIST_FIELDS)
    name = fields.get("name", default)
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("name: expected a non-empty string")
    name = name.strip()
    if len(name) > MAX_TABLE_NAME:
        raise ValidationError(f"name: at most {MAX_TABLE_NAME} characters")
    return name


def create_table(game, fields, user, default_name):
    """Create a table of ``game`` from a table list's write; the new table's path.

    ``fields`` is what was written (``{"name": ...}``, ``TABLE_LIST_FIELDS``),
    ``default_name`` the name without one. The host's ``table_created`` lays
    out its starting content in the same transaction.

    It checks no role: the host's list (a campaign's, a plot's) checks that
    ``user`` may add a table to ``game`` before it calls this.
    """
    name = table_name(fields, default_name[:MAX_TABLE_NAME])
    with operation_errors():
        table = api.create_table(game, name, user)
    return table_path(table)


def _settings_lines(table):
    lines = [f"* Background colour: {table.background_color}"]
    if table.cloth_image:
        lines.append(f"* Cloth image: {absolute_url(table.cloth_image.url)}")
    cloth = pattern(table)
    if cloth["enabled"]:
        lines.append(
            f"* Cloth pattern: {cloth['key']}, colour {cloth['color'] or 'automatic'}, "
            f"opacity {px(cloth['opacity'])}, scale {px(cloth['scale'])}"
        )
    else:
        lines.append("* Cloth pattern: off")
    effect = table_effect(table)
    if effect["kind"] == "none":
        lines.append("* Animated effect: none")
    else:
        lines.append(
            f"* Animated effect: {effect['kind']}, {effect['layer']} the objects, "
            f"intensity {px(effect['intensity'])}"
        )
    view = start_view(table)
    if view:
        size = grid_defaults(table)["size"]
        lines.append(
            f"* Start view: centre cell {cell(view['x'], size)},"
            f"{cell(view['y'], size)} (x {px(view['x'])}, y {px(view['y'])}), "
            f"zoom {px(view['scale'])}"
        )
    else:
        lines.append("* Start view: none, the table opens showing everything")
    lines.append(f"* Ghost cursors: {'on' if cursors_enabled(table) else 'off'}")
    return lines


class TableDoc(Doc):
    """``/tables/<id>.md``: settings, grid and an overview of the objects."""

    def read(self):
        table = gm_table(self.user, self.table)
        layout = Layout(table, table_objects(table))
        grid = layout.grid
        host = get_doc_host()
        body = [
            "## Settings\n\n" + "\n".join(_settings_lines(table)),
            "## Grid\n\n"
            f"Positions are cells of the table grid: {px(grid['size'])} px cells, "
            f"cell 0,0 at x 0, y 0, counted from an object's top-left corner. "
            f"New battlemaps get a grid of {px(grid['size'])} px = "
            f"{px(grid['amount'])} {grid['unit']}. A battlemap has its own grid; "
            "an object lying on one also shows its cell there.",
        ]
        overview = []
        shown = 0
        gm_infos = [o for o in layout.objects if o.kind == TableObject.KIND_GMINFO]
        groups = [
            (
                title,
                [
                    o
                    for o in layout.objects
                    if o.layer == layer and o.kind != TableObject.KIND_GMINFO
                ],
                "Nothing on this layer.",
            )
            for layer, title in LAYER_TITLES.items()
        ]
        # Pins of GM info in reading order, top to bottom and left to right.
        gm_infos.sort(key=lambda o: (o.y, o.x))
        groups.append(("GM info", gm_infos, "No GM info yet."))
        for title, objects, empty in groups:
            lines = [bullet(layout.entry(o)) for o in objects[: OVERVIEW_LIMIT - shown]]
            shown += len(lines)
            if len(lines) < len(objects):
                lines.append(f"* … {len(objects) - len(lines)} more in the object list")
            overview.append(
                f"### {title} ({len(objects)})\n\n" + ("\n".join(lines) or empty)
            )
        body.append(
            "## Objects\n\nBottom to top: the map layer, the objects layer, the "
            "tokens layer; inside a layer by stacking order. Then the GM info "
            "(headings and texts only the game master sees, pinned to a point), "
            f'top to bottom. A die reads like "{TableObject.KIND_DIE}, d20 showing '
            '17, skin dice-skins:bronze": its type, the value it shows and its '
            "skin, then its place.\n\n" + DICE_HELP + "\n\n" + "\n\n".join(overview)
        )
        values = {
            "editable": True,
            "fields": table_fields(),
            "objects": objects_path(table),
            "sources": f"/tables/{table.pk}/sources.md"
            if registered("table-sources")
            else None,
            "background_color": table.background_color,
            "cloth_image": absolute_url(table.cloth_image.url)
            if table.cloth_image
            else None,
            "pattern": pattern(table),
            "grid_defaults": grid,
            "start_view": start_view(table),
            "effect": table_effect(table),
            "cursors": cursors_enabled(table),
            "player_permissions": player_permissions(table),
        }
        extra = host.table_frontmatter(table, self.ctx)
        # The host's keys (its links) follow "editable" and "fields", as
        # PhaseSix serves them; a key the host names replaces the core's.
        head = {k: values[k] for k in ("editable", "fields") if k not in extra}
        rest = {k: v for k, v in values.items() if k not in extra and k not in head}
        ordered = {**head, **extra, **rest}
        return document(
            "table",
            table.name,
            "\n\n".join(body),
            description=f"Virtual table of the {host.table_owner(table)}, "
            f"{len(layout.objects)} objects.",
            resource=table.get_absolute_url(),
            **ordered,
        )

    def write(self, fields):
        table = gm_table(self.user, self.table)
        writable = table_fields()
        if not isinstance(fields, dict):
            raise ValidationError("'fields' must be an object of field values.")
        refuse_unknown(fields, writable)
        if not fields:
            raise ValidationError(f"Nothing to change; writable: {', '.join(writable)}")
        patch, settings = {}, {}
        for field, value in fields.items():
            if field == "name":
                patch["name"] = table_name({"name": value}, None)
            else:
                settings[field] = value
        cleaned = {}
        for field, value in settings.items():
            if field != "start_view":
                cleaned.update(clean_table_field(table, field, value))
        view = settings.get("start_view")
        if isinstance(view, dict):
            # A cell of the grid this write leaves the table with.
            grid = cleaned.get("grid_defaults") or grid_defaults(table)
            settings["start_view"] = view_from_cell(grid["size"], view)
        if "start_view" in settings:
            clean_table_field(table, "start_view", settings["start_view"])
        if settings:
            patch["settings"] = settings
        with transaction.atomic(), operation_errors():
            api.update_table(table, patch)
        return table_path(table)


def clean_table_field(table, field, value):
    """``table.update``'s cleaning of one setting; the error names the field."""
    try:
        return clean_table_patch(table, {"settings": {field: value}})
    except ProtocolError as error:
        raise ValidationError(f"{field}: {error}") from None


def view_from_cell(size, view):
    """A start view given by ``{col, row, scale}`` (cells of ``size`` px) as ``{x, y, scale}``."""
    if set(view) != {"col", "row", "scale"}:
        return view
    for axis in ("col", "row"):
        value = view[axis]
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValidationError(f"start_view.{axis}: expected a number")
    return {
        "x": (view["col"] + 0.5) * size,
        "y": (view["row"] + 0.5) * size,
        "scale": view["scale"],
    }


class ObjectsIndex(Doc):
    """``/tables/<id>/objects/index.md``: every object; writing creates one."""

    def read(self):
        table = gm_table(self.user, self.table)
        layout = Layout(table, table_objects(table))
        known = {entry.kind for entry in kind_docs()}
        sections = {
            entry.title: [
                layout.entry(o) for o in layout.objects if o.kind == entry.kind
            ]
            for entry in kind_docs()
        }
        others = [layout.entry(o) for o in layout.objects if o.kind not in known]
        if others:
            sections[OTHER_TITLE] = others
        intro = (
            f"Objects of the table [{link_label(table.name)}]({table_path(table)}), "
            f"positions in cells of its {px(layout.grid['size'])} px grid."
        )
        if registered("table-sources"):
            intro += f" Things to add: /tables/{table.pk}/sources.md."
        intro += "\n\n" + creator_help()
        return index(f"Objects of {table.name}", sections, intro)

    def write(self, fields):
        table = gm_table(self.user, self.table)
        obj = create_object(table, self.user, fields)
        return object_path(obj)


class ObjectDoc(Doc):
    """``/tables/<id>/objects/<uuid>.md``: one object with its data."""

    def read(self):
        table = gm_table(self.user, self.table)
        obj = table_objects(table).filter(pk=self.id).first()
        if obj is None:
            raise Http404("No such object on this table.")
        layout = Layout(table, table_objects(table).filter(layer=TableObject.LAYER_MAP))
        on_map = layout.map_cell(obj)
        data = dict(obj.data) if isinstance(obj.data, dict) else {}
        entry = kind_doc(obj.kind)
        body = ""
        if entry is not None and entry.body_key:
            # The text of a note or GM info is the body.
            body = data.pop(entry.body_key, None) or ""
        values = {
            "editable": True,
            "fields": object_fields(obj.kind),
            "table": table_path(table),
            "kind": obj.kind,
            "layer": obj.layer,
            "cell": layout.table_cell(obj),
            "map": {"object": object_path(on_map[0]), "cell": on_map[1]}
            if on_map
            else None,
            "x": obj.x,
            "y": obj.y,
            "width": obj.width,
            "height": obj.height,
            "rotation": obj.rotation,
            "z": obj.z,
            "hidden": obj.hidden,
            "locked": obj.locked,
            "fogged": obj.fogged,
            "grid": map_grid(obj),
            "fog": map_fog(obj),
            "source": token_source(obj, layout.shaper),
            **get_doc_host().object_frontmatter(obj, self.ctx),
            "url": absolute_url(obj.get_url()),
            "controlled_by": sorted(
                display_name(user, obj.table) for user in obj.controlled_by.all()
            ),
            "data": data,
        }
        return document(
            "table object",
            object_title(obj),
            body,
            description=layout.describe(obj),
            resource=table.get_absolute_url(),
            **values,
        )

    def write(self, fields):
        table = gm_table(self.user, self.table)
        obj = get_table_object(table, self.id)
        if not isinstance(fields, dict):
            raise ValidationError("'fields' must be an object of field values.")
        fields = dict(fields)
        writable = object_fields(obj.kind)
        entry = kind_doc(obj.kind)
        actions = entry.actions if entry is not None else {}
        alone = [
            name for name, action in actions.items() if action.alone and name in fields
        ]
        with transaction.atomic():
            if alone:
                refuse_unknown(fields, writable)
                name = alone[0]
                if len(fields) > 1:
                    raise ValidationError(
                        f"{name}: write it alone, then change the converted object"
                    )
                return object_path(obj) + (
                    actions[name].run(table, obj, fields[name], self.user) or ""
                )
            acting = {}
            for name in actions:
                if name in fields:
                    refuse_unknown(fields, writable)
                    acting[name] = fields.pop(name)
            answer = object_path(obj)
            if fields or not acting:
                patch = object_patch(table, obj, fields)
                with operation_errors():
                    obj, carried = api.update_object(
                        table, obj.pk, patch, by=self.user.pk
                    )
                if carried:
                    answer += (
                        f"; the map carried {len(carried)} token(s) along: "
                        + ", ".join(object_path(token) for token in carried)
                    )
            for name, value in acting.items():
                answer += actions[name].run(table, obj, value, self.user) or ""
        return answer

    def delete(self):
        table = gm_table(self.user, self.table)
        obj = get_table_object(table, self.id)
        with transaction.atomic(), operation_errors():
            api.delete_object(table, obj)


def object_fields(kind):
    """The fields an object document's write takes, with its kind's ``data`` keys."""
    entry = kind_doc(kind)
    keys = entry.keys() if entry is not None else {}
    data = "Changes of the object's data, merged key by key: " + "; ".join(
        f"{key}: {hint}" for key, hint in keys.items()
    )
    if entry is not None and entry.body_key:
        data += ". The text is the document's body."
    fields = {**OBJECT_FIELDS, "data": data}
    if entry is None:
        return fields
    for name in entry.fixed:
        del fields[name]
    for name, hint in entry.field_hints.items():
        fields[name] = hint + (POSITION_HINT if name == "position" else "")
    for name, action in entry.actions.items():
        fields[name] = action.hint
    return fields


def object_patch(table, obj, fields):
    """The ``object.update`` patch of an object write, checked against its kind."""
    writable = object_fields(obj.kind)
    refuse_unknown(fields, writable)
    if not fields:
        raise ValidationError(f"Nothing to change; writable: {', '.join(writable)}")
    patch = {}
    if "name" in fields:
        name = fields["name"]
        if not isinstance(name, str):
            raise ValidationError("name: expected a string")
        if len(name.strip()) > MAX_NAME:
            raise ValidationError(f"name: at most {MAX_NAME} characters")
        patch["name"] = name.strip()
    for name in ("hidden", "locked"):
        if name in fields:
            patch[name] = flag(name, fields[name])
    if "layer" in fields:
        if fields["layer"] not in LAYERS:
            raise ValidationError(f"layer: one of {choices(LAYERS)}")
        patch["layer"] = fields["layer"]
    for name in ("x", "y", "width", "height", "rotation"):
        if name in fields:
            value = fields[name]
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValidationError(f"{name}: expected a number")
            patch[name] = value
    if "data" in fields:
        patch["data"] = object_data(obj, fields["data"])
        if obj.kind == TableObject.KIND_NOTE and not {"width", "height"} & set(fields):
            # A longer text grows the box, before a position places it.
            patch.update(note_growth(obj, patch["data"]))
    if "position" in fields:
        if "x" in fields or "y" in fields:
            raise ValidationError("position: give either position or x and y")
        position = parse_position(fields["position"])
        with operation_errors():
            box = place(
                table,
                position,
                patch.get("width", obj.width),
                patch.get("height", obj.height),
            )
        patch["x"], patch["y"] = box["x"], box["y"]
        if isinstance(position, dict) and "on" in position:
            # On a battlemap's cell the object turns with the map.
            patch["rotation"] = box["rotation"]
    return patch


def object_data(obj, data):
    """An object write's ``data``, limited to the keys of the object's kind."""
    entry = kind_doc(obj.kind)
    keys = entry.keys() if entry is not None else {}
    if not isinstance(data, dict):
        raise ValidationError("data: expected an object")
    unknown = sorted(set(data) - set(keys))
    if unknown:
        raise ValidationError(
            f"data: unknown key '{unknown[0]}' for a {obj.kind}; "
            f"writable: {', '.join(keys) or 'none'}"
        )
    if "text" in data:
        limit = (
            protocol.GMINFO_MAX_TEXT
            if obj.kind == TableObject.KIND_GMINFO
            else MAX_NOTE_CHARACTERS
        )
        check_text(obj, data, limit)
    if "color" in data and not color_ok(data["color"]):
        raise ValidationError("data.color: expected a colour like #1a2b3c")
    if entry is not None and entry.check_data is not None:
        data = entry.check_data(obj, data)
    grid = data.get("grid")
    if grid is not None:
        if not isinstance(grid, dict):
            raise ValidationError("data.grid: expected an object")
        unknown = sorted(set(grid) - set(GRID_KEYS))
        if unknown:
            raise ValidationError(
                f"data.grid: unknown key '{unknown[0]}'; keys: {', '.join(GRID_KEYS)}"
            )
        # A grid is changed key by key, like the inspector does.
        data = {**data, "grid": {**(obj.data or {}).get("grid", {}), **grid}}
    fog_patch = data.get("fog")
    if fog_patch is not None:
        if not isinstance(fog_patch, dict):
            raise ValidationError("data.fog: expected an object")
        unknown = sorted(set(fog_patch) - set(FOG_KEYS))
        if unknown:
            raise ValidationError(
                f"data.fog: unknown key '{unknown[0]}'; keys: {', '.join(FOG_KEYS)}"
            )
        # Changed key by key too; protocol.clean_fog checks the values.
        current = (obj.data or {}).get("fog")
        current = current if isinstance(current, dict) else {}
        data = {**data, "fog": {**current, **fog_patch}}
    return data


urlpatterns = [
    path("tables/<int:table>.md", TableDoc, name="table"),
    path("tables/<int:table>/objects/index.md", ObjectsIndex, name="table-objects"),
    path("tables/<int:table>/objects/<uuid:id>.md", ObjectDoc, name="table-object"),
]

# A table list's intro, for a host's campaign or plot list.
TABLE_LIST_INTRO = (
    f" A table holds {TABLE_HOLDS}; its object list says how to add each "
    'kind. Write {"name": ...} here to create a table.'
)
