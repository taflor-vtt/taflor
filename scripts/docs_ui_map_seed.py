"""The data of the screenshots of "What changes where" and of two tutorials
(scripts/docs-ui-map.sh), on a freshly migrated instance.

Runs in server/'s environment with the standalone settings. Setup is completed, the docs' example
plugins lantern, pbta-system, clocks and sea-patterns are installed from docs/examples/plugins,
and an account "maren" is the game master of three games:

- "Kesterby", of the bundled system standard, which has no sheets: three players' characters,
  whose tokens the new table lays out, an NPC, the demo's battlemap of a sea cave
  (website/demo/img/sea-cave.webp), a note, markers, a path and a die. lantern is on in it.
- "Moves", whose system is pbta-system, with a table that has only the sea cave: its sheets come
  from the system.
- "Wreckers", for the pictures of two tutorials: the sea cave and a clock of the example
  clocks, half filled. clocks and the content plugin sea-patterns are on in it. clocks needs
  its server extension clocks_table, which scripts/docs-ui-map.sh loads.

Prints what the script needs as JSON: the login, the three tables' paths and the ids of the
objects it opens menus on.
"""

import json
import secrets
import sys
from pathlib import Path

import django

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.urls import reverse  # noqa: E402

from taflor_server import api  # noqa: E402
from taflor_server.installs import services  # noqa: E402
from taflor_server.installs.services import OPERATOR  # noqa: E402
from taflor_server.models import TableObject  # noqa: E402
from taflor_server.standalone.characters.models import Character  # noqa: E402
from taflor_server.standalone.games.views import create_game  # noqa: E402
from taflor_server.standalone.models import ROLE_GM, ROLE_PLAYER, Membership  # noqa: E402
from taflor_server.standalone.setup import state  # noqa: E402

EXAMPLES = Path(__file__).resolve().parent.parent / "docs" / "examples" / "plugins"
BATTLEMAP = Path(__file__).resolve().parent.parent / "website/demo/img/sea-cave.webp"
#: The battlemap's size on the table: 20 × 14 cells of 64 px, centred on 0, 0.
MAP_WIDTH, MAP_HEIGHT, CELL = 1280, 896, 64


def cell(column, row):
    """The table point of the battlemap's cell ``column``, ``row``, counted from its top left."""
    return -MAP_WIDTH / 2 + column * CELL, -MAP_HEIGHT / 2 + row * CELL


def at(column, row):
    """An object's ``x`` and ``y`` at the cell ``column``, ``row``."""
    x, y = cell(column, row)
    return {"x": x, "y": y}


state.complete()
for plugin in ("lantern", "pbta-system", "clocks", "sea-patterns"):
    staged = services.install(
        {"type": "folder", "path": str(EXAMPLES / plugin)}, actor=OPERATOR
    )
    services.commit(staged, actor=OPERATOR, trust_code=True)

password = secrets.token_urlsafe(16)
User = get_user_model()
gm = User.objects.create_user("maren", password=password, is_superuser=True)

harbour = create_game("Kesterby")
Membership.objects.create(game=harbour, user=gm, role=ROLE_GM)
services.enable(harbour, "lantern", actor=OPERATOR)
for name, character in (("ilka", "Ilka"), ("tomas", "Tomas"), ("wren", "Wren")):
    player = User.objects.create_user(name, password=secrets.token_urlsafe(16))
    Membership.objects.create(game=harbour, user=player, role=ROLE_PLAYER)
    Character.objects.create(
        game=harbour, owner=player, name=character, health=18, health_max=24
    )
npc = Character.objects.create(game=harbour, name="Maud", health=30, health_max=30)

# The new table lays out the players' tokens and the welcome notes (StandaloneHost). The notes go:
# the screenshots show the seeded objects.
with transaction.atomic():
    table = api.create_table(harbour, "The sea cave", gm)
TableObject.objects.filter(table=table, kind=TableObject.KIND_NOTE).delete()
tokens = list(TableObject.objects.filter(table=table, kind=TableObject.KIND_TOKEN))
# The players' characters on the jetty.
for index, token in enumerate(tokens):
    x, y = cell(10.4 + index * 1.4, 6.5)
    api.update_object(table, str(token.pk), {"x": x, "y": y})


