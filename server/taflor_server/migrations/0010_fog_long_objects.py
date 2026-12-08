"""Objects that reach into unexplored fog go into it (M3-15, SPEC §6.7).

Until now the fog hid an object only when its centre lay in unexplored fog. Since 0.11 every
kind but tokens and dice is in the fog when any part of its box is (``fog.FogMaps.box_fogged``).
The server works the flag out again whenever something in an area changes, but an object that
nothing touches would keep the old flag and keep showing players the hidden part. This
migration sets ``fogged`` once for every object that the new rule puts into the fog.

The new rule only adds to the old one: an object whose centre is in the fog has part of its box
there. So this migration only sets ``fogged`` and never clears it. It leaves out what the fog
never hides or what the rule didn't change: map-layer objects, GM info, tokens, dice, objects
with controllers, and objects linked to a token source. Whether a source has owners is the
host's to say, which a migration can't ask. Only tokens link a source (creates and imports
refuse one on any other kind), and the rule for tokens didn't change.

It goes table by table, only through tables with a battlemap whose fog is on, and reads the
objects in chunks, so memory stays bounded however large the game is. The geometry below is
this migration's own copy of ``fog.py`` and ``protocol.py`` as they were when it was written,
working on the historical models, with one fix from 0013: the corners of a box are taken in
order around it. A test checks that it agrees with ``fog.refresh_fogged``.
The reverse does nothing: the server sets the flags again as tables change.
"""

import math
import struct
import zlib

from django.db import migrations
from django.db.models import Exists, OuterRef

LAYER_MAP = "map"
SKIPPED_KINDS = ("token", "dice:die", "gminfo:gminfo")
SAMPLES = 256
HEADER = struct.Struct(">HH")
MIN_GRID_CELL = 8.0
MAX_COORDINATE = 1_000_000
CHUNK = 500


def grid_size(obj):
    grid = obj.data.get("grid") if isinstance(obj.data, dict) else None
    if not isinstance(grid, dict) or grid.get("enabled") is False:
        return None
    size = grid.get("size")
    if isinstance(size, bool) or not isinstance(size, int | float):
        return None
    if not 0 < size <= MAX_COORDINATE:
        return None
    return max(MIN_GRID_CELL, float(size))


def fog_enabled(obj):
    data = obj.data if isinstance(obj.data, dict) else {}
    fog = data.get("fog") if isinstance(data.get("fog"), dict) else {}
    return fog.get("enabled") is True


class Box:
    def __init__(self, x, y, width, height, rotation):
        self.x, self.y, self.width, self.height = x, y, width, height
        self.rotation = rotation or 0


def corners(obj):
    cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
    angle = math.radians(obj.rotation)
    cos, sin = math.cos(angle), math.sin(angle)
    # In order around the box: they are the outline for ``unexplored_under``.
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


def area_of(obj):
    xs, ys = zip(*corners(obj), strict=True)
    return min(xs), min(ys), max(xs), max(ys)


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def to_local(obj, x, y):
    angle = math.radians(-obj.rotation)
    dx, dy = x - (obj.x + obj.width / 2), y - (obj.y + obj.height / 2)
    return (
        dx * math.cos(angle) - dy * math.sin(angle) + obj.width / 2,
        dx * math.sin(angle) + dy * math.cos(angle) + obj.height / 2,
    )


def to_world(obj, x, y):
    angle = math.radians(obj.rotation)
    dx, dy = x - obj.width / 2, y - obj.height / 2
    return (
        obj.x + obj.width / 2 + dx * math.cos(angle) - dy * math.sin(angle),
        obj.y + obj.height / 2 + dx * math.sin(angle) + dy * math.cos(angle),
    )


def contains(obj, x, y):
    cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
    angle = math.radians(-obj.rotation)
    dx, dy = x - cx, y - cy
    local_x = dx * math.cos(angle) - dy * math.sin(angle)
    local_y = dx * math.sin(angle) + dy * math.cos(angle)
    return abs(local_x) <= obj.width / 2 and abs(local_y) <= obj.height / 2


def battlemap_at(maps, x, y):
    for obj in maps:
        if grid_size(obj) and contains(obj, x, y):
            return obj
    return None


