"""The T24 demo scene for the perf seed (``seed.py``): the old sandbox's scene.

Taken over from PhaseSix's ``sandbox.py`` at the cut point (5150f653) with the
PhaseSix sources replaced, so the tables carry the same objects (kinds,
counts, sizes, data) the T24 baseline measured. ``hero_sources``,
``foe_sources`` and ``pet_source`` give plain names with sources of a
``perf`` provider nobody serves; ``seed.py`` passes the stand-in host's
records instead (``standin_sources``), with pictures, owners and health.
"""

import math

from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.utils.translation import gettext as _

from taflor_server import dice, protocol
from taflor_server.note_markup import note_html

KIND_CHARACTER = "character"
KIND_PET = "pet"
KIND_PLOT_FOE = "foe"
DEFAULT_BORDER_COLORS = {
    KIND_CHARACTER: "#3d8bfd",
    KIND_PET: "#20c997",
    KIND_PLOT_FOE: "#dc3545",
}

# It is a 2× raster of battlemap.svg (`rsvg-convert -z 2`, JPG q88). The SVG's noise
# filters were re-rasterised on every zoom step and made zooming stutter.
CELL = 64
MAP_COLUMNS = 20
MAP_ROWS = 14
MAP_WIDTH = MAP_COLUMNS * CELL
MAP_HEIGHT = MAP_ROWS * CELL
MAP_LEFT = -MAP_WIDTH // 2
MAP_TOP = -MAP_HEIGHT // 2
GAP = 40
# World px around the scene in the start views.
VIEW_MARGIN = 24
# How much of the travel map the first view shows beside the battlemap.
PEEK = 170
# A portrait phone's first view: the hall's corner with the heroes (top left in cells,
# width in cells) and this much of the note below the map.
PORTRAIT_CORNER = ((2.2, 7.6), 7.8)
PORTRAIT_NOTE_SHOWN = 430
# A phone held sideways: the rows with the heroes (first row and number of rows, in
# cells), from the note's column to this column of the map.
SIDEWAYS_ROWS = (8.6, 5.6)
SIDEWAYS_RIGHT = 9.4
# Ids of the two users of the sandbox; the visitor is one of them.
GM_ID = 1
PLAYER_ID = 2
# A hero's full health costs four queries (``Character.max_health`` sums its aspect
# modifiers); with more heroes, ``lineage.base_max_health`` alone would keep the page
# flat.
HERO_COUNT = 3
FOE_COUNT = 3
# The last foe lurks hidden: the GM sees it, players don't.
HIDDEN_FOES = 1
# Synthetic source ids: the tokens link no real character or foe.
FOE_ID_OFFSET = 100
PET_ID = 50
FALLBACK_HERO_HEALTH = 8
FALLBACK_PET_HEALTH = 5
# GM info: a square around its anchor (protocol.GMINFO_SIZE).
GM_INFO_SIZE = 32
# A position marker's box (protocol.MARKER_SIZE) and the height of a measured line's box
# (measure.js LINE_HEIGHT).
MARKER_SIZE = 64
LINE_HEIGHT = 8
# A PhaseSix roll: every die of at least 5 is a success, a 6 explodes.
ROLL_DICE = 4
ROLL_MINIMUM = 5
PROP_SIZE = 24
# The heroes explore this many cells around them, from the doorway most of the hall; the
# side room and its foe stay to be discovered. Players see only what was explored.
FOG_RANGE = 6

