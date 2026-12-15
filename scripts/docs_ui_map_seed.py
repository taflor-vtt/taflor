"""The data of the screenshots of "What changes where" (scripts/docs-ui-map.sh), on a freshly
migrated instance.

Runs in server/'s environment with the standalone settings. Setup is completed, the docs' example
plugins lantern and pbta-system are installed from docs/examples/plugins, and an account "maren"
is the game master of two games:

- "Harbour", of the bundled system standard, which has no sheets: three players' characters,
  whose tokens the new table lays out, an NPC, the sandbox battlemap, a note, markers, a path and
  a die. lantern is on in it.
- "Moves", whose system is pbta-system, with an empty table: its sheets come from the system.

Prints what the script needs as JSON: the login, the two tables' paths and the ids of the objects
it opens menus on.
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
BATTLEMAP = (
    Path(__file__).resolve().parent.parent
    / "server/taflor_server/static/table/sandbox/battlemap.jpg"
)

state.complete()
for plugin in ("lantern", "pbta-system"):
    staged = services.install(
        {"type": "folder", "path": str(EXAMPLES / plugin)}, actor=OPERATOR
    )
    services.commit(staged, actor=OPERATOR, trust_code=True)

password = secrets.token_urlsafe(16)
User = get_user_model()
gm = User.objects.create_user("maren", password=password, is_superuser=True)

harbour = create_game("Harbour")
Membership.objects.create(game=harbour, user=gm, role=ROLE_GM)
services.enable(harbour, "lantern", actor=OPERATOR)
for name, character in (("ilka", "Ilka"), ("tomas", "Tomas"), ("wren", "Wren")):
    player = User.objects.create_user(name, password=secrets.token_urlsafe(16))
    Membership.objects.create(game=harbour, user=player, role=ROLE_PLAYER)
    Character.objects.create(
        game=harbour, owner=player, name=character, health=18, health_max=24
    )
npc = Character.objects.create(
    game=harbour, name="Harbour master", health=30, health_max=30
)

# The new table lays out the players' tokens and the welcome notes (StandaloneHost). The notes go:
# the screenshots show the seeded objects.
with transaction.atomic():
    table = api.create_table(harbour, "The harbour", gm)
TableObject.objects.filter(table=table, kind=TableObject.KIND_NOTE).delete()
tokens = list(TableObject.objects.filter(table=table, kind=TableObject.KIND_TOKEN))
for index, token in enumerate(tokens):
    api.update_object(table, str(token.pk), {"x": -260 + index * 110, "y": 60})

battlemap = api.create_file_object(
    table,
    gm,
    BATTLEMAP.read_bytes(),
    "image/jpeg",
    0,
    0,
    name="Harbour",
    kind=TableObject.KIND_MAP,
    fields={"width": 1280, "height": 896},
)
objects = api.create_objects(
    table,
    [
        {
            "kind": api.KIND_TOKEN,
            "source": npc.ref.as_dict(),
            "x": 250,
            "y": -120,
        },
        {
            "kind": api.KIND_NOTE,
            "name": "Tide table",
            "x": 380,
            "y": 60,
            "width": 220,
            "height": 150,
            "data": {
                "text": "High tide at dusk.\nThe smugglers land at the north pier.",
                "style": "papers:sticky",
            },
        },
        {
            "kind": api.KIND_MARKER,
            "x": -120,
            "y": -200,
            "width": 64,
            "height": 64,
            "data": {"group": "position", "style": "markers:pin"},
        },
        {
            "kind": api.KIND_MARKER,
            "x": 90,
            "y": 180,
            "width": 140,
            "height": 140,
            "data": {"group": "effect", "style": "markers:fire"},
        },
        {
            "kind": api.KIND_PATH,
            "x": -420,
            "y": -260,
            "width": 300,
            "height": 160,
            "data": {
                "nodes": [{"x": 0, "y": 160}, {"x": 140, "y": 40}, {"x": 300, "y": 0}],
                "style": "paths:dotted",
                "end": "paths:arrow",
                "color": "#b03a2e",
                "width": 6,
            },
        },
        {
            "kind": api.KIND_DIE,
            "x": 420,
            "y": 300,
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
    },
    sys.stdout,
)
sys.stdout.write("\n")
