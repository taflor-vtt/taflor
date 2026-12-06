"""Frames around single images and battlemaps (``data.imageFrame``)."""

import json
import re
from pathlib import Path

from django.test import SimpleTestCase, TestCase

from taflor_server import protocol
from taflor_server.api import clone_table
from taflor_server.labels import table_labels
from taflor_server.models import TableObject
from taflor_server.protocol import (
    GM_FIELDS,
    ProtocolError,
    clean_image_frame,
    clean_patch,
    image_frames,
)
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import create_table_world, has_message, plugin_ids

ROOT = Path(__file__).resolve().parent.parent
SEA_PACK = ROOT / "plugins" / "sea-pack"
PLUGIN = ROOT / "plugins" / "image-frames"


class ImageFrameValidationTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_frames_are_cleaned_refused_and_kept_by_clones(self):
        cleaned = clean_patch(
            self.table,
            {
                "data": {
                    "imageFrame": "image-frames:neon",
                    "effect": None,
                    "grid": {"size": 64},
                }
            },
            GM_FIELDS,
        )

        self.assertEqual(
            cleaned["data"],
            {"imageFrame": "image-frames:neon", "effect": None, "grid": {"size": 64}},
        )
        with self.assertRaises(ProtocolError):
            clean_patch(self.table, {"data": {"imageFrame": "velvet"}}, GM_FIELDS)

        # Every frame is accepted.
        self.assertEqual(len(set(image_frames())), 30)
        for name in image_frames():
            with self.subTest(name=name):
                self.assertEqual(clean_image_frame(name), name)

        # None removes the frame.
        self.assertIsNone(clean_image_frame(None))

        # Unknown and non string frames are refused.
        for value in (
            "",
            "Wood",
            "velvet",
            "classic",
            1,
            True,
            ["wood"],
            {"name": "wood"},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                clean_image_frame(value)

        # Cloned tables keep image frames.
        TableObject.objects.create(
            table=self.table,
            kind="map",
            layer="map",
            data={"imageFrame": "image-frames:iron"},
        )

        copy = clone_table(self.table, self.game)

        self.assertEqual(
            copy.tableobject_set.get(kind="map").data["imageFrame"], "image-frames:iron"
        )


class ImageFrameClientTests(SimpleTestCase):
    """The client's frames follow ``image_frames()``: the image-frames plugin's
    (its manifest) and sea-pack's seafaring ones under its prefix (D18)."""

    def test_the_server_knows_the_plugins_and_the_cores_frames_with_their_labels(self):
        manifest = json.loads(
            (PLUGIN / "table-plugin.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            image_frames(),
            (
                *(
                    f"image-frames:{name}"
                    for name in manifest["contributes"]["imageFrames"]
                ),
                *plugin_ids("sea-pack", "imageFrames"),
            ),
        )
        # The old name still resolves, for hosts and tools that read it.
        self.assertEqual(protocol.IMAGE_FRAMES, image_frames())

        # Every frame has a label, the core's, under its short name.
        labels = table_labels()
        names = (name.rpartition(":")[2] for name in image_frames())
        for name in ("title", "none", "hint", *names):
            with self.subTest(name=name):
                self.assertIn(f"imageFrame.{name}", labels)

    def test_every_drawn_frame_is_declared_where_it_is_drawn(self):
        def drawn(path):
            source = path.read_text(encoding="utf-8")
            return re.findall(r'^\s*name: "(\w+)",$', source, re.MULTILINE)

        plugin = [
            name
            for module in ("set1.js", "set2.js", "set3.js", "set4.js")
            for name in drawn(PLUGIN / module)
        ]
        manifest = json.loads(
            (PLUGIN / "table-plugin.json").read_text(encoding="utf-8")
        )
        self.assertEqual(plugin, manifest["contributes"]["imageFrames"])
        sea = drawn(SEA_PACK / "imageFrames.js")
        sea_manifest = json.loads(
            (SEA_PACK / "table-plugin.json").read_text(encoding="utf-8")
        )
        self.assertEqual(sea, sea_manifest["contributes"]["imageFrames"])
        self.assertEqual(
            tuple(f"sea-pack:{name}" for name in sea),
            plugin_ids("sea-pack", "imageFrames"),
        )


class ImageFrameUpdateTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.image = TableObject.objects.create(
            table=cls.table, kind="image", width=200, height=100, data={"x": 1}
        )

    def update(self, socket, data):
        socket.send_json_to(
            {"type": "object.update", "id": str(self.image.pk), "patch": {"data": data}}
        )

    def test_gm_sets_and_removes_an_image_frame_for_everyone(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        for frame in ("image-frames:gilded", None):
            self.update(gm, {"imageFrame": frame})

            for socket in (gm, player):
                messages = receive_until(socket, has_message("object.upserted"))
                upserted = next(m for m in messages if m["type"] == "object.upserted")
                self.assertEqual(
                    upserted["object"]["data"], {"x": 1, "imageFrame": frame}
                )
            self.image.refresh_from_db()
            self.assertEqual(self.image.data["imageFrame"], frame)

    def test_unknown_frames_are_refused(self):
        gm = self.join(self.gm)

        self.update(gm, {"imageFrame": "velvet"})

        messages = receive_until(gm, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        self.image.refresh_from_db()
        self.assertEqual(self.image.data, {"x": 1})

    def test_players_may_not_set_an_image_frame(self):
        self.image.controlled_by.add(self.player)
        player = self.join(self.player)

        self.update(player, {"imageFrame": "image-frames:wood"})

        messages = receive_until(player, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        self.image.refresh_from_db()
        self.assertNotIn("imageFrame", self.image.data)

    def test_duplicates_keep_the_frame(self):
        self.image.data = {"imageFrame": "image-frames:polaroid"}
        self.image.save()
        gm = self.join(self.gm)

        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.image.pk)],
                "x": 0,
                "y": 0,
                "request": "r1",
            }
        )

        messages = receive_until(gm, has_message("object.duplicated"))
        reply = next(m for m in messages if m["type"] == "object.duplicated")
        copy = TableObject.objects.get(pk=reply["ids"][0])
        self.assertEqual(copy.data["imageFrame"], "image-frames:polaroid")
