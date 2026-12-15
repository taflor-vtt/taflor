"""The data of the screenshots of the user guide (scripts/docs-shots.sh), on a freshly migrated
instance.

Runs in server/'s environment with the standalone settings. Setup is completed and an account
"maren" is the game master of "The Salt Coast", the demo's adventure (website/demo/scene.js): on
stormy nights someone hangs a lantern on the cliffs above Kesterby, and ships run onto the rocks.
Its table "The wreckers' cave" has the demo's sea cave as a battlemap, without fog yet:

- the three heroes on the jetty, each a character of a player (jonas, mira and pia), the wrecker
  by the lantern and Maud Garrow hidden in the tunnel; Bram the cooper waits in the library;
- a note left of the battlemap with two dice below it, a GM info pin by the tunnel, a measured
  bow shot, a path of boot prints out of the tunnel and two markers;
- right of the battlemap the demo's three pictures, framed, which a saved view shows.

Two more games fill the list of games, and two invites the game page. Prints what the script
needs as JSON: the logins, the pages' paths and the ids of the objects it works on.
"""

import io
import json
import secrets
import sys
from datetime import timedelta
from pathlib import Path

import django
from PIL import Image, ImageDraw, ImageFilter, ImageFont

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.base import ContentFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.urls import reverse  # noqa: E402
from django.utils import timezone  # noqa: E402

from taflor_server import api  # noqa: E402
from taflor_server.models import SavedView, TableObject  # noqa: E402
from taflor_server.standalone.characters.models import Character  # noqa: E402
from taflor_server.standalone.games.views import create_game  # noqa: E402
from taflor_server.standalone.models import (  # noqa: E402
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    Invite,
    Membership,
)
from taflor_server.standalone.setup import state  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "website" / "demo" / "img"
SERIF = ROOT / "server/taflor_server/static/taflor_ui/fonts/source-serif-4.woff2"

# The battlemap as in the demo: 20 × 14 cells of 64, its centre at 0, 0.
CELL = 64
COLUMNS, ROWS = 20, 14
LEFT, TOP = -COLUMNS * CELL / 2, -ROWS * CELL / 2
RIGHT, BOTTOM = -LEFT, -TOP


def cell(column, row):
    """The world point of a place on the battlemap, in cells from its top left corner."""
    return LEFT + column * CELL, TOP + row * CELL


def portrait(name, colour):
    """A character's picture, drawn here so it is ours to publish: the first letter of `name`
    in a serif on a ground of `colour` with a faint woven pattern and a vignette."""
    size = 256
    ground = Image.new("RGB", (size, size), colour)
    draw = ImageDraw.Draw(ground)
    lighter = tuple(min(255, int(c * 1.25) + 12) for c in colour)
    for offset in range(-size, size, 22):
        draw.line([(offset, 0), (offset + size, size)], fill=lighter, width=3)
        draw.line([(offset + size, 0), (offset, size)], fill=lighter, width=3)
    ground = ground.filter(ImageFilter.GaussianBlur(1.2))
    shade = Image.new("L", (size, size), 0)
    ImageDraw.Draw(shade).ellipse((-60, -60, size + 60, size + 60), fill=255)
    shade = shade.filter(ImageFilter.GaussianBlur(40))
    ground = Image.composite(
        ground, Image.new("RGB", (size, size), (12, 14, 18)), shade
    )
    font = ImageFont.truetype(str(SERIF), 170)
    try:
        font.set_variation_by_axes([700])
    except OSError:
        pass
    draw = ImageDraw.Draw(ground)
    draw.text(
        (size / 2 + 3, size / 2 + 5), name[0], font=font, fill=(10, 10, 12), anchor="mm"
    )
    draw.text(
        (size / 2, size / 2), name[0], font=font, fill=(244, 234, 210), anchor="mm"
    )
    data = io.BytesIO()
    ground.save(data, "PNG")
    return ContentFile(data.getvalue(), name=f"{name.split()[0].lower()}.png")