def add_battlemap(table):
    """The sea cave on ``table``, centred on 0, 0."""
    return api.create_file_object(
        table,
        gm,
        BATTLEMAP.read_bytes(),
        "image/webp",
        0,
        0,
        name="Sea cave",
        kind=TableObject.KIND_MAP,
        fields={"width": MAP_WIDTH, "height": MAP_HEIGHT},
    )


battlemap = add_battlemap(table)
# Maud by the nets, a note on the sea, a pin on the boat, a fire between the hatch and the
# jetty, the way in from the tunnel and a die on the water by the boat.
way = [cell(6.0, 10.6), cell(4.7, 8.9), cell(4.9, 6.0)]
way_left, way_top = min(x for x, _ in way), min(y for _, y in way)
objects = api.create_objects(
    table,
    [
        {
            "kind": api.KIND_TOKEN,
            "source": npc.ref.as_dict(),
            **at(7.3, 4.6),
        },
        {
            "kind": api.KIND_NOTE,
            "name": "Tide table",
            **at(15.6, 0.4),
            "width": 220,
            "height": 150,
            "data": {
                "text": "High tide at dusk.\nThe wreckers' boat comes in at the jetty.",
                "style": "papers:sticky",
            },
        },
        {
            "kind": api.KIND_MARKER,
            **at(17.0, 6.0),
            "width": 64,
            "height": 64,
            "data": {"group": "position", "style": "markers:pin"},
        },
        {
            "kind": api.KIND_MARKER,
            **at(7.7, 7.0),
            "width": 140,
            "height": 140,
            "data": {"group": "effect", "style": "markers:fire"},
        },
        {
            "kind": api.KIND_PATH,
            "x": way_left,
            "y": way_top,
            "width": max(x for x, _ in way) - way_left,
            "height": max(y for _, y in way) - way_top,
            "data": {
                "nodes": [{"x": x - way_left, "y": y - way_top} for x, y in way],
                "style": "paths:dotted",
                "end": "paths:arrow",
                "color": "#b03a2e",
                "width": 6,
            },
        },
        {
            "kind": api.KIND_DIE,
            **at(16.1, 4.0),
            "width": 64,
            "height": 64,
            "data": {"sides": 20, "value": 17},
        },
    ],
    user=gm,
)

moves = create_game("Moves", system="pbta-system")
Membership.objects.create(game=moves, user=gm, role=ROLE_GM)
with transaction.atomic():
    moves_table = api.create_table(moves, "Moves", gm)
TableObject.objects.filter(table=moves_table, kind=TableObject.KIND_NOTE).delete()
add_battlemap(moves_table)

wreckers = create_game("Wreckers")
Membership.objects.create(game=wreckers, user=gm, role=ROLE_GM)
for plugin in ("clocks", "sea-patterns"):
    services.enable(wreckers, plugin, actor=OPERATOR)
with transaction.atomic():
    wreckers_table = api.create_table(wreckers, "The sea cave", gm)
TableObject.objects.filter(table=wreckers_table, kind=TableObject.KIND_NOTE).delete()
wreckers_map = add_battlemap(wreckers_table)
# High on the sand, so that its context menu ends above the bar.
clock = api.create_object(
    wreckers_table,
    gm,
    "clocks:clock",
    {
        **at(6.8, 1.4),
        "width": 128,
        "height": 128,
        "data": {"segments": 6, "filled": 3},
    },
)

json.dump(
    {
        "login": reverse("login"),
        "username": gm.username,
        "password": password,
        "table": reverse("table:detail", args=[table.pk]),
        "system_table": reverse("table:detail", args=[moves_table.pk]),
        "battlemap": str(battlemap.pk),
        "token": str(tokens[0].pk),
        "note": str(objects[1].pk),
        "pin": str(objects[2].pk),
        "fire": str(objects[3].pk),
        "path": str(objects[4].pk),
        "die": str(objects[5].pk),
        "wreckers_table": reverse("table:detail", args=[wreckers_table.pk]),
        "wreckers_map": str(wreckers_map.pk),
        "clock": str(clock.pk),
    },
    sys.stdout,
)
sys.stdout.write("\n")
