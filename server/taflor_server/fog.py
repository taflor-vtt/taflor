"""Fog of war on image battlemaps: the explored mask and what reveals it.

A battlemap's ``data.fog`` ``{enabled, range, style}`` holds its settings
(checked by ``protocol.clean_fog``): fog is on only with ``enabled: true``,
``range`` is the reveal range in the grid's unit (missing: 6 cells), and
``style`` the look of the unexplored fog (missing: ``plain``). Fog applies
where the map is the battlemap at a point (``protocol.battlemap_at``).

The explored part is ``TableObject.fog_explored``, which only the server
writes: a ``Mask`` of ``cols × rows`` samples over the map's local,
unrotated frame, the long side ``SAMPLES`` samples. Sample (c, r) covers
local ``[c * width / cols, (c + 1) * width / cols)`` and likewise down, so a
resized map stretches its mask and stays aligned. It is stored as a header
(cols, rows) followed by the zlib-compressed bitmask, so ``wire`` turns it
into the clients' format without unpacking it.

Player tokens whose source reveals (``reveals``, ``SourceRecord.reveals_fog``)
reveal the capsule they swept, with the reveal range plus half their width as
radius. ``operations`` calls the reveals when such a token is placed or
moved, when fog is switched on or its range grows (``newly_revealing``), and
on a reset.

An object in unexplored fog is ``fogged`` (``is_fogged``) and never reaches
players, like a hidden one, unless players already know it: map-layer
objects, player characters' and pets' tokens and everything a player controls
stay in sight. The fog hides only what the GM controls alone. Tokens and dice
(``CENTRE_KINDS``) are in the fog when their centre is, as the battlemap rule
places them by their centre. Every other object is in the fog when any part
of its box is (``FogMaps.box_fogged``): a path, a measure, an image or a note
drawn from explored ground into the fog would show players the hidden part.

``fogged`` depends on other rows (the maps and their masks), so every
transaction that changes a fog input or works ``fogged`` out takes the
table's fog lock (``lock``) first, before any row lock: they happen one
after the other per table, and none computes from a state another is
changing. ``operations``
keeps the flag up to date with ``refresh_fogged``, for the objects in the
area a change touched.
"""

import base64
import math
import struct
import zlib

from django.db import connection
from django.db.models import Exists, F, OuterRef, Q

from taflor_server import protocol, shaping
from taflor_server.models import TableObject

# Samples along the long side of a map's mask.
SAMPLES = 256
# World px a sample keeps from the edge of a gridded map above it to count as
# covered (``FogMaps._covered``), against rounding in the transforms.
COVER_MARGIN = 0.01
# The reveal range without ``data.fog.range``, in cells of the map's grid.
DEFAULT_RANGE_CELLS = 6
# ``fog_explored`` starts with the mask's cols and rows.
HEADER = struct.Struct(">HH")
# The objects that may belong to players through their source.
LINKED = Q(source__isnull=False)
# Pieces that stand on one spot: in the fog when their centre is. Every other
# kind is in the fog when any part of its box is.
CENTRE_KINDS = frozenset((TableObject.KIND_TOKEN, TableObject.KIND_DIE))
# The first key of a table's fog lock (``lock``); the second is the table's pk.
LOCK_NAMESPACE = 0x464F47