def character(owner, name, health, bonus, colour):
    made = Character(
        game=game,
        owner=owner,
        name=name,
        health=health,
        health_max=health,
        initiative_bonus=bonus,
    )
    made.image.save(f"{name}.png", portrait(name, colour), save=False)
    made.save()
    return made


state.complete()
User = get_user_model()
password = secrets.token_urlsafe(16)
gm = User.objects.create_user("maren", password=password, is_superuser=True)
logins = {"gm": {"username": gm.username, "password": password}}

game = create_game("The Salt Coast")
Membership.objects.create(game=game, user=gm, role=ROLE_GM)
heroes = []
for name, hero, health, bonus, colour in (
    ("jonas", "Arin Vale", 14, 2, (38, 92, 112)),
    ("mira", "Mara Quill", 11, 3, (112, 52, 40)),
    ("pia", "Tobin Ash", 16, 1, (70, 96, 48)),
):
    player_password = secrets.token_urlsafe(16)
    player = User.objects.create_user(name, password=player_password)
    logins[name] = {"username": name, "password": player_password}
    Membership.objects.create(game=game, user=player, role=ROLE_PLAYER)
    heroes.append(character(player, hero, health, bonus, colour))
wrecker = character(None, "Wrecker", 9, 1, (66, 70, 78))
maud = character(None, "Maud Garrow", 12, 2, (84, 50, 104))
character(None, "Bram the cooper", 8, 0, (110, 84, 44))
# The list of games: The Salt Coast was played three hours ago, Hollow Crown two days ago, and in
# Ashen Road, not played yet, maren is a player.
now = timezone.now()
game.cover_art, game.played_at = "sea", now - timedelta(hours=3, minutes=10)
game.save(update_fields=["cover_art", "played_at"])
hollow = create_game("Hollow Crown")
hollow.cover_art, hollow.played_at = "fantasy", now - timedelta(days=2, hours=1)
hollow.save(update_fields=["cover_art", "played_at"])
Membership.objects.create(game=hollow, user=gm, role=ROLE_GM)
ashen = create_game("Ashen Road")
ashen.cover_art = "horror"
ashen.save(update_fields=["cover_art"])
Membership.objects.create(game=ashen, user=gm, role=ROLE_PLAYER)

# Two invites of The Salt Coast: one for players, three uses, and one for viewers for a week.
invite, invite_token = Invite.create(game, role=ROLE_PLAYER, max_uses=3, created_by=gm)
Invite.create(game, role=ROLE_VIEWER, expires_at=now + timedelta(days=7), created_by=gm)

# The new table lays out the players' tokens and the welcome notes (StandaloneHost). The notes go,
# the tokens move onto the jetty.
with transaction.atomic():
    table = api.create_table(game, "The wreckers' cave", gm)
TableObject.objects.filter(table=table, kind=TableObject.KIND_NOTE).delete()
tokens = {
    token.source["id"]: token
    for token in TableObject.objects.filter(table=table, kind=TableObject.KIND_TOKEN)
}
for index, hero in enumerate(heroes):
    x, y = cell(11.5 + index, 7.5)
    api.update_object(table, str(tokens[str(hero.pk)].pk), {"x": x - 32, "y": y - 32})

battlemap = api.create_file_object(
    table,
    gm,
    (DEMO / "sea-cave.webp").read_bytes(),
    "image/webp",
    0,
    0,
    name="The wreckers' cave",
    kind=TableObject.KIND_MAP,
    fields={
        "width": COLUMNS * CELL,
        "height": ROWS * CELL,
        "data": {
            "grid": {
                "enabled": True,
                "size": CELL,
                "offsetX": 0,
                "offsetY": 0,
                "color": "#000000",
                "opacity": 0.3,
                "unit": "m",
                "amount": 1.5,
                "snap": True,
            },
        },
    },
)