# ---- Where things are
# ------------------------------------------------------------------- On the battlemap,
# in cells. The heroes stand in the doorway with their companion behind them; one foe at
# the hall's door to the side room (explored from the start), one in the side room, the
# hidden one in the hall's far corner.
HERO_CELLS = ((5, 11), (6, 11), (7, 11))
PET_CELL = (8, 11)
FOE_CELLS = ((10, 6), (15, 6), (11, 2))
# Two candles on the side room's altar, a light on the hall's long table.
CANDLE_POINTS = ((15.3, 4.5), (16.7, 4.5))
TABLE_LIGHT_POINT = (7, 8.6)
# The fire beside the crates (an effect marker: centre, size).
CAMPFIRE = ((2.6, 11.4), (1.5, 1.5))
# Measures, kept apart so their labels and badges don't meet (a circle's label stands at
# its centre, so no token does): an area in the hall's west half, a shot from the middle
# hero to the foe at the door, the hidden foe's reach (a cone along the north wall) and
# the loose stones in the hall's corner (a rect).
BLAST = ((5.2, 6.4), 1.5)
SHOT = ((6.5, 11.5), (10.5, 6.5))
REACH = ((11.5, 2.5), 3.5, 50, 168)
RUBBLE = ((3.1, 9.7), (1.6, 1.3))
# Tracks from the breach to the hidden foe's corner, and the round a foe walks in the
# hall's east half.
TRACKS = ((9.6, 0.5), (10.1, 1.5), (11.2, 2.3))
PATROL = ((12.2, 8.2), (13.3, 9.5), (12.0, 10.3), (10.5, 9.6), (10.7, 8.3))
# GM info on the battlemap: beside the hidden foe and on the altar.
SECRET_CELL = (12.6, 1.5)
ALTAR_CELL = (17.4, 3.6)
# Two dice (one cell each) below the heroes, clear of their tokens and frames: the
# player's d6 and the game master's d20.
PLAYER_DIE_POINT = (5.5, 13.2)
GM_DIE_POINT = (7.5, 13.2)
GM_DIE_SKIN = "dice-skins:bronze"

# The travel map right of the battlemap. What lies on it is placed in fractions of its
# width and height, so another picture needs only REGION_IMAGE and these values: the
# road from the village to the outpost, the two places and the lake's name. The original
# picture (region.jpg, 1800 × 1208) was left out at the cut because its source is
# unknown (docs/assets.md); until a travel map of known source replaces it, a
# placeholder of the same aspect ratio stands in.
REGION_IMAGE = "table/sandbox/region-placeholder.svg"
REGION_SIZE = (720, 483)
REGION_ROUTE = (
    (0.19, 0.74),
    (0.27, 0.70),
    (0.34, 0.61),
    (0.41, 0.54),
    (0.53, 0.485),
    (0.61, 0.44),
    (0.665, 0.33),
    (0.73, 0.245),
    (0.80, 0.205),
)
REGION_VILLAGE = (0.13, 0.76)
REGION_OUTPOST = (0.83, 0.13)
REGION_LAKE = (0.81, 0.77)

# The look of the scene: the cloth, the heroes' token frames and the light on the hall's
# table.
LOOK = {
    "pattern": "cloth-patterns:linen",
    "frames": ("classic", "token-frames:crystal", "token-frames:celestial"),
    "light": "candle",
}
# The music beside the travel map (static/table/sandbox/yavonian-folk-music.mp3).
MUSIC_FILE = "table/sandbox/yavonian-folk-music.mp3"
MUSIC_TITLE = "Yavonian Folk Music"
MUSIC_BY = "efka"
MUSIC_ALBUM = "Music inspired by Tirakan"
# A stopped track, as the GM leaves it: the visitor starts it.
STOPPED = {
    "playing": False,
    "loop": True,
    "volume": 0.6,
    "position": 0,
    "updated_at": 0,
}


def cell(column, row):
    """The world position of a cell's top left corner."""
    return MAP_LEFT + column * CELL, MAP_TOP + row * CELL


def point(column, row):
    """The world position of a point given in cells of the battlemap."""
    return MAP_LEFT + column * CELL, MAP_TOP + row * CELL


def centred(column, row, size):
    """The top left corner of a ``size`` box centred on a point given in cells."""
    return MAP_LEFT + column * CELL - size / 2, MAP_TOP + row * CELL - size / 2


def region_box():
    """The travel map's box: right of the battlemap, level with its top."""
    return (MAP_LEFT + MAP_WIDTH + 60, MAP_TOP, *REGION_SIZE)


def region_point(fraction):
    """The world position of a point on the travel map, given in fractions of it."""
    left, top, width, height = region_box()
    return left + fraction[0] * width, top + fraction[1] * height


def table_object(object_id, kind, name, x, y, width, height, z, **fields):
    """A complete object as ``TableObject.as_dict`` shapes it."""
    return {
        "id": object_id,
        "kind": kind,
        "name": name,
        "x": round(x, 2),
        "y": round(y, 2),
        "width": round(width, 2),
        "height": round(height, 2),
        "rotation": fields.pop("rotation", 0),
        "z": z,
        "layer": fields.pop("layer", "objects"),
        "hidden": fields.pop("hidden", False),
        "locked": fields.pop("locked", False),
        "url": fields.pop("url", None),
        "controlled_by": fields.pop("controlled_by", []),
        "source": fields.pop("source", None),
        "data": fields.pop("data", {}),
        **fields,
    }


