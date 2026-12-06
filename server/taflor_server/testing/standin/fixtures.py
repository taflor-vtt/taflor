"""Worlds of the stand-in host for tests: a campaign table, a plot with its items, a master
plot. Use them in tests decorated with ``standin`` (``TABLE_HOST`` set to ``StandInHost``).

``create_table_world(test)`` sets on ``test``: ``gm``, ``player``, ``other_player``,
``stranger``, ``staff``; ``world``, ``campaign``, ``plot``, ``game``, ``table``;
``character`` and ``other_character`` (the players' characters), ``pet`` (of
``character``), ``vehicle`` (of ``other_character``), ``npc``, ``foe`` (a plot foe) and
``world_foe``.

``build_plot_table_world(test)`` adds the plot's items: ``handout`` (image and text),
``location`` (image), ``scene_foe`` (3 of ``foe``), and wiki pages ``city`` (image and text)
and ``market`` (text with wiki links).

``build_master_world(test)`` sets ``master`` (a master plot with ``editor``), its
``master_game`` and ``master_table``, ``master_npc`` and ``master_foe``.
"""

import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from taflor_server.models import Table
from taflor_server.testing.fixtures import make_game, make_user
from taflor_server.testing.standin.models import (
    Campaign,
    Character,
    Foe,
    Handout,
    Location,
    Pet,
    Plot,
    SceneFoe,
    ScopeLink,
    Vehicle,
    WikiPage,
    World,
)

STANDIN_HOST = "taflor_server.testing.standin.host.StandInHost"

#: Runs a test (class) against the stand-in host.
standin = override_settings(TABLE_HOST=STANDIN_HOST)


def image_file(size=(40, 20), name="picture.png", color="red"):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), "image/png")


def campaign_game(campaign, key=None):
    game = make_game(key=key, name=campaign.name)
    ScopeLink.objects.create(game=game, campaign=campaign)
    return game


def plot_game(plot, key=None):
    game = make_game(key=key, name=plot.name)
    ScopeLink.objects.create(game=game, plot=plot)
    return game


def create_table_world(test):
    test.gm = make_user("gm")
    test.player = make_user("player")
    test.other_player = make_user("other_player")
    test.stranger = make_user("stranger")
    test.staff = make_user("staff", is_staff=True)
    test.world = World.objects.create(name="Harbour world")
    test.campaign = Campaign.objects.create(
        name="Harbour campaign", gm=test.gm, world=test.world
    )
    test.plot = Plot.objects.create(name="The heist", campaign=test.campaign)
    test.game = campaign_game(test.campaign)
    test.table = Table.objects.create(game=test.game, name="Harbour")
    test.character = Character.objects.create(
        name="Mira",
        campaign=test.campaign,
        player=test.player,
        token_image="/media/mira.png",
        portrait="/media/mira-portrait.png",
        health=8,
        max_health=10,
        initiative_bonus=2,
        agility=3,
        luck=1,
    )
    test.other_character = Character.objects.create(
        name="Tor", campaign=test.campaign, player=test.other_player
    )
    test.pet = Pet.objects.create(name="Pip", owner=test.character, health=4)
    test.vehicle = Vehicle.objects.create(
        name="Cart", owner=test.other_character, width=2, length=3
    )
    test.npc = Character.objects.create(
        name="Innkeeper", plot=test.plot, token_image="/media/inn.png"
    )
    test.foe = Foe.objects.create(
        name="Wolf", plot=test.plot, tier=2, role="skirmisher", health=7, dexterity=2
    )
    test.world_foe = Foe.objects.create(
        name="Sea serpent", world=test.world, tier=3, role="brute", health=20
    )


def build_plot_table_world(test):
    create_table_world(test)
    test.handout = Handout.objects.create(
        plot=test.plot,
        name="Letter",
        image=image_file((120, 80), "letter.png"),
        text="Meet me at the docks.",
    )
    test.location = Location.objects.create(
        plot=test.plot, name="Docks", image=image_file((200, 100), "docks.png")
    )
    test.scene_foe = SceneFoe.objects.create(plot=test.plot, foe=test.foe, count=3)
    test.city = WikiPage.objects.create(
        world=test.world,
        title="Harbour city",
        text="A city by the sea.",
        image=image_file((800, 400), "city.png"),
    )
    test.market = WikiPage.objects.create(
        world=test.world,
        title="Market",
        text="Next to [[harbour-city|the harbour]] and [[the gate]].",
    )


def build_master_world(test):
    test.editor = make_user("editor")
    test.master = Plot.objects.create(name="Master heist", is_master=True)
    test.master.editors.add(test.editor)
    test.master_game = plot_game(test.master)
    test.master_table = Table.objects.create(game=test.master_game, name="Master")
    test.master_npc = Character.objects.create(name="Smuggler", plot=test.master)
    test.master_foe = Foe.objects.create(name="Guard", plot=test.master, health=9)
