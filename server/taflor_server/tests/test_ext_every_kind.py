"""``data.ext`` on every kind (SPEC §5.3): a plugin's part is taken on create and update, and
later changes, conversions, copies and export with import keep it."""

import io
import tempfile
from pathlib import Path

from django.test import TestCase, override_settings

from taflor_server import api, convert, locks, operations, protocol
from taflor_server.models import TableObject, TableProp
from taflor_server.protocol import ProtocolError
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.test_copy_paste import NODES, replied
from taflor_server.tests.test_locks import InstallMixin, code_plugin
from taflor_server.tests.utils import create_table_world, has_message, image_bytes
from taflor_server.transfer import export, importer

KINDS = (*TableObject.CORE_KINDS, *TableObject.BUNDLED_KINDS)
#: ``{kind: (a new one's data, a later change of its own data)}``. A new kind needs an entry.
DATA = {
    "image": ({}, {"imageFrame": "image-frames:gilded"}),
    "map": ({}, {"grid": {"enabled": True, "size": 50}}),
    "token": ({}, {"shape": "square"}),
    "note": ({"text": "a"}, {"text": "b"}),
    "prop": ({"prop": "crate"}, {"light": False}),
    "media:audio": ({}, {"playback": {"loop": True}}),
    "media:video": ({}, {"playback": {"loop": True}}),
    "measure:measure": ({"shape": "line"}, {"shape": "cone"}),
    "paths:path": ({"nodes": NODES}, {"closed": True}),
    "markers:marker": ({}, {"navigation": True}),
    "gminfo:gminfo": ({"text": "a"}, {"text": "b"}),
    "dice:die": ({"sides": 20}, {"sides": 6}),
}
EXT = {"sea-chart": {"place": 3}, "other": {"c": [1]}}
#: Kinds whose own keys are checked apart from the policies, so ``ext`` was refused there.
CHECKED = (
    "measure:measure",
    "paths:path",
    "markers:marker",
    "gminfo:gminfo",
    "dice:die",
)