def lock(table):
    """Hold the fog lock of ``table`` until the transaction ends.

    A PostgreSQL advisory lock: it conflicts only with itself, so it blocks
    neither row locks nor the inserts of other objects. Take it first in
    every transaction that changes what is fogged (objects created, moved
    or deleted, a map's box, layer, ``z``, grid, fog or mask) or that works
    ``fogged`` out, before any row lock, so the order is always fog lock →
    object or map → the tokens a map carries. It may be taken again in the
    same transaction. Call it inside ``transaction.atomic()``: outside a
    transaction it would end with the statement.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(%s::integer, %s::integer)",
            [LOCK_NAMESPACE, table.pk],
        )


def wire(stored):
    """``fog_explored`` as clients get it: ``{cols, rows, explored}`` or None.

    ``explored`` is the bitmask (row-major, bit i in byte i >> 3 at position
    i & 7, 1 = explored), zlib-compressed and base64-encoded. None while
    nothing is explored.
    """
    stored = bytes(stored or b"")
    if not stored:
        return None
    cols, rows = HEADER.unpack_from(stored)
    explored = base64.b64encode(stored[HEADER.size :]).decode("ascii")
    return {"cols": cols, "rows": rows, "explored": explored}


def readable_mask(stored):
    """Whether ``stored`` is a ``fog_explored`` that ``Mask.of`` reads: empty,
    or a header with at most ``SAMPLES`` × ``SAMPLES`` samples and exactly
    their bits, zlib-compressed. For stored masks from elsewhere (an import)."""
    if not stored:
        return True
    if len(stored) < HEADER.size:
        return False
    cols, rows = HEADER.unpack_from(stored)
    if not (1 <= cols <= SAMPLES and 1 <= rows <= SAMPLES):
        return False
    size = (cols * rows + 7) // 8
    decompressor = zlib.decompressobj()
    try:
        data = decompressor.decompress(stored[HEADER.size :], size + 1)
    except zlib.error:
        return False
    return len(data) == size and decompressor.eof and not decompressor.unused_data


class Mask:
    """The explored samples of a map: bit ``row * cols + col`` of ``bits``."""

    def __init__(self, cols, rows, bits=0):
        self.cols, self.rows, self.bits = cols, rows, bits
        # The bits as bytes, for lookups; made on the first one.
        self._bytes = None

    @classmethod
    def for_box(cls, width, height):
        """An empty mask for a map of ``width`` × ``height``, the long side ``SAMPLES``."""
        long_side = max(width, height)

        def samples(side):
            # Rounded first, so the long side is exactly SAMPLES.
            return max(1, math.ceil(round(SAMPLES * side / long_side, 6)))

        return cls(samples(width), samples(height))

    @classmethod
    def of(cls, battlemap):
        """The mask of ``battlemap``; an empty one for its box if nothing is explored."""
        stored = bytes(battlemap.fog_explored or b"")
        if not stored:
            return cls.for_box(battlemap.width, battlemap.height)
        cols, rows = HEADER.unpack_from(stored)
        bits = int.from_bytes(zlib.decompress(stored[HEADER.size :]), "little")
        return cls(cols, rows, bits)

    def encode(self):
        """The stored form (see the module docstring); empty while nothing is explored."""
        if not self.bits:
            return b""
        data = self.bits.to_bytes((self.cols * self.rows + 7) // 8, "little")
        return HEADER.pack(self.cols, self.rows) + zlib.compress(data)

    def on_height(self, battlemap, height):
        """This mask of ``battlemap`` for the same map with another ``height``: what is explored
        stays at its place, measured from the map's top left corner, and an added part is
        unexplored. (A resize stretches the mask with the map instead.)"""
        new = Mask.for_box(battlemap.width, height)
        data = self._data()
        old_cols = [int((col + 0.5) * self.cols / new.cols) for col in range(new.cols)]
        for row in range(new.rows):
            middle = (row + 0.5) * height / new.rows
            old_row = int(middle * self.rows / battlemap.height)
            if old_row >= self.rows:
                break
            start, bits = old_row * self.cols, 0
            for col, old_col in enumerate(old_cols):
                index = start + old_col
                bits |= (data[index >> 3] >> (index & 7) & 1) << col
            new.bits |= bits << (row * new.cols)
        return new

    def fully_explored(self):
        """Whether every sample is explored."""
        return self.bits == (1 << self.cols * self.rows) - 1

    def explored_at(self, battlemap, x, y):
        """Whether the sample of ``battlemap`` under world point x/y is explored.

        A point off the map is unexplored.
        """
        local_x, local_y = protocol._to_local(battlemap, x, y)
        if not (0 <= local_x <= battlemap.width and 0 <= local_y <= battlemap.height):
            return False
        col = min(self.cols - 1, int(local_x * self.cols / battlemap.width))
        row = min(self.rows - 1, int(local_y * self.rows / battlemap.height))
        index = row * self.cols + col
        return bool(self._data()[index >> 3] >> (index & 7) & 1)

    def _data(self):
        """The bits as bytes, made on the first lookup."""
        if self._bytes is None:
            self._bytes = self.bits.to_bytes((self.cols * self.rows + 7) // 8, "little")
        return self._bytes

    def reveal(self, battlemap, start, end, radius):
        """Explore the samples within ``radius`` of the segment ``start``–``end``.

        ``start`` and ``end`` are world points, ``radius`` is in world px; a
        sample counts by its centre. Returns whether anything new was
        explored.
        """
        ax, ay = protocol._to_local(battlemap, *start)
        bx, by = protocol._to_local(battlemap, *end)
        # Local px per sample.
        step_x = battlemap.width / self.cols
        step_y = battlemap.height / self.rows
        top = max(0, math.ceil((min(ay, by) - radius) / step_y - 0.5))
        bottom = min(self.rows - 1, math.floor((max(ay, by) + radius) / step_y - 0.5))
        bits = self.bits
        for row in range(top, bottom + 1):
            span = _capsule_span(ax, ay, bx, by, radius, (row + 0.5) * step_y)
            if span is None:
                continue
            first = max(0, math.ceil(span[0] / step_x - 0.5))
            last = min(self.cols - 1, math.floor(span[1] / step_x - 0.5))
            if first <= last:
                run = (1 << (last - first + 1)) - 1
                bits |= run << (row * self.cols + first)
        changed = bits != self.bits
        if changed:
            self.bits, self._bytes = bits, None
        return changed

    def unexplored_under(self, quad, width, height, skip=None):
        """The unexplored samples ``(col, row)`` that the convex polygon ``quad``
        (points in order around it, in the local frame of a ``width`` ×
        ``height`` map) overlaps.

        A sample counts when the polygon covers part of it, not only its
        centre, so a thin object (a measure, a path one sample wide) finds the
        samples it crosses. Touching an edge is no overlap. ``skip`` is bytes
        laid out like the mask's: a sample whose bit is set there is left out.
        """
        step_x, step_y = width / self.cols, height / self.rows
        ys = [point[1] for point in quad]
        top = max(0, math.floor(min(ys) / step_y))
        bottom = min(self.rows - 1, math.ceil(max(ys) / step_y) - 1)
        for row in range(top, bottom + 1):
            span = _band_span(quad, row * step_y, (row + 1) * step_y)
            if span is None:
                continue
            first = max(0, math.floor(span[0] / step_x))
            last = min(self.cols - 1, math.ceil(span[1] / step_x) - 1)
            if first > last:
                continue
            start, end = row * self.cols + first, row * self.cols + last + 1
            run = int.from_bytes(self._data()[start >> 3 : (end + 7) >> 3], "little")
            full = (1 << (end - start)) - 1
            if skip is not None:
                run |= int.from_bytes(skip[start >> 3 : (end + 7) >> 3], "little")
            missing = ~(run >> (start & 7)) & full
            while missing:
                low = missing & -missing
                yield first + low.bit_length() - 1, row
                missing ^= low


def _covered_samples(outline, cols, rows, step_x, step_y, reach):
    """The samples of a mask (``cols`` × ``rows``, ``step_x`` × ``step_y``
    local px each) whose square of ``reach`` around the centre lies inside the
    convex ``outline`` (points in the map's local frame), as mask bits.

    Within a band the inside of a convex polygon is where it is inside on
    both edges of the band, so each row takes the overlap of the two lines.
    """
    bits = 0
    for row in range(rows):
        middle = (row + 0.5) * step_y
        low = _band_span(outline, middle - reach, middle - reach)
        high = _band_span(outline, middle + reach, middle + reach)
        if low is None or high is None:
            continue
        left, right = max(low[0], high[0]), min(low[1], high[1])
        first = max(0, math.ceil((left + reach) / step_x - 0.5))
        last = min(cols - 1, math.floor((right - reach) / step_x - 0.5))
        if first <= last:
            bits |= ((1 << (last - first + 1)) - 1) << (row * cols + first)
    return bits


def _band_span(polygon, y0, y1):
    """``(min x, max x)`` of the convex ``polygon`` between y0 and y1, or None
    when it misses the band."""
    xs = [x for x, y in polygon if y0 <= y <= y1]
    for (ax, ay), (bx, by) in zip(polygon, polygon[1:] + polygon[:1], strict=True):
        for band in (y0, y1):
            if (ay - band) * (by - band) < 0:
                xs.append(ax + (band - ay) * (bx - ax) / (by - ay))
    return (min(xs), max(xs)) if xs else None


def _capsule_span(ax, ay, bx, by, radius, y):
    """The x range where the line at height ``y`` crosses the capsule, or None.

    The capsule is the segment a–b widened by ``radius``: its end discs and
    the rectangle between them. It is convex, so the line crosses it in one
    range, the union of the ranges of its parts.
    """
    lows, highs = [], []
    for px, py in ((ax, ay), (bx, by)):
        dy = y - py
        if abs(dy) <= radius:
            half = math.sqrt(radius * radius - dy * dy)
            lows.append(px - half)
            highs.append(px + half)
    length = math.hypot(bx - ax, by - ay)
    if length > 0:
        nx, ny = -(by - ay) / length * radius, (bx - ax) / length * radius
        corners = [
            (ax + nx, ay + ny),
            (bx + nx, by + ny),
            (bx - nx, by - ny),
            (ax - nx, ay - ny),
        ]
        for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1], strict=True):
            if not min(y1, y2) <= y <= max(y1, y2):
                continue
            if y1 == y2:
                lows.append(min(x1, x2))
                highs.append(max(x1, x2))
            else:
                x = x1 + (y - y1) / (y2 - y1) * (x2 - x1)
                lows.append(x)
                highs.append(x)
    if not lows:
        return None
    return min(lows), max(highs)


def fog_settings(battlemap):
    """``{enabled, range, style}`` of ``data.fog`` read leniently.

    ``range`` is None without a usable one (the default of 6 cells).
    """
    data = battlemap.data if isinstance(battlemap.data, dict) else {}
    fog = data.get("fog") if isinstance(data.get("fog"), dict) else {}
    value = fog.get("range")
    usable = (
        not isinstance(value, bool)
        and isinstance(value, int | float)
        and math.isfinite(value)
        and value > 0
    )
    style = fog.get("style")
    return {
        "enabled": fog.get("enabled") is True,
        "range": float(value) if usable else None,
        "style": style
        if style in protocol.fog_styles()
        else protocol.DEFAULT_FOG_STYLE,
    }


def _grid_amount(battlemap):
    grid = battlemap.data.get("grid") if isinstance(battlemap.data, dict) else None
    try:
        return protocol.clean_amount((grid or {}).get("amount", 1))
    except protocol.ProtocolError:
        return 1


def range_cells(battlemap):
    """The reveal range in cells of the map's grid: ``range / grid.amount``."""
    value = fog_settings(battlemap)["range"]
    return DEFAULT_RANGE_CELLS if value is None else value / _grid_amount(battlemap)


def range_px(battlemap):
    """The reveal range in world px, or None without an enabled grid."""
    size = protocol._grid_size(battlemap)
    return None if size is None else range_cells(battlemap) * size


def is_active(battlemap):
    """Whether ``battlemap`` fogs: on the map layer, its grid on, fog on."""
    return (
        battlemap.layer == TableObject.LAYER_MAP
        and protocol._grid_size(battlemap) is not None
        and fog_settings(battlemap)["enabled"]
    )


def newly_revealing(before, after):
    """Whether a map changed from ``before`` (None: new) to ``after`` reveals around its tokens.

    That is when its fog became active (switched on, or its grid or the map
    layer made it a battlemap) or its range grew in cells. A move or resize
    alone reveals nothing.
    """
    if not is_active(after):
        return False
    if before is None or not is_active(before):
        return True
    return range_cells(after) > range_cells(before)


def is_owned(obj, shaper=None):
    """Whether ``obj`` belongs to players through its source: the source's
    record names owners (``SourceRecord.owner_user_ids``, a player
    character, their pet or vehicle). Owned objects are never fogged.
    From the cache (``shaping``), so moves don't ask the host."""
    if not obj.source:
        return False
    return (shaper or shaping.Shaper(obj.table)).is_owned(obj)


def reveals(token, shaper=None):
    """Whether ``token`` reveals fog: a visible token of a player whose
    source reveals (``SourceRecord.reveals_fog``)."""
    if token.hidden or token.kind != TableObject.KIND_TOKEN or not token.source:
        return False
    return (shaper or shaping.Shaper(token.table)).reveals_fog(token)


def centre(obj):
    return obj.x + obj.width / 2, obj.y + obj.height / 2


def area_of(*objects):
    """The world rectangle ``(left, top, right, bottom)`` around ``objects``' boxes."""
    xs, ys = zip(
        *(corner for obj in objects for corner in protocol._corners(obj)), strict=True
    )
    return min(xs), min(ys), max(xs), max(ys)


def carried_point(before, after, point):
    """World ``point`` on a map that changed from ``before`` to ``after``, kept
    at its relative place on the map (as the map carries its tokens)."""
    local_x, local_y = protocol._to_local(before, *point)
    return protocol._to_world(
        after,
        local_x * after.width / before.width,
        local_y * after.height / before.height,
    )


def changes_fog(before, after):
    """Whether a change of an object (on the map layer before or after) can
    change which objects are fogged: its layer, box, ``z`` (which map is on
    top), grid, fog settings or explored mask changed."""
    if TableObject.LAYER_MAP not in (before.layer, after.layer):
        return False

    def data(obj, key):
        return obj.data.get(key) if isinstance(obj.data, dict) else None

    return (
        before.layer != after.layer
        or before.z != after.z
        or protocol._box(before) != protocol._box(after)
        or any(data(before, key) != data(after, key) for key in ("grid", "fog"))
        or bytes(before.fog_explored or b"") != bytes(after.fog_explored or b"")
    )


class Box:
    """A transform ``(x, y, width, height, rotation)`` for the geometry of
    ``protocol`` (``_corners``, ``_to_local``, ``_to_world``)."""

    def __init__(self, x, y, width, height, rotation):
        self.x, self.y, self.width, self.height = x, y, width, height
        self.rotation = rotation or 0


class FogMaps:
    """A table's battlemaps with their fog, for many lookups in one operation.

    Each fog map's mask is decoded once, on its first lookup, and the
    samples that gridded maps above it cover (``_covered``) are found once.
    """

    def __init__(self, table):
        self.maps = protocol._battlemaps(table)
        self.fog_ids = {obj.pk for obj in self.maps if fog_settings(obj)["enabled"]}
        self._masks = {}
        self._areas = {}
        self._covers = {}

    def _mask(self, battlemap):
        mask = self._masks.get(battlemap.pk)
        if mask is None:
            mask = self._masks[battlemap.pk] = Mask.of(battlemap)
        return mask

    def _area(self, obj):
        area = self._areas.get(obj.pk)
        if area is None:
            area = self._areas[obj.pk] = area_of(obj)
        return area

    def _covered(self, index, battlemap):
        """The samples of the fog map ``battlemap`` (``self.maps[index]``)
        that a gridded map above it covers with room to spare, as bytes laid
        out like its mask.

        ``box_fogged`` tests a sample at the point of the box nearest to its
        centre. That point lies within half a sample's diagonal of the
        centre, so a sample counts as covered when the square of that reach
        (plus ``COVER_MARGIN``) lies on one map above. There the battlemap is
        never ``battlemap``, and the test can skip the sample.
        """
        covered = self._covers.get(battlemap.pk)
        if covered is None:
            mask = self._mask(battlemap)
            step_x = battlemap.width / mask.cols
            step_y = battlemap.height / mask.rows
            reach = math.hypot(step_x, step_y) / 2 + COVER_MARGIN
            bits = 0
            for other in self.maps[:index]:
                if not protocol._grid_size(other) or not _overlaps(
                    self._area(battlemap), self._area(other)
                ):
                    continue
                outline = [
                    protocol._to_local(battlemap, *corner)
                    for corner in protocol._corners(other)
                ]
                bits |= _covered_samples(
                    outline, mask.cols, mask.rows, step_x, step_y, reach
                )
            covered = self._covers[battlemap.pk] = bits.to_bytes(
                (mask.cols * mask.rows + 7) // 8, "little"
            )
        return covered

    def fogged_at(self, x, y):
        """Whether world point x/y lies in unexplored fog of the battlemap there."""
        if not self.fog_ids:
            return False
        battlemap = protocol.battlemap_at(self.maps, x, y)
        if battlemap is None or battlemap.pk not in self.fog_ids:
            return False
        return not self._mask(battlemap).explored_at(battlemap, x, y)

    def box_fogged(self, box):
        """Whether any part of ``box`` (a ``Box``) lies in unexplored fog of
        the battlemap there.

        Per fog map, the samples the box overlaps; an unexplored one counts
        where the map is the battlemap (no gridded map above it there). The
        samples a map above covers (``_covered``) are left out at once, so a
        large box under a map above doesn't look up every one of them.
        """
        if not self.fog_ids:
            return False
        corners = protocol._corners(box)
        area = area_of(box)
        for index, battlemap in enumerate(self.maps):
            if battlemap.pk not in self.fog_ids or not protocol._grid_size(battlemap):
                continue
            if not _overlaps(area, self._area(battlemap)):
                continue
            # The gridded maps above it that may cover part of the box.
            above = [
                other
                for other in self.maps[:index]
                if protocol._grid_size(other) and _overlaps(area, self._area(other))
            ]
            quad = [protocol._to_local(battlemap, *corner) for corner in corners]
            mask = self._mask(battlemap)
            skip = self._covered(index, battlemap) if above else None
            for col, row in mask.unexplored_under(
                quad, battlemap.width, battlemap.height, skip
            ):
                if not above:
                    return True
                point = _point_of(box, battlemap, mask, col, row)
                if protocol.battlemap_at(self.maps, *point) is battlemap:
                    return True
        return False

    def fogged(self, kind, box):
        """Whether an object of ``kind`` at ``box`` lies in unexplored fog:
        by its centre for ``CENTRE_KINDS``, else by any part of its box."""
        if kind in CENTRE_KINDS:
            return self.fogged_at(*centre(box))
        return self.box_fogged(box)


def _overlaps(a, b):
    """Whether two world rectangles ``(left, top, right, bottom)`` overlap."""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _point_of(box, battlemap, mask, col, row):
    """The world point of ``box`` nearest to the centre of sample (col, row)
    of ``battlemap``: where the box covers that sample, or next to it."""
    sample = protocol._to_world(
        battlemap,
        (col + 0.5) * battlemap.width / mask.cols,
        (row + 0.5) * battlemap.height / mask.rows,
    )
    local_x, local_y = protocol._to_local(box, *sample)
    return protocol._to_world(
        box,
        min(max(local_x, 0), box.width),
        min(max(local_y, 0), box.height),
    )


def never_fogged(obj):
    """Whether the fog never hides ``obj`` wherever it goes (``is_fogged``):
    a map-layer object, GM info, an object players own through its source or
    one with controllers."""
    return (
        obj.layer == TableObject.LAYER_MAP
        or obj.kind == TableObject.KIND_GMINFO
        or is_owned(obj)
        or obj.controlled_by.exists()
    )


def is_fogged(table, obj, fog_maps=None):
    """Whether the fog hides ``obj``: it lies in unexplored fog of the
    battlemap there (``FogMaps.fogged``), and players don't know it already
    (no map-layer object, nothing owned by players, no controllers). GM info
    is never fogged."""
    if (
        obj.layer == TableObject.LAYER_MAP
        or obj.kind == TableObject.KIND_GMINFO
        or is_owned(obj)
    ):
        return False
    if not (fog_maps or FogMaps(table)).fogged(obj.kind, obj):
        return False
    return not obj.controlled_by.exists()


def refresh_fogged(table, area=None):
    """Bring ``fogged`` up to date for the objects that reach into ``area``.

    ``area`` is a world rectangle ``(left, top, right, bottom)`` (``area_of``),
    None for the whole table. An object reaches into it when its box may: its
    centre lies within the area grown by ``(width + height) / 2``, more than
    half its diagonal. Saves the changes; returns ``{pk: fogged}`` of
    the objects that changed. Map-layer objects and GM info (players never see
    it anyway) are left alone.
    """
    objects = table.tableobject_set.exclude(layer=TableObject.LAYER_MAP).exclude(
        kind=TableObject.KIND_GMINFO
    )
    if area is not None:
        left, top, right, bottom = area
        # x + width / 2 ± (width + height) / 2, and likewise down.
        objects = objects.alias(
            low_x=F("x") - F("height") / 2,
            high_x=F("x") + F("width") + F("height") / 2,
            low_y=F("y") - F("width") / 2,
            high_y=F("y") + F("height") + F("width") / 2,
        ).filter(high_x__gte=left, low_x__lte=right, high_y__gte=top, low_y__lte=bottom)
    fog_maps = FogMaps(table)
    if not fog_maps.fog_ids:
        # Without fog nothing is fogged: only stale flags change.
        objects = objects.filter(fogged=True)
    controllers = TableObject.controlled_by.through.objects.filter(
        tableobject_id=OuterRef("pk")
    )
    rows = objects.annotate(controlled=Exists(controllers)).values_list(
        "pk",
        "kind",
        "x",
        "y",
        "width",
        "height",
        "rotation",
        "fogged",
        "source",
        "controlled",
    )
    shaper = shaping.Shaper(table)
    changes = {}
    for pk, kind, x, y, width, height, rotation, fogged, source, controlled in rows:
        known = controlled or (bool(source) and shaper.is_owned(source))
        now = not known and fog_maps.fogged(kind, Box(x, y, width, height, rotation))
        if now != fogged:
            changes[pk] = now
    for value in (True, False):
        pks = [pk for pk, now in changes.items() if now is value]
        if pks:
            TableObject.objects.filter(pk__in=pks).update(fogged=value)
    # ``fogged`` is written without a save: a showcased image may have gone
    # into the fog, or under it on the map layer.
    from taflor_server import showcase_guard

    showcase_guard.recheck(table.pk)
    return changes


def fog_map_at(maps, x, y, exclude=None):
    """The battlemap at x/y when its fog is on, else None (``maps`` as for ``battlemap_at``)."""
    battlemap = protocol.battlemap_at(maps, x, y, exclude=exclude)
    if battlemap is None or not fog_settings(battlemap)["enabled"]:
        return None
    return battlemap


def reveal_present(battlemap):
    """Reveal around every visible PC token on ``battlemap`` whose source
    reveals (``reveals``); whether it changed.

    A token is on the map when the map is the battlemap at its centre. The
    new mask goes into ``battlemap.fog_explored``; the caller saves it.
    """
    radius = range_px(battlemap)
    if radius is None:
        return False
    table = battlemap.table
    maps = [
        battlemap if obj.pk == battlemap.pk else obj
        for obj in protocol._battlemaps(table)
    ]
    mask = Mask.of(battlemap)
    changed = False
    shaper = shaping.Shaper(table)
    tokens = table.tableobject_set.filter(
        LINKED, kind=TableObject.KIND_TOKEN, hidden=False
    )
    for token in tokens.only("x", "y", "width", "height", "source"):
        if not shaper.reveals_fog(token):
            continue
        point = centre(token)
        if protocol.battlemap_at(maps, *point) is battlemap:
            changed |= mask.reveal(battlemap, point, point, radius + token.width / 2)
    if changed:
        battlemap.fog_explored = mask.encode()
    return changed