def note(object_id, name, text, box, z, rotation=0, **look):
    """A note with its text rendered like the server's; ``look`` is its paper, font, size
    and alignment (``protocol.note_styles()`` ...)."""
    x, y, width, height = box
    return table_object(
        object_id,
        "note",
        name,
        x,
        y,
        width,
        height,
        z,
        rotation=rotation,
        data={"text": text, **look},
        html=note_html(text),
    )


def label(object_id, text, at, z, **look):
    """A text label (``protocol.NOTE_LABEL``) centred on the world point ``at``, its box
    around its text (``protocol.label_size``); ``look`` is its size, ink, ..."""
    width, height = protocol.label_size(text, look.get("size"))
    return note(
        object_id,
        text,
        text,
        (at[0] - width / 2, at[1] - height / 2, width, height),
        z,
        style=protocol.NOTE_LABEL,
        align="center",
        **look,
    )


def gm_info(object_id, name, text, at, z, icon="info", section=False):
    """GM info anchored at the world point ``at``: always hidden, players never get it."""
    x, y = at
    return table_object(
        object_id,
        "gminfo:gminfo",
        name,
        x - GM_INFO_SIZE / 2,
        y - GM_INFO_SIZE / 2,
        GM_INFO_SIZE,
        GM_INFO_SIZE,
        z,
        hidden=True,
        data={"text": text, "icon": icon, "section": section},
        html=note_html(text),
    )


def measure(object_id, name, shape, color, z, *, at, extent, angle=0, hidden=False):
    """A measure (``objects/measure.js``): ``at`` is its origin in world px.

    - ``circle``: ``at`` is the centre, ``extent`` the radius;
    - ``rect``: ``at`` is the top left corner, ``extent`` ``(width, height)``;
    - ``line``: from ``at`` for ``extent`` px in the direction ``angle`` (degrees);
    - ``cone``: ``extent`` is ``(length, opening)``, from ``at`` in the direction ``angle``.

    Lines and cones start at the left centre of their box, which turns around its centre, so
    the box is laid out around the point half its length along the direction.
    """
    x, y = at
    data = {"shape": shape, "color": color}
    rotation = 0
    if shape == "circle":
        x, y, width, height = x - extent, y - extent, 2 * extent, 2 * extent
    elif shape == "rect":
        width, height = extent
    else:
        length = extent
        height = LINE_HEIGHT
        if shape == "cone":
            length, opening = extent
            data["angle"] = opening
            height = 2 * length * math.sin(math.radians(opening) / 2)
        centre_x = x + math.cos(math.radians(angle)) * length / 2
        centre_y = y + math.sin(math.radians(angle)) * length / 2
        x, y, width = centre_x - length / 2, centre_y - height / 2, length
        rotation = angle
    return table_object(
        object_id,
        "measure:measure",
        name,
        x,
        y,
        width,
        height,
        z,
        rotation=rotation,
        hidden=hidden,
        data=data,
    )


def path(object_id, name, points, z, *, hidden=False, **data):
    """A path through the world ``points``: smooth nodes with the pen tool's automatic
    handles (a sixth of the way between a node's neighbours, ``PathTool.autoHandles``), in a
    box around them (nodes are box-local, ``objects/pathData.js``)."""
    pad = 8
    left = min(x for x, _y in points) - pad
    top = min(y for _x, y in points) - pad
    width = max(x for x, _y in points) + pad - left
    height = max(y for _x, y in points) + pad - top
    nodes = []
    for index, (x, y) in enumerate(points):
        before = points[index - 1] if index else None
        after = points[index + 1] if index + 1 < len(points) else None
        handle_in = handle_out = None
        if before and after:
            dx, dy = (after[0] - before[0]) / 6, (after[1] - before[1]) / 6
            handle_in, handle_out = (
                [round(-dx, 2), round(-dy, 2)],
                [
                    round(dx, 2),
                    round(dy, 2),
                ],
            )
        nodes.append(
            {
                "x": round(x - left, 2),
                "y": round(y - top, 2),
                "in": handle_in,
                "out": handle_out,
                "type": "smooth",
            }
        )
    return table_object(
        object_id,
        "paths:path",
        name,
        left,
        top,
        width,
        height,
        z,
        hidden=hidden,
        data={"nodes": nodes, "closed": False, **data},
    )