# The demo's pictures right of the battlemap, top to bottom, the last one level with the jetty.
PICTURE_WIDTH, PICTURE_HEIGHT, PICTURE_GAP = 420, 280, 28
picture_left = RIGHT + 200
last_top = cell(0, 7.1)[1] - PICTURE_HEIGHT / 2
pictures = []
for index, (file, name) in enumerate(
    (
        ("kesterby", "Kesterby"),
        ("false-light", "The lantern on the cliff"),
        ("cave-mouth", "The stair to the cave"),
    )
):
    top = last_top - (2 - index) * (PICTURE_HEIGHT + PICTURE_GAP)
    pictures.append(
        api.create_file_object(
            table,
            gm,
            (DEMO / f"{file}.webp").read_bytes(),
            "image/webp",
            picture_left + PICTURE_WIDTH / 2,
            top + PICTURE_HEIGHT / 2,
            name=name,
            fields={
                "width": PICTURE_WIDTH,
                "height": PICTURE_HEIGHT,
                "data": {"imageFrame": "image-frames:wood"},
            },
        )
    )

NOTE = (
    "## The Salt Coast\n\n"
    "Session 3: the wreckers' cave.\n"
    "Who hangs the false light on the cliffs above Kesterby?"
)
GM_INFO = (
    "Maud Garrow waits in the tunnel with a loaded crossbow. When a hero picks up the "
    "lantern on the hatch cover, **she shoots** and runs up the tunnel to the clifftop.\n\n"
    "- Her token is hidden until she steps out.\n"
    "- Bram the cooper buys what the wreckers find."
)
NOTE_WIDTH = 300
note_left = LEFT - 40 - NOTE_WIDTH
shot_from, shot_to = cell(11.5, 7.5), cell(7.5, 5.5)
shot_length = (
    (shot_to[0] - shot_from[0]) ** 2 + (shot_to[1] - shot_from[1]) ** 2
) ** 0.5
shot_angle = -153.43  # atan2 of the line, in degrees
specs = [
    {
        "kind": api.KIND_NOTE,
        "name": "The Salt Coast",
        "x": note_left,
        "y": TOP + 40,
        "width": NOTE_WIDTH,
        "height": 150,
        "data": {"text": NOTE, "style": "papers:sticky"},
    },
    {
        "kind": api.KIND_DIE,
        "x": note_left + 100,
        "y": TOP + 270,
        "data": {"sides": 20, "value": 17, "skin": "dice-skins:bronze"},
    },
    {
        "kind": api.KIND_DIE,
        "x": note_left + 200,
        "y": TOP + 270,
        "data": {"sides": 6, "value": 4},
    },
    {
        "kind": api.KIND_GMINFO,
        "name": "Maud in the tunnel",
        "x": cell(7.1, 12.5)[0],
        "y": cell(7.1, 12.5)[1],
        "data": {"text": GM_INFO, "icon": "danger"},
    },
    {
        "kind": api.KIND_MEASURE,
        "name": "Bow shot",
        "x": (shot_from[0] + shot_to[0]) / 2 - shot_length / 2,
        "y": (shot_from[1] + shot_to[1]) / 2 - 4,
        "width": shot_length,
        "height": 8,
        "rotation": shot_angle,
        "data": {"shape": "line", "color": "#5fb3d9"},
    },
    {
        "kind": api.KIND_MARKER,
        "x": cell(2.4, 9.4)[0],
        "y": cell(2.4, 9.4)[1],
        "width": 64,
        "height": 64,
        "data": {"group": "position", "style": "markers:treasure"},
    },
    {
        "kind": api.KIND_MARKER,
        "x": cell(16.6, 5.3)[0],
        "y": cell(16.6, 5.3)[1],
        "width": 64,
        "height": 64,
        "data": {"group": "position", "style": "markers:waypoint"},
    },
]
# Boot prints from the tunnel past the hatch cover to the jetty, as the pen tool draws them: nodes
# in the path's box, smooth with automatic handles.
route = [
    cell(6.3, 10.6),
    cell(7.2, 9.8),
    cell(8.6, 9.3),
    cell(9.9, 8.7),
    cell(10.9, 8.2),
]
pad = 8
box_left = min(x for x, _ in route) - pad
box_top = min(y for _, y in route) - pad
nodes = []
for index, (x, y) in enumerate(route):
    before = route[index - 1] if index else None
    after = route[index + 1] if index + 1 < len(route) else None
    handles = (None, None)
    if before and after:
        dx, dy = (after[0] - before[0]) / 6, (after[1] - before[1]) / 6
        handles = ([round(-dx, 2), round(-dy, 2)], [round(dx, 2), round(dy, 2)])
    nodes.append(
        {
            "x": x - box_left,
            "y": y - box_top,
            "in": handles[0],
            "out": handles[1],
            "type": "smooth",
        }
    )
