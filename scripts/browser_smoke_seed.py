"""The data of the browser smoke (scripts/browser-smoke.sh), on a freshly migrated instance.

Runs in server/'s environment with the standalone settings. Setup is completed, and a game has a
game master, a player and a viewer, each an instance account with a password, one table for the
note and a second one with two markers and a prop on the map layer. Prints what the smoke needs as
JSON: the tables' paths, the three logins and the ids of the markers and the prop.
"""

import json
import secrets
import sys

import django

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.urls import reverse  # noqa: E402

from taflor_server import api  # noqa: E402
from taflor_server.models import TableObject, TableProp  # noqa: E402
from taflor_server.standalone.games.views import create_game  # noqa: E402
from taflor_server.standalone.models import (  # noqa: E402
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    Membership,
)
from taflor_server.standalone.setup import state  # noqa: E402

state.complete()
game = create_game("Smoke")
logins = {}
users = {}
for name, role in (("gm", ROLE_GM), ("player", ROLE_PLAYER), ("viewer", ROLE_VIEWER)):
    password = secrets.token_urlsafe(16)
    user = get_user_model().objects.create_user(
        f"smoke-{name}", password=password, is_superuser=name == "gm"
    )
    Membership.objects.create(game=game, user=user, role=role)
    users[name] = user
    logins[name] = {"username": user.username, "password": password}
table = api.create_table(game, "Smoke table", users["gm"])
boxless_table = api.create_table(game, "Smoke markers and props", users["gm"])
TableProp.objects.create(
    identifier="smoke-lamp",
    names={"en": "Lamp"},
    procedural=TableProp.PROCEDURAL_LAMP,
)
boxless = [
    TableObject.objects.create(
        table=boxless_table,
        kind="markers:marker",
        x=-200,
        y=-100,
        width=64,
        height=64,
        data={"group": "position", "style": "markers:pin"},
    ),
    TableObject.objects.create(
        table=boxless_table,
        kind="markers:marker",
        x=100,
        y=0,
        width=120,
        height=120,
        data={"group": "effect", "style": "markers:fire"},
    ),
    # On the map layer a prop's box once got a battlemap's halo.
    TableObject.objects.create(
        table=boxless_table,
        kind="prop",
        layer="map",
        x=-200,
        y=150,
        width=160,
        height=160,
        data={"prop": "smoke-lamp"},
    ),
]

json.dump(
    {
        "table": reverse("table:detail", args=[table.pk]),
        "login": reverse("login"),
        "logins": logins,
        "boxless_table": reverse("table:detail", args=[boxless_table.pk]),
        "boxless": [str(boxless_object.pk) for boxless_object in boxless],
    },
    sys.stdout,
)
sys.stdout.write("\n")