def marker(object_id, name, at, z, group, style, size=None, navigation=False):
    """A marker of the game master centred on ``at``: a position marker (a symbol of fixed
    size; with ``navigation`` the saved views list it) or an effect covering ``size``."""
    width, height = size or (MARKER_SIZE, MARKER_SIZE)
    data = {"group": group, "style": style}
    if navigation:
        data["navigation"] = True
    return table_object(
        object_id,
        "markers:marker",
        name,
        at[0] - width / 2,
        at[1] - height / 2,
        width,
        height,
        z,
        data=data,
        created_by_id=GM_ID,
    )


def die(object_id, at, z, sides, skin, value=None, owner=None):
    """A die centred on ``at`` (a point in cells), as ``protocol.die_data`` completes one:
    showing ``value``, else its highest. ``owner`` controls it."""
    return table_object(
        object_id,
        "dice:die",
        "",
        *centred(*at, protocol.DIE_SIZE),
        protocol.DIE_SIZE,
        protocol.DIE_SIZE,
        z,
        controlled_by=[owner] if owner else [],
        data={"sides": sides, "value": value or sides, "skin": skin},
    )


def prop(object_id, name, identifier, column, row, z):
    return table_object(
        object_id,
        "prop",
        name,
        *centred(column, row, PROP_SIZE),
        PROP_SIZE,
        PROP_SIZE,
        z,
        data={"prop": identifier},
    )


def token(source, column, row, z, hidden=False, owner=None):
    x, y = cell(column, row)
    kind = source["kind"]
    return table_object(
        f"sandbox-token-{kind}-{source['id']}",
        "token",
        source["name"],
        x,
        y,
        CELL,
        CELL,
        z,
        layer="tokens",
        hidden=hidden,
        url=source["image_url"],
        controlled_by=[PLAYER_ID] if source["owner_user_id"] else [],
        source=source.get("ref")
        or {"provider": "perf", "kind": kind, "id": str(source["id"])},
        data={
            "border": {"color": DEFAULT_BORDER_COLORS[kind], "width": 3},
            "shape": "round",
            "health": dict(source["health"]),
        },
    )


def prop_library():
    """The two procedural props, as ``TableProp.as_dict`` shapes them."""
    return [
        {
            "identifier": "candle",
            "name": _("Candle"),
            "model_url": None,
            "procedural": "props-basic:candle",
            "preview_url": None,
            "size": 0.12,
            "light": {"color": "#ffb35c", "radius": 3, "intensity": 1, "flicker": True},
            "credit": None,
        },
        {
            "identifier": "electric-lamp",
            "name": _("Electric lamp"),
            "model_url": None,
            "procedural": "props-basic:lamp",
            "preview_url": None,
            "size": 0.35,
            "light": {
                "color": "#e9f1ff",
                "radius": 6,
                "intensity": 1.2,
                "flicker": False,
            },
            "credit": None,
        },
    ]


def music_credit():
    """Who made the scene's music, for the settings' Credits tab (``props/credits.js``)."""
    return {
        "name": MUSIC_TITLE,
        "credit": {"author": MUSIC_BY, "source": MUSIC_ALBUM},
    }


# ---- The scene's texts
# --------------------------------------------------------------------


def try_note_text():
    return _(
        "**Try this**\n\n"
        "- Drag a hero: tokens snap to the grid, and the fog of war clears where they go.\n"
        "- Measure: press **M** or the ruler button, then drag. The coloured shapes on "
        "the map are measures that stay.\n"
        "- Right-click a token (on a phone: hold it) and choose **Add to combat**, "
        "then **Roll initiative**.\n"
        "- **Roll dice** in the bar above. Pick a dice skin under **Settings → Dice**.\n"
        "- Start the music below the travel map, right of the battlemap.\n"
        "- **Saved views** in the bar below jumps to the travel map and back, and to "
        "the markers.\n"
        "- Dimmed things with a closed eye are hidden from your players, and the small "
        "round pins are GM info: click one.\n"
        "- Give the table an animated effect and another cloth under "
        "**Settings → Table**.\n"
        "- Drop an image from your computer onto the table.\n"
        "- Switch to the **Player** view to see what your players see.\n\n"
        "Everything stays in your browser."
    )