class Mask:
    """The explored samples of a map, read from ``fog_explored``."""

    def __init__(self, battlemap):
        stored = bytes(battlemap.fog_explored or b"")
        if stored:
            self.cols, self.rows = HEADER.unpack_from(stored)
            self.data = zlib.decompress(stored[HEADER.size :])
        else:
            long_side = max(battlemap.width, battlemap.height)

            def samples(side):
                return max(1, math.ceil(round(SAMPLES * side / long_side, 6)))

            self.cols = samples(battlemap.width)
            self.rows = samples(battlemap.height)
            self.data = b""

    def unexplored_under(self, quad, width, height):
        step_x, step_y = width / self.cols, height / self.rows
        ys = [point[1] for point in quad]
        top = max(0, math.floor(min(ys) / step_y))
        bottom = min(self.rows - 1, math.ceil(max(ys) / step_y) - 1)
        for row in range(top, bottom + 1):
            span = band_span(quad, row * step_y, (row + 1) * step_y)
            if span is None:
                continue
            first = max(0, math.floor(span[0] / step_x))
            last = min(self.cols - 1, math.ceil(span[1] / step_x) - 1)
            if first > last:
                continue
            start, end = row * self.cols + first, row * self.cols + last + 1
            run = int.from_bytes(self.data[start >> 3 : (end + 7) >> 3], "little")
            missing = ~(run >> (start & 7)) & ((1 << (end - start)) - 1)
            while missing:
                low = missing & -missing
                yield first + low.bit_length() - 1, row
                missing ^= low


def band_span(polygon, y0, y1):
    xs = [x for x, y in polygon if y0 <= y <= y1]
    for (ax, ay), (bx, by) in zip(polygon, polygon[1:] + polygon[:1], strict=True):
        for band in (y0, y1):
            if (ay - band) * (by - band) < 0:
                xs.append(ax + (band - ay) * (bx - ax) / (by - ay))
    return (min(xs), max(xs)) if xs else None


class FogMaps:
    """A table's battlemaps (topmost first) and the masks of those with fog on."""

    def __init__(self, maps):
        self.maps = maps
        self.fogs = [
            (index, obj, Mask(obj), area_of(obj))
            for index, obj in enumerate(maps)
            if fog_enabled(obj) and grid_size(obj)
        ]
        self.areas = [area_of(obj) for obj in maps]

    def box_fogged(self, box):
        area = area_of(box)
        quad_corners = corners(box)
        for index, battlemap, mask, map_area in self.fogs:
            if not overlaps(area, map_area):
                continue
            covered = any(
                grid_size(other) and overlaps(area, self.areas[above])
                for above, other in enumerate(self.maps[:index])
            )
            quad = [to_local(battlemap, *corner) for corner in quad_corners]
            for col, row in mask.unexplored_under(
                quad, battlemap.width, battlemap.height
            ):
                if not covered:
                    return True
                sample = to_world(
                    battlemap,
                    (col + 0.5) * battlemap.width / mask.cols,
                    (row + 0.5) * battlemap.height / mask.rows,
                )
                local_x, local_y = to_local(box, *sample)
                point = to_world(
                    box,
                    min(max(local_x, 0), box.width),
                    min(max(local_y, 0), box.height),
                )
                if battlemap_at(self.maps, *point) is battlemap:
                    return True
        return False


def fog_long_objects(apps, schema_editor):
    TableObject = apps.get_model("table", "TableObject")
    Controller = TableObject.controlled_by.through
    table_ids = (
        TableObject.objects.filter(layer=LAYER_MAP, data__fog__enabled=True)
        .values_list("table_id", flat=True)
        .distinct()
        .order_by("table_id")
    )
    for table_id in list(table_ids):
        maps = list(
            TableObject.objects.filter(table_id=table_id, layer=LAYER_MAP)
            .only("x", "y", "width", "height", "rotation", "data", "fog_explored")
            .order_by("-z", "-created_at")
        )
        fog_maps = FogMaps(maps)
        if not fog_maps.fogs:
            continue
        rows = (
            TableObject.objects.filter(
                table_id=table_id, fogged=False, source__isnull=True
            )
            .exclude(layer=LAYER_MAP)
            .exclude(kind__in=SKIPPED_KINDS)
            .exclude(Exists(Controller.objects.filter(tableobject_id=OuterRef("pk"))))
            .values_list("pk", "x", "y", "width", "height", "rotation")
            .order_by("pk")
        )
        pks = []
        for pk, x, y, width, height, rotation in rows.iterator(chunk_size=CHUNK):
            if fog_maps.box_fogged(Box(x, y, width, height, rotation)):
                pks.append(pk)
            if len(pks) >= CHUNK:
                TableObject.objects.filter(pk__in=pks).update(fogged=True)
                pks = []
        if pks:
            TableObject.objects.filter(pk__in=pks).update(fogged=True)


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0009_game_import_jobs"),
    ]

    operations = [
        migrations.RunPython(
            fog_long_objects, migrations.RunPython.noop, elidable=True
        ),
    ]