specs.append(
    {
        "kind": api.KIND_PATH,
        "name": "Maud's way to the boat",
        "x": box_left,
        "y": box_top,
        "width": max(x for x, _ in route) + pad - box_left,
        "height": max(y for _, y in route) + pad - box_top,
        "data": {
            "nodes": nodes,
            "closed": False,
            "style": "paths:dotted",
            "end": "paths:arrow",
            "color": "#b03a2e",
            "width": 6,
        },
    }
)
note, d20, d6, gminfo, measure, treasure, waypoint, path = api.create_objects(
    table, specs, user=gm
)

wrecker_token, maud_token = api.create_objects(
    table,
    [
        {
            "kind": api.KIND_TOKEN,
            "source": wrecker.ref.as_dict(),
            "x": cell(7.5, 5.5)[0],
            "y": cell(7.5, 5.5)[1],
        },
        {
            "kind": api.KIND_TOKEN,
            "source": maud.ref.as_dict(),
            "x": cell(5.4, 13.1)[0],
            "y": cell(5.4, 13.1)[1],
            "hidden": True,
        },
    ],
    user=gm,
)

# The table opens on the note and the battlemap. The game master saved two views.
whole = {"x": (note_left + RIGHT) / 2, "y": 0, "scale": 0.8}
table.start_view = whole
table.save(update_fields=["start_view"])
way_x = picture_left + PICTURE_WIDTH / 2 - 60
SavedView.objects.create(
    table=table, user=gm, key="cave", name="The whole cave", position=0, **whole
)
SavedView.objects.create(
    table=table,
    user=gm,
    key="way",
    name="The way down",
    position=1,
    x=way_x,
    y=last_top - 140,
    scale=0.8,
)

json.dump(
    {
        "login": reverse("login"),
        "logins": logins,
        "home": reverse("games:home"),
        "game": reverse("games:game", args=[game.key]),
        "characters": reverse("characters:list", args=[game.key]),
        "invite": reverse("invites:follow", args=[invite_token]),
        "game_login": reverse("accounts:login", kwargs={"game": game.key}),
        "table": reverse("table:detail", args=[table.pk]),
        "battlemap": str(battlemap.pk),
        "pictures": [str(picture.pk) for picture in pictures],
        "heroes": [str(tokens[str(hero.pk)].pk) for hero in heroes],
        "hero_names": [hero.name for hero in heroes],
        "wrecker": str(wrecker_token.pk),
        "maud": str(maud_token.pk),
        "note": str(note.pk),
        "d20": str(d20.pk),
        "d6": str(d6.pk),
        "gminfo": str(gminfo.pk),
        "measure": str(measure.pk),
        "treasure": str(treasure.pk),
        "waypoint": str(waypoint.pk),
        "path": str(path.pk),
        # A point on the path's line, in its box: where a click selects it.
        "path_point": [nodes[2]["x"] / path.width, nodes[2]["y"] / path.height],
    },
    sys.stdout,
)
sys.stdout.write("\n")
