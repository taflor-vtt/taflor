"""The combat and the rolls of the screenshots of the user guide (scripts/docs-shots.sh), run by
scripts/docs-shots.mjs once the pictures without them are made.

Runs in server/'s environment with the standalone settings, on the instance that
scripts/docs_shots_seed.py seeded. The three heroes and the wrecker of "The wreckers' cave" join a
combat, and each rolls initiative on their sheet, the wrecker's by the game master. Then Mara
Quill rolls a d20. The sheets roll as on the table, through the sheet's own view; only the dice
are fixed, so the pictures come out the same on every run: no critical, no fumble.
"""

import sys
from unittest import mock

import django

django.setup()

from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from taflor_server import api  # noqa: E402
from taflor_server.models import Table  # noqa: E402
from taflor_server.standalone.characters import views  # noqa: E402
from taflor_server.standalone.characters.models import Character  # noqa: E402

# What the d20 shows, roll by roll: initiative for Arin Vale, Mara Quill, Tobin Ash and the
# wrecker, then Mara Quill's d20 roll.
FACES = [11, 9, 14, 7, 13]


class Dice:
    """The `random` the sheet rolls with: each die shows the next of FACES."""

    def __init__(self, faces):
        self.faces = iter(faces)

    def randint(self, low, high):
        return next(self.faces)


table = Table.objects.get(name="The wreckers' cave")
game = table.game
characters = {
    character.name: character for character in Character.objects.filter(game=game)
}
order = ["Arin Vale", "Mara Quill", "Tobin Ash", "Wrecker"]
for name in order:
    (token,) = api.objects_with_source(characters[name].ref).filter(table=table)
    api.add_combatant(table, token.pk)

dice = Dice(FACES)
rolls = [(name, views.ROLL_INITIATIVE) for name in order] + [
    ("Mara Quill", views.ROLL_D20)
]
for name, roll in rolls:
    character = characters[name]
    client = Client(HTTP_HOST="localhost")
    # The players roll on their own sheets, the game master on the wrecker's.
    owner = character.owner or game.memberships.get(role="gm").user
    client.force_login(owner)
    with mock.patch.object(views.random, "SystemRandom", lambda: dice):
        answer = client.post(
            reverse("characters:sheet_roll", args=[game.key, character.pk]),
            {"roll": roll},
        )
    if answer.status_code != 302:
        sys.exit(f"docs-shots: the sheet of {name} answered {answer.status_code}")