class ExtEveryKindTests(InstallMixin, TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        TableProp.objects.create(
            identifier="crate", names={"en": "Crate"}, procedural="props-basic:candle"
        )

    def make(self, kind, ext=EXT):
        data = {**DATA[kind][0], "ext": ext}
        if protocol.kind_creatable(kind):
            obj = operations.create_object(self.table, self.gm, kind, {"data": data})
        else:
            # The kinds of a file come from an upload; its file doesn't matter here.
            layer = "map" if kind == "map" else "objects"
            obj = TableObject.objects.create(
                table=self.table, kind=kind, layer=layer, width=100, height=100
            )
            self.update(obj, {"ext": ext})
        return self.stored(obj)

    def update(self, obj, data):
        operations.update_object(self.table, obj.pk, {"data": data})
        return self.stored(obj)

    def stored(self, obj):
        return TableObject.objects.get(pk=obj.pk)

    def test_every_kind_has_an_entry(self):
        self.assertEqual(set(DATA), set(KINDS))

    def test_create_and_update_take_and_merge_it(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                obj = self.make(kind, {**EXT, "gone": None})
                self.assertEqual(obj.data["ext"], EXT)
                obj = self.update(obj, DATA[kind][1])
                self.assertEqual(obj.data["ext"], EXT)
                obj = self.update(obj, {"ext": {"sea-chart": {"b": 1}, "other": None}})
                self.assertEqual(obj.data["ext"], {"sea-chart": {"b": 1}})
                for key in DATA[kind][1]:
                    self.assertIn(key, obj.data)
                operations.update_object(
                    self.table, obj.pk, {"x": 40, "y": 30, "width": 120, "height": 120}
                )
                self.assertEqual(self.stored(obj).data["ext"], {"sea-chart": {"b": 1}})

    def test_bad_ext_and_unknown_keys_stay_refused(self):
        deep = {}
        for _level in range(200):
            deep = {"a": deep}
        for kind in KINDS:
            obj = self.make(kind)
            for data, code in (
                ({"ext": [1]}, protocol.PAYLOAD_INVALID),
                ({"ext": None}, protocol.PAYLOAD_INVALID),
                ({"ext": {"Not An Id": 1}}, protocol.PAYLOAD_INVALID),
                ({"ext": {"sea-chart": {"a": "a\x00"}}}, protocol.PAYLOAD_INVALID),
                ({"ext": {"sea-chart": {"a": "\ud83d"}}}, protocol.PAYLOAD_INVALID),
                ({"ext": {"sea-chart": deep}}, None),
                (
                    {"ext": {"sea-chart": {"a": "x" * 70_000}}},
                    protocol.PAYLOAD_TOO_LARGE,
                ),
                ({"mood": 1}, protocol.PAYLOAD_INVALID),
            ):
                with self.subTest(kind=kind, data=ascii(data)[:50]):
                    with self.assertRaises(ProtocolError) as refused:
                        self.update(obj, data)
                    if code is not None:
                        self.assertEqual(refused.exception.code, code)
                    if protocol.kind_creatable(kind):
                        with self.assertRaises(ProtocolError):
                            operations.create_object(
                                self.table,
                                self.gm,
                                kind,
                                {"data": {**DATA[kind][0], **data}},
                            )
            self.assertEqual(self.stored(obj).data["ext"], EXT)

    def test_dice_and_conversions_keep_it(self):
        die = self.make("dice:die")
        operations.change_die(self.table, die.pk, 3)
        operations.change_die(self.table, die.pk, roll=True)
        self.assertEqual(self.stored(die).data["ext"], EXT)
        note = self.make("note")
        convert.convert_objects(self.table, [note.pk], "gminfo:gminfo")
        self.assertEqual(
            self.stored(note).data,
            {"text": "a", "icon": "info", "section": False, "ext": EXT},
        )
        convert.convert_objects(self.table, [note.pk], "note")
        self.assertEqual(self.stored(note).data, {"text": "a", "ext": EXT})

    def test_copies_keep_it(self):
        originals = [self.make(kind) for kind in KINDS]
        gm = self.join(self.gm)
        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(obj.pk) for obj in originals],
                "x": 0,
                "y": 0,
                "request": "r1",
            }
        )
        reply = receive_until(gm, replied)[-1]
        self.assertEqual(reply["type"], "object.duplicated", reply)
        clone = api.clone_table(self.table, self.game)
        for copies in (
            TableObject.objects.filter(pk__in=reply["ids"]),
            clone.tableobject_set.filter(pk__isnull=False),
        ):
            self.assertEqual({obj.kind for obj in copies}, set(KINDS))
            for obj in copies:
                with self.subTest(kind=obj.kind):
                    self.assertEqual(obj.data["ext"], EXT)

    def test_export_and_import_keep_it(self):
        for kind in KINDS:
            if kind not in ("image", "map", "media:audio", "media:video"):
                self.make(kind)
        for kind in ("image", "map"):
            obj = operations.create_file_object(
                self.table, self.gm, image_bytes(), "image/png", 0, 0, kind=kind
            )
            self.update(obj, {"ext": EXT})
        out = io.BytesIO()
        export.export_game(self.game, out)
        with (
            tempfile.TemporaryDirectory() as folder,
            override_settings(TABLE_DATA_DIR=folder),
        ):
            path = Path(folder) / "game.zip"
            path.write_bytes(out.getvalue())
            game = importer.import_game(path, self.gm).game
        objects = TableObject.objects.filter(table__game=game)
        # Audio and video need a real file, and the import treats their data like an image's.
        self.assertEqual(
            {obj.kind for obj in objects}, set(KINDS) - {"media:audio", "media:video"}
        )
        for obj in objects:
            with self.subTest(kind=obj.kind):
                self.assertEqual(obj.data["ext"], EXT)

    def test_odd_stored_parts_block_no_other_change(self):
        """Values from before 1.12.0: a list instead of an object, and a switch that is no
        boolean. Whoever changes the kind's own data or its size never sent them."""
        policies = [
            {"kind": kind, "key": "veiled", "hidden_by": "veil"} for kind in KINDS
        ]
        self.install(code_plugin("secrets", "1.0.0", dataPolicies=policies))
        locks.enable(self.game, "secrets", "1.0.0")
        odd = {
            "secrets": {"veiled": 1, "veil": "yes"},
            "gone": [1],
            "dice": "text",
        }
        for ext in (odd, {"secrets": [1]}):
            for kind in KINDS:
                obj = self.make(kind, {})
                data = {**obj.data, "ext": ext}
                TableObject.objects.filter(pk=obj.pk).update(data=data)
                for as_gm in (True, False):
                    for patch in (
                        {"data": DATA[kind][1]},
                        {"width": obj.width * 2, "height": obj.height * 2},
                        {"data": DATA[kind][1], "width": obj.width},
                    ):
                        with self.subTest(kind=kind, as_gm=as_gm, patch=patch, ext=ext):
                            operations.update_object(
                                self.table, obj.pk, patch, as_gm=as_gm
                            )
                            self.assertEqual(self.stored(obj).data["ext"], ext)

    def test_players_get_no_new_right(self):
        """Unguarded keys of the kinds with switches stay the GM's, as on a note; a
        marker's data is its creator's. The part is a loaded plugin's, which players see."""
        player = self.join(self.player)
        for kind in CHECKED:
            obj = self.make(kind, {"dice": {"n": 1}})
            if kind == "markers:marker":
                TableObject.objects.filter(pk=obj.pk).update(created_by=self.player)
            else:
                obj.controlled_by.set([self.player])
            player.send_json_to(
                {
                    "type": "object.update",
                    "id": str(obj.pk),
                    "patch": {"data": {"ext": {"dice": {"n": 2}}}},
                }
            )
            own = kind == "markers:marker"
            messages = receive_until(
                player,
                lambda found, own=own, pk=str(obj.pk): (
                    any(
                        m["type"] == "object.upserted"
                        and m["object"]["id"] == pk
                        and m["object"]["data"]["ext"] == {"dice": {"n": 2}}
                        for m in found
                    )
                    if own
                    else has_message("error")(found)
                ),
            )
            with self.subTest(kind=kind):
                self.assertEqual(
                    self.stored(obj).data["ext"], {"dice": {"n": 2 if own else 1}}
                )
                if kind == "gminfo:gminfo":
                    self.assertNotIn(
                        str(obj.pk),
                        [m["object"]["id"] for m in messages if "object" in m],
                    )
                elif not own:
                    self.assertEqual(messages[-1]["code"], protocol.ROLE_DENIED)
        # A player's change of a value they may change leaves the GM's part alone.
        die = self.make("dice:die")
        die.controlled_by.set([self.player])
        player.send_json_to({"type": "die.set", "id": str(die.pk), "value": 2})
        receive_until(player, lambda found: any(m.get("die") for m in found))
        self.assertEqual(self.stored(die).data["ext"], EXT)
