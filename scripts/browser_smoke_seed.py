"""The data of the browser smoke (scripts/browser-smoke.sh), on a freshly migrated instance.

Runs in server/'s environment with the standalone settings. Setup is completed, and a game has a
game master, a player and a viewer, each an instance account with a password, and one table.
Prints what the smoke needs as JSON: the table's path and the three logins.
"""

import json
import secrets
import sys

import django

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.urls import reverse  # noqa: E402

from taflor_server import api  # noqa: E402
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

json.dump(
    {
        "table": reverse("table:detail", args=[table.pk]),
        "login": reverse("login"),
        "logins": logins,
    },
    sys.stdout,
)
sys.stdout.write("\n")