def player_note_text():
    return _(
        "**You are a player now**\n\n"
        "- Drag a hero or their companion: they are yours, and the fog of war clears "
        "where the heroes go.\n"
        "- What the game master hid is gone: a foe, the notes behind the pins, whatever "
        "lies in the fog.\n"
        "- Measure: press **M** or the ruler button, then drag.\n"
        "- **Roll dice** in the bar above.\n"
        "- Hold the mouse button or your finger on a spot: everyone at the table sees "
        "the ping.\n"
        "- **Saved views** in the bar below jumps to the travel map and back.\n"
        "- Switch back to **Game master** to see everything again.\n\n"
        "Everything stays in your browser."
    )


def letter_text():
    return _(
        "To whoever takes the job,\n\n"
        "follow the old road through the forest and over the stone bridge. The outpost "
        "stands on the hill beyond. We lost three men there, and none of them to "
        "the cold.\n\n"
        "Do not go in after dusk.\n\n"
        "*Halric, warden*"
    )


def wanted_text(name):
    return _(
        "**Wanted**\n\n%(name)s\n\nLast seen at the old outpost. Fifty silver."
    ) % {"name": name}


def music_caption_text():
    """The caption under the music's card. The piece's title stays as it is in every
    language."""
    return _("Yavonian folk music by Frank Kröner")


def secret_text():
    return _(
        "**Only you see this.** GM info holds what your players must not know: "
        "secrets, background, what happens next. Click a pin to read it, double-click "
        "it to edit it.\n\n"
        "The foe in this corner is hidden too, like its reach (the red cone) and the "
        "round the other foe walks: right-click it and choose **Show to players** when "
        "it appears."
    )


def altar_text():
    return _(
        "The warden's seal lies under the red cloth. Whoever lifts it wakes what sleeps "
        "in the hall."
    )


def outpost_section_text():
    return _(
        "The heroes reach the outpost at dusk. Sections head a part of the table and "
        "stay readable when you zoom out."
    )


def road_section_text():
    return _(
        "A handout for your players: the map is an image in a frame, the route a path "
        "that draws itself, the two places are markers. Saved views list them."
    )


# ---- The scene
# ----------------------------------------------------------------------------


def battlemap_objects():
    """The outpost: the map with grid and fog, lights, measures, tracks and markers."""
    look = LOOK
    objects = [
        table_object(
            "sandbox-map",
            "map",
            _("Abandoned outpost"),
            MAP_LEFT,
            MAP_TOP,
            MAP_WIDTH,
            MAP_HEIGHT,
            0,
            layer="map",
            locked=True,
            url=static("table/sandbox/battlemap.jpg"),
            data={
                "grid": {
                    "enabled": True,
                    "size": CELL,
                    "offsetX": 0,
                    "offsetY": 0,
                    "color": "#000000",
                    "opacity": 0.3,
                    "unit": "m",
                    "amount": 1,
                    "snap": True,
                },
                "fog": {"enabled": True, "range": FOG_RANGE, "style": "fog-styles:fog"},
            },
        ),
        gm_info(
            "sandbox-gminfo-section",
            _("Abandoned outpost"),
            outpost_section_text(),
            (MAP_LEFT + GM_INFO_SIZE / 2, MAP_TOP - GAP),
            2,
            section=True,
        ),
        gm_info(
            "sandbox-gminfo-secret",
            _("What waits in the corner"),
            secret_text(),
            point(*SECRET_CELL),
            2,
            icon="secret",
        ),
        gm_info(
            "sandbox-gminfo-altar",
            _("The altar"),
            altar_text(),
            point(*ALTAR_CELL),
            2,
            icon="clue",
        ),
        # The one effect marker lies under the measures and paths, like scenery. (Every
        # animated thing costs frames on a phone: the scene has this fire, the fog and
        # the patrol's marching dashes, and leaves the rest to the visitor.)
        marker(
            "sandbox-marker-fire",
            _("Campfire"),
            point(*CAMPFIRE[0]),
            3,
            "effect",
            "markers:fire",
            size=(CAMPFIRE[1][0] * CELL, CAMPFIRE[1][1] * CELL),
        ),
        measure(
            "sandbox-measure",
            _("Area of effect"),
            "circle",
            "#e8b04a",
            4,
            at=point(*BLAST[0]),
            extent=BLAST[1] * CELL,
        ),
        measure(
            "sandbox-measure-shot",
            _("Bow shot"),
            "line",
            "#5fb3d9",
            4,
            at=point(*SHOT[0]),
            extent=math.dist(point(*SHOT[0]), point(*SHOT[1])),
            angle=round(
                math.degrees(
                    math.atan2(SHOT[1][1] - SHOT[0][1], SHOT[1][0] - SHOT[0][0])
                ),
                2,
            ),
        ),
        measure(
            "sandbox-measure-reach",
            _("The lurker's reach"),
            "cone",
            "#e0675a",
            4,
            at=point(*REACH[0]),
            extent=(REACH[1] * CELL, REACH[2]),
            angle=REACH[3],
            hidden=True,
        ),
        measure(
            "sandbox-measure-rubble",
            _("Loose rubble"),
            "rect",
            "#e6e1d6",
            4,
            at=point(*RUBBLE[0]),
            extent=(RUBBLE[1][0] * CELL, RUBBLE[1][1] * CELL),
        ),
        path(
            "sandbox-path-tracks",
            _("Tracks"),
            [point(*cell_point) for cell_point in TRACKS],
            5,
            style="paths:claws",
        ),
        path(
            "sandbox-path-patrol",
            _("Patrol"),
            [point(*cell_point) for cell_point in PATROL],
            5,
            hidden=True,
            style="paths:dashed",
            color="#e0675a",
            end="paths:arrow",
            motion="paths:march",
        ),
    ]
    for index, (column, row) in enumerate(CANDLE_POINTS, start=1):
        objects.append(
            prop(f"sandbox-candle-{index}", _("Candle"), "candle", column, row, 6)
        )
    light = next(
        definition
        for definition in prop_library()
        if definition["identifier"] == look["light"]
    )
    objects.append(
        prop(
            "sandbox-table-light",
            light["name"],
            light["identifier"],
            *TABLE_LIGHT_POINT,
            6,
        )
    )
    return objects


