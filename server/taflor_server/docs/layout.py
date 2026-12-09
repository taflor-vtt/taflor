"""What the positions of a table's objects read as, and the line that sums up one.

Positions are shown in cells of the *table grid*: cells of the table's
``grid_defaults.size`` px (the grid new battlemaps get), with cell 0, 0 at
x 0, y 0, and always in world px as well. An object's cell is the one holding
its top-left corner. An object lying on a battlemap also shows the cell of the
map's own grid (``protocol.battlemap_at``, as the table's token rule finds it).
"""

import math

from taflor_server import fog, protocol
from taflor_server.host import SourceRef
from taflor_server.models import TableObject
from taflor_server.shaping import Shaper
from taflor_server.table_settings import grid_defaults

from .core import Entry, object_path
from .kinds import kind_doc

#: The flags an object's line in the list names when they are set.
FLAGS = ("hidden", "locked", "fogged")


def px(value):
    """A coordinate for reading: at most 2 decimals, no trailing zeros."""
    return f"{round(value, 2):.2f}".rstrip("0").rstrip(".")


def cell(value, size):
    """The grid cell holding coordinate ``value`` (tolerating rounding)."""
    return math.floor(round(value / size, 6))


def object_title(obj):
    if not obj.name and obj.kind == TableObject.KIND_DIE:
        return f"d{protocol.die_sides(obj.data)} die"
    return obj.name or f"Unnamed {obj.kind}"


def token_source(obj, shaper=None):
    """``{provider, kind, id, name}`` of the source a token shows, else ``None``.

    The name is the provider's (``TokenSourceProvider.resolve``); a source
    the provider no longer knows keeps the object's own name. The record
    comes from ``shaper`` (a ``shaping.Shaper`` of the object's table), as
    the table's clients get it: one ``resolve`` per source and list, cached
    until the host syncs or removes the source.
    """
    if not obj.source:
        return None
    try:
        ref = SourceRef.from_dict(obj.source)
    except ValueError:
        return None
    record = (shaper or Shaper(obj.table)).record(ref)
    name = record.name if record is not None else obj.name
    return {**ref.as_dict(), "name": name}


def map_grid(obj):
    """``{size, offset, unit, amount, snap}`` of a battlemap's enabled grid, else ``None``.

    ``snap`` is false only for ``grid.snap: false`` (the client's ``readGrid``).
    """
    size = protocol._grid_size(obj)
    if size is None:
        return None
    grid = obj.data["grid"]
    try:
        unit = protocol.clean_unit(grid.get("unit", "m"))
        amount = protocol.clean_amount(grid.get("amount", 1))
    except protocol.ProtocolError:
        unit, amount = "m", 1
    return {
        "size": size,
        "offset": list(protocol._grid_offsets(obj, size)),
        "unit": unit,
        "amount": amount,
        "snap": grid.get("snap") is not False,
    }


def map_fog(obj):
    """``{enabled, active, style, range, unit, explored}`` of a map's ``data.fog``.

    None without it. ``active``: it hides something (map layer, grid on);
    ``range`` is in the grid's unit (default 6 cells); ``explored`` is the
    explored share of the map in percent, 1 to 99 unless none or all of it.
    """
    data = obj.data if isinstance(obj.data, dict) else {}
    if not isinstance(data.get("fog"), dict):
        return None
    settings = fog.fog_settings(obj)
    grid = data.get("grid") if isinstance(data.get("grid"), dict) else {}
    try:
        unit = protocol.clean_unit(grid.get("unit", "m"))
        amount = protocol.clean_amount(grid.get("amount", 1))
    except protocol.ProtocolError:
        unit, amount = "m", 1
    mask = fog.Mask.of(obj)
    total, explored = mask.cols * mask.rows, mask.bits.bit_count()
    share = explored * 100 / total
    if 0 < explored < total:
        share = min(99, max(1, round(share)))
    return {
        "enabled": settings["enabled"],
        "active": fog.is_active(obj),
        "style": settings["style"],
        "range": settings["range"] or fog.DEFAULT_RANGE_CELLS * amount,
        "unit": unit,
        "explored": round(share),
    }


def fog_line(state):
    """A map's fog for its summary line, e.g. "fog of war on, fog-styles:plain, 9 m, 40 % explored"."""
    if not state["enabled"]:
        return "fog of war off"
    line = "fog of war on"
    if not state["active"]:
        line += " (hiding nothing without the grid)"
    return (
        f"{line}, {state['style']}, {px(state['range'])} {state['unit']}, "
        f"{state['explored']} % explored"
    )


class Layout:
    """The objects of a table with what their positions read as."""

    def __init__(self, table, objects):
        self.table = table
        self.objects = list(objects)
        self.grid = grid_defaults(table)
        # The host's records of the sources, once per source (``token_source``).
        self.shaper = Shaper(table)
        # Topmost first, ties to the newest, as ``protocol._battlemaps`` sorts.
        maps = [o for o in self.objects if o.layer == TableObject.LAYER_MAP]
        maps.sort(key=lambda o: o.created_at, reverse=True)
        maps.sort(key=lambda o: o.z, reverse=True)
        self.maps = maps

    def table_cell(self, obj):
        size = self.grid["size"]
        return [cell(obj.x, size), cell(obj.y, size)]

    def map_cell(self, obj):
        """``(battlemap, [col, row])`` of an object on a battlemap, else ``None``."""
        if obj.layer == TableObject.LAYER_MAP:
            return None
        cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
        battlemap = protocol.battlemap_at(self.maps, cx, cy, exclude=obj.pk)
        if battlemap is None:
            return None
        size = protocol._grid_size(battlemap)
        offset_x, offset_y = protocol._grid_offsets(battlemap, size)
        local_x, local_y = protocol._to_local(battlemap, cx, cy)
        return battlemap, [
            cell(local_x - obj.width / 2 - offset_x, size),
            cell(local_y - obj.height / 2 - offset_y, size),
        ]

    def describe(self, obj):
        """One line: kind, source, what the kind adds, position, grid, flags."""
        parts = [obj.kind]
        source = token_source(obj, self.shaper)
        if source:
            parts.append(f"{source['kind']} {source['name']}")
        col, row = self.table_cell(obj)
        place = (
            f"cell {col},{row} (x {px(obj.x)}, y {px(obj.y)}), "
            f"{px(obj.width)}×{px(obj.height)} px"
        )
        if obj.rotation:
            place += f", turned {px(obj.rotation)}°"
        entry = kind_doc(obj.kind)
        if entry is not None and entry.summary is not None:
            data = obj.data if isinstance(obj.data, dict) else {}
            parts += entry.summary(obj, data)
        parts.append(place)
        on_map = self.map_cell(obj)
        if on_map:
            battlemap, (map_col, map_row) = on_map
            parts.append(
                f"on map {battlemap.name or battlemap.pk} cell {map_col},{map_row}"
            )
        grid = map_grid(obj)
        if grid:
            parts.append(
                f"grid {px(grid['size'])} px = {px(grid['amount'])} {grid['unit']}"
            )
            if not grid["snap"]:
                parts.append("no snap")
        fog_state = map_fog(obj)
        if fog_state:
            parts.append(fog_line(fog_state))
        # GM info is always hidden, and its document doesn't take hidden: saying so
        # would only invite a write to reveal it.
        flags = ("locked", "fogged") if obj.kind == TableObject.KIND_GMINFO else FLAGS
        parts += [flag for flag in flags if getattr(obj, flag)]
        return ", ".join(parts)

    def entry(self, obj):
        return Entry(object_path(obj), object_title(obj), self.describe(obj))
