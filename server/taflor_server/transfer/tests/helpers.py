"""A game to export: the ``pbta`` documents game with a table holding a map with fog, a
token linked to an actor, a marker, a note, a combat and files, and people on it."""

import io
import json
import shutil
import tempfile
import zipfile
from dataclasses import replace

from django.core.files.base import ContentFile
from django.test import override_settings
from PIL import Image

from taflor_server import fog, protocol
from taflor_server.documents.tests.helpers import GM, DocumentsMixin, character
from taflor_server.locks import Lock
from taflor_server.models import Combat, Combatant, PluginRecord, TableObject
from taflor_server.testing.fixtures import make_object
from taflor_server.uploads import save_file

SHA = "ab" * 32


def explored_mask():
    """The explored fog of the 800 × 600 map: its top left 200 × 200 px."""
    mask = fog.Mask.for_box(800, 600)
    for row in range(64):
        mask.bits |= ((1 << 64) - 1) << (row * mask.cols)
    return mask.encode()


EXPLORED = explored_mask()


def png(color=(200, 40, 40), size=(8, 6)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def read_archive(data):
    """``{name: bytes}`` of a zip archive."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def parts(files):
    """The archive's JSON files, parsed."""
    return {
        name: json.loads(content)
        for name, content in files.items()
        if name.endswith(".json")
    }


class GameMixin(DocumentsMixin):
    """``self.game`` (system ``pbta``) with documents, a table and files, the people's emails
    set, so a test can look for them in an archive."""

    @classmethod
    def setUpTestData(cls):
        cls.make_people()
        for user in (cls.gm, cls.alice, cls.bob, cls.viewer):
            user.email = f"{user.username}@mail.example"
            user.save()

    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        self.media_root = media
        self.enterContext(override_settings(MEDIA_ROOT=media))
        # Installed plugins carry a real sha256.
        self.locks[self.game.pk] = Lock(
            members=[replace(m, sha256=SHA) for m in self.locks[self.game.pk].members],
            game_pk=self.game.pk,
        )
        self.named_locks["main"] = self.locks[self.game.pk]

    def install_records(self):
        """``PluginRecord`` rows for ``pbta`` and ``clocks``, as installed for the instance, and
        their lock under the name ``main`` (``settings["test-lock"]``)."""
        for plugin_id, manifest in self.manifests.items():
            PluginRecord.objects.create(
                plugin_id=plugin_id,
                version=manifest["version"],
                kind=manifest["kind"],
                tier="iframe",
                sha256=SHA,
                manifest=manifest,
                source={"type": "zip"},
            )

    def build(self):
        """The game's content; the records by name."""
        game = self.game
        game.settings = {"clock-size": 6, "test-lock": "main"}
        game.public_view = True
        game.cover_art = "sea"
        game.save()
        rook = self.create(name="Rook", data=character(harm=2, look="pale"))
        save_file(rook.image, "rook.png", ContentFile(png()))
        move = self.create(
            name="Go aggro",
            type="item",
            subtype="move",
            data={"text": "roll+hard"},
            parent=rook.pk,
        )
        note = self.create(
            name="Clock", type="plugin-state", subtype="notes", data={"ticks": 3}
        )
        self.set_access(self.gm, GM, rook.pk, owner=self.alice.pk, default_access=1)
        table = game.tables.create(
            name="Harbour",
            background_color="#123456",
            settings={"cursors": False},
            start_view={"x": 1, "y": 2, "scale": 1.5},
        )
        save_file(table.cloth_image, "cloth.png", ContentFile(png((0, 0, 200))))
        battlemap = make_object(
            table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            name="Docks",
            width=800,
            height=600,
            data={"grid": {"size": 50}, "fog": {"enabled": True}},
            fog_explored=EXPLORED,
            fogged=True,
            created_by=self.gm,
        )
        save_file(battlemap.file, "docks.png", ContentFile(png((10, 120, 10))))
        token = make_object(
            table,
            kind=TableObject.KIND_TOKEN,
            name="Rook",
            x=100,
            y=50,
            data={"health": {"value": 2, "max": 6}, "conditions": ["prone"]},
            source={"provider": "docs", "kind": "actor", "id": str(rook.pk)},
            controlled_by=[self.alice],
            created_by=self.alice,
        )
        foe = make_object(
            table,
            kind=TableObject.KIND_TOKEN,
            name="Foe",
            hidden=True,
            source={"provider": "fake", "kind": "npc", "id": "7"},
        )
        marker = make_object(
            table,
            kind=TableObject.KIND_MARKER,
            layer=TableObject.LAYER_TOKENS,
            width=protocol.MARKER_SIZE,
            height=protocol.MARKER_SIZE,
            data={
                "group": "position",
                "style": protocol.marker_styles()["position"][0],
                "color": "#ff0000",
            },
            created_by=self.bob,
        )
        combat = Combat.objects.create(table=table, round=2, started=True)
        Combatant.objects.create(
            combat=combat, token=token, initiative=12, tiebreak=1, joined_round=1
        )
        combat.active = Combatant.objects.create(
            combat=combat, token=foe, initiative=None, tiebreak=0, joined_round=2
        )
        combat.save()
        return {
            "rook": rook,
            "move": move,
            "note": note,
            "table": table,
            "map": battlemap,
            "token": token,
            "foe": foe,
            "marker": marker,
        }