def music_objects(side, below):
    """The music card and its caption, left out when the track isn't there: the
    mp3 stays out of the wheel, and the manifest storage refuses an unknown file."""
    url = static_url(MUSIC_FILE)
    if url is None:
        return []
    return [
        table_object(
            "sandbox-music",
            "media:audio",
            # The card carries the credit as the Credits tab words it.
            f"{MUSIC_TITLE} ({MUSIC_BY})",
            side,
            below - 6,
            380,
            112,
            3,
            url=url,
            data={"playback": dict(STOPPED)},
        ),
        # The card's caption: a text label, one line right under it.
        note(
            "sandbox-note-music",
            _("Music"),
            music_caption_text(),
            (side, below + 112 + 6, 380, 24),
            3,
            style="label",
            size="m",
            align="center",
        ),
    ]


def static_url(path):
    """The URL of the static file ``path``, or None if there is no such file."""
    if finders.find(path) is None:
        return None
    try:
        return static(path)
    except ValueError:
        return None


def road_objects(wanted):
    """Right of the battlemap: the travel map in its frame with the route and its two
    places, and below it a letter, the wanted poster of ``wanted`` (a foe's token source)
    and the music."""
    left, top, width, height = region_box()
    below = top + height + GAP + 8
    side = left + 340
    objects = [
        table_object(
            "sandbox-region",
            "image",
            _("The road to the outpost"),
            left,
            top,
            width,
            height,
            1,
            locked=True,
            url=static(REGION_IMAGE),
            data={"imageFrame": "image-frames:wood"},
        ),
        gm_info(
            "sandbox-gminfo-road",
            _("The road"),
            road_section_text(),
            (left + GM_INFO_SIZE / 2, top - GAP),
            2,
            section=True,
        ),
        path(
            "sandbox-path-route",
            _("Route"),
            [region_point(fraction) for fraction in REGION_ROUTE],
            5,
            style="paths:route",
            start="paths:dot",
            end="paths:arrow",
            label=_("Two days on foot"),
            label_side="above",
        ),
        marker(
            "sandbox-marker-village",
            _("The village"),
            region_point(REGION_VILLAGE),
            7,
            "position",
            "markers:waypoint",
            navigation=True,
        ),
        # A text label names the lake, written on the map itself.
        label(
            "sandbox-label-lake",
            _("Mirror Lake"),
            region_point(REGION_LAKE),
            6,
            size="xl",
        ),
        marker(
            "sandbox-marker-outpost",
            _("The outpost"),
            region_point(REGION_OUTPOST),
            7,
            "position",
            "markers:banner",
            navigation=True,
        ),
        note(
            "sandbox-note-letter",
            _("The warden's letter"),
            letter_text(),
            (left + 4, below - 4, 320, 366),
            2,
            rotation=-2,
            style="papers:letter",
        ),
        *music_objects(side, below),
        note(
            "sandbox-note-wanted",
            _("Wanted"),
            wanted_text(wanted["name"]),
            (side + 185, below + 164, 195, 200),
            3,
            rotation=2,
            style="wanted",
            # Small, so a long name and the longer German still fit.
            size="s",
            align="center",
        ),
    ]
    if wanted["image_url"]:
        objects.append(
            table_object(
                "sandbox-portrait",
                "image",
                wanted["name"],
                side + 6,
                below + 178,
                165,
                165,
                4,
                rotation=-3,
                url=wanted["image_url"],
                data={"imageFrame": "image-frames:polaroid"},
            )
        )
    return objects


def scene(heroes, foes, pet, as_player=False, die_skin=dice.DEFAULT_SKIN):
    """The demo scene and the views it opens with.

    Left to right: the note that says what to try (its text depends on the view), the
    battlemap with the encounter, and the travel map with letter, wanted poster and music.
    The second value holds the start views: ``landscape`` and ``portrait`` are the world
    boxes the camera fits (the note and the battlemap; on a portrait screen the heroes'
    corner), ``portrait_objects`` puts the note below the map on a portrait screen,
    ``small_landscape`` and ``small_landscape_objects`` are the same for a phone held
    sideways, and ``small_without`` names what a phone leaves out. The player's die is in
    the visitor's ``die_skin``.
    """
    # The player's list is shorter than the game master's.
    note_size = (380, 600) if as_player else (380, 855)
    note_left = MAP_LEFT - GAP - note_size[0]
    objects = battlemap_objects()
    objects.insert(
        1,
        note(
            "sandbox-note-try",
            _("Try this"),
            player_note_text() if as_player else try_note_text(),
            (note_left, MAP_TOP, *note_size),
            1,
        ),
    )
    objects.extend(road_objects(foes[0]))
    # A marker of the game master at the gate: where the saved views lead back to.
    objects.append(
        marker(
            "sandbox-marker-gate",
            _("The gate"),
            point(9.7, 12.6),
            7,
            "position",
            "markers:pin",
            navigation=True,
        )
    )
    objects.append(
        die("sandbox-die-player", PLAYER_DIE_POINT, 8, 6, die_skin, 4, owner=PLAYER_ID)
    )
    objects.append(die("sandbox-die-gm", GM_DIE_POINT, 9, 20, GM_DIE_SKIN, 17))
    z = 10
    for source, (column, row) in zip(heroes, HERO_CELLS, strict=False):
        objects.append(token(source, column, row, z))
        z += 1
    objects.append(token(pet, *PET_CELL, z, owner=heroes[0]["id"]))
    z += 1
    visible = len(foes) - HIDDEN_FOES
    for index, (source, (column, row)) in enumerate(zip(foes, FOE_CELLS, strict=False)):
        objects.append(token(source, column, row, z, hidden=index >= visible))
        z += 1
    # The section's heading above the map belongs into the first view.
    top = MAP_TOP - GAP - GM_INFO_SIZE
    bottom = MAP_TOP + MAP_HEIGHT
    # A portrait phone starts on the heroes in the doorway, large enough to drag, with
    # the note right below the map: fitting the whole map would make everything a
    # quarter its size and the note unreadable.
    corner_left, corner_top = point(*PORTRAIT_CORNER[0])
    corner_width = PORTRAIT_CORNER[1] * CELL
    portrait_note = (corner_left + (corner_width - note_size[0]) / 2, bottom + 16)
    sideways_top = point(0, SIDEWAYS_ROWS[0])[1]
    sideways_height = SIDEWAYS_ROWS[1] * CELL
    sideways_right = point(SIDEWAYS_RIGHT, 0)[0]
    views = {
        # With a strip of the travel map at the right edge: there is more that way.
        "landscape": {
            "x": (note_left + MAP_LEFT + MAP_WIDTH + PEEK) / 2,
            "y": (top + bottom) / 2,
            "width": MAP_LEFT + MAP_WIDTH + PEEK - note_left + 2 * VIEW_MARGIN,
            "height": bottom - top + 2 * VIEW_MARGIN,
        },
        "portrait": {
            "x": corner_left + corner_width / 2,
            "y": (corner_top + portrait_note[1] + PORTRAIT_NOTE_SHOWN) / 2,
            "width": corner_width,
            "height": portrait_note[1] + PORTRAIT_NOTE_SHOWN - corner_top,
        },
        "portrait_objects": {
            "sandbox-note-try": {"x": portrait_note[0], "y": portrait_note[1]},
        },
        # A small screen in landscape (a phone held sideways) is too low for the whole
        # map: it starts on the heroes' rows with the top of the note beside them, the
        # note moved down to that height.
        "small_landscape": {
            "x": (note_left - VIEW_MARGIN + sideways_right) / 2,
            "y": sideways_top + sideways_height / 2,
            "width": sideways_right - note_left + VIEW_MARGIN,
            "height": sideways_height,
        },
        "small_landscape_objects": {
            "sandbox-note-try": {"x": note_left, "y": sideways_top + 12},
        },
        # What a small screen leaves out: the things beside the heroes that move all the
        # time. Each costs a phone frames, also when nobody looks at it (``main.js``
        # gives the heroes the plain token frame there, for the same reason).
        "small_without": ["sandbox-marker-fire", "sandbox-marker-gate"],
    }
    return objects, views


def hero_sources():
    """The player characters' token sources."""
    health = {"value": FALLBACK_HERO_HEALTH, "max": FALLBACK_HERO_HEALTH}
    return [
        {
            "kind": KIND_CHARACTER,
            "id": index,
            "name": name,
            "image_url": None,
            "owner_user_id": PLAYER_ID,
            "health": dict(health),
        }
        for index, name in enumerate(
            (_("Arin Vale"), _("Mara Quill"), _("Tobin Ash")), start=1
        )
    ]


def foe_sources():
    """The foes' token sources."""
    return [
        {
            "kind": KIND_PLOT_FOE,
            "id": FOE_ID_OFFSET + index,
            "name": name,
            "image_url": None,
            "owner_user_id": None,
            "health": {"value": health, "max": health},
        }
        for index, (name, health) in enumerate(
            ((_("Ghoul"), 9), (_("Bandit"), 6), (_("Giant rat"), 4)), start=1
        )
    ]


def pet_source():
    """The heroes' companion."""
    return {
        "kind": KIND_PET,
        "id": PET_ID,
        "name": _("Hound"),
        "image_url": None,
        "owner_user_id": PLAYER_ID,
        "health": {"value": FALLBACK_PET_HEALTH, "max": FALLBACK_PET_HEALTH},
    }


def standin_sources(campaign, player, pictures):
    """The heroes, foes and pet as records of the stand-in host in ``campaign``
    (``player`` plays the heroes), shaped like ``hero_sources`` and the others.
    ``pictures(name)`` gives a token picture's URL."""
    from taflor_server.testing.standin.host import ref_of
    from taflor_server.testing.standin.models import Character, Foe, Pet, Plot

    def entry(record, kind, owner, health):
        return {
            "kind": kind,
            "id": record.pk,
            "ref": ref_of(record).as_dict(),
            "name": record.name,
            "image_url": record.token_image or None,
            "owner_user_id": owner,
            "health": health,
        }

    heroes = []
    for source in hero_sources():
        character = Character.objects.create(
            name=source["name"],
            campaign=campaign,
            player=player,
            token_image=pictures(source["name"]),
            health=FALLBACK_HERO_HEALTH,
            max_health=FALLBACK_HERO_HEALTH,
        )
        heroes.append(
            entry(character, KIND_CHARACTER, player.pk, dict(source["health"]))
        )
    plot = Plot.objects.create(name=_("The ruined hall"), campaign=campaign)
    foes = []
    for source in foe_sources():
        foe = Foe.objects.create(
            name=source["name"],
            plot=plot,
            token_image=pictures(source["name"]),
            health=source["health"]["max"],
        )
        foes.append(entry(foe, KIND_PLOT_FOE, None, dict(source["health"])))
    source = pet_source()
    pet = Pet.objects.create(
        name=source["name"],
        owner=Character.objects.get(pk=heroes[0]["id"]),
        token_image=pictures(source["name"]),
        health=FALLBACK_PET_HEALTH,
        max_health=FALLBACK_PET_HEALTH,
    )
    return heroes, foes, entry(pet, KIND_PET, player.pk, dict(source["health"]))
