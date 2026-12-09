"""Writing a game export (``transfer.export``, SPEC §11.4): the archive's parts against the
protocol's ``export/v1/`` schemas, nothing of a user in it, parents before their children,
the parts capped, and a lost file left out."""

import base64
import io
import json
import zipfile
from unittest import mock

from django.db import connections
from django.test import TestCase
from taflor_protocol import validator

from taflor_server import bundled
from taflor_server.locks import Lock
from taflor_server.models import Document
from taflor_server.transfer import export
from taflor_server.transfer.tests.helpers import (
    EXPLORED,
    SHA,
    GameMixin,
    parts,
    read_archive,
)


def exported(game):
    out = io.BytesIO()
    export.export_game(game, out)
    return read_archive(out.getvalue())


class ExportTest(GameMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.records = self.build()

    def test_the_parts_match_the_schemas(self):
        files = exported(self.game)
        found = parts(files)
        self.assertEqual(
            sorted(found), ["documents/1.json", "export.json", "tables/1.json"]
        )
        schemas = {
            "export.json": "export/v1/export.json",
            "tables/1.json": "export/v1/table.json",
            "documents/1.json": "export/v1/documents.json",
        }
        for name, schema in schemas.items():
            with self.subTest(name):
                errors = list(validator(schema).iter_errors(found[name]))
                self.assertEqual(errors, [], [error.message for error in errors])
        # export.json is the last entry: it lists the parts written before it.
        self.assertEqual(list(files)[-1], "export.json")

    def test_the_records(self):
        files = exported(self.game)
        found = parts(files)
        meta = found["export.json"]
        self.assertEqual(
            (meta["format"], meta["tables"], meta["documents"]),
            (1, ["tables/1.json"], ["documents/1.json"]),
        )
        self.assertEqual(
            meta["game"],
            {
                "key": self.game.key,
                "name": self.game.name,
                "system": "pbta",
                "settings": {"clock-size": 6, "test-lock": "main"},
                "public_view": True,
                "cover": None,
                "cover_art": "sea",
            },
        )
        self.assertEqual(
            meta["lock"],
            [
                {"id": "pbta", "version": "1.0.0", "sha256": SHA, "scope": "instance"},
                {
                    "id": "clocks",
                    "version": "2.0.0",
                    "sha256": SHA,
                    "scope": "instance",
                },
            ],
        )
        table = found["tables/1.json"]
        records = self.records
        self.assertEqual(
            table["table"],
            {
                "id": records["table"].pk,
                "name": "Harbour",
                "background_color": "#123456",
                "cloth": table["table"]["cloth"],
                "settings": {"cursors": False},
                "start_view": {"x": 1, "y": 2, "scale": 1.5},
            },
        )
        objects = {item["id"]: item for item in table["objects"]}
        battlemap = objects[str(records["map"].pk)]
        self.assertEqual(base64.b64decode(battlemap["fog_explored"]), EXPLORED)
        self.assertTrue(battlemap["fogged"])
        token = objects[str(records["token"].pk)]
        self.assertEqual(
            (token["source"], token["data"], token["x"], token["y"]),
            (
                {"provider": "docs", "kind": "actor", "id": str(records["rook"].pk)},
                {"health": {"value": 2, "max": 6}, "conditions": ["prone"]},
                100,
                50,
            ),
        )
        self.assertIsNone(objects[str(records["marker"].pk)]["source"])
        self.assertEqual(
            table["combat"],
            {
                "round": 2,
                "started": True,
                "active": str(records["foe"].pk),
                "combatants": [
                    {
                        "token": str(records["token"].pk),
                        "initiative": 12,
                        "tiebreak": 1,
                        "joined_round": 1,
                    },
                    {
                        "token": str(records["foe"].pk),
                        "initiative": None,
                        "tiebreak": 0,
                        "joined_round": 2,
                    },
                ],
            },
        )
        documents = {
            item["id"]: item for item in found["documents/1.json"]["documents"]
        }
        rook = documents[str(records["rook"].pk)]
        self.assertEqual(
            (
                rook["name"],
                rook["data"]["look"],
                rook["default_access"],
                rook["parent"],
            ),
            ("Rook", "pale", 1, None),
        )
        self.assertEqual(
            documents[str(records["move"].pk)]["parent"], str(records["rook"].pk)
        )
        # The files are in media/, with the content stored.
        for name, field in (
            (table["table"]["cloth"], records["table"].cloth_image),
            (battlemap["file"], records["map"].file),
            (rook["image"], Document.objects.get(pk=records["rook"].pk).image),
        ):
            with self.subTest(name), field.open("rb") as stored:
                self.assertEqual(files[name], stored.read())
        self.assertEqual(len([name for name in files if name.startswith("media/")]), 3)

    def test_nothing_of_a_user_goes_out(self):
        files = exported(self.game)
        everything = b"\n".join(files.values())
        for user in (self.gm, self.alice, self.bob, self.viewer):
            for text in (user.username, user.email):
                with self.subTest(text):
                    self.assertNotIn(text.encode(), everything)
        names = json.dumps(parts(files))
        for key in ("owner", "created_by", "controlled_by", "access", "user"):
            self.assertNotIn(f'"{key}', names)

    def test_parents_come_before_their_children_across_parts(self):
        # More children and top-level documents, their random ids in any order.
        for number in range(3):
            top = self.create(name=f"Top {number}", subtype="npc", data={})
            self.create(
                name=f"Move {number}",
                type="item",
                subtype="move",
                data={},
                parent=top.pk,
            )
        with mock.patch.object(export, "DOCUMENTS_PER_PART", 2):
            found = parts(exported(self.game))
        names = found["export.json"]["documents"]
        self.assertEqual(len(names), 5)
        seen = set()
        for name in names:
            for document in found[name]["documents"]:
                self.assertTrue(
                    document["parent"] is None or document["parent"] in seen, document
                )
                seen.add(document["id"])
        self.assertEqual(len(seen), Document.objects.filter(game=self.game).count())

    def test_a_part_too_large_is_refused(self):
        with (
            mock.patch.object(export, "PART_BYTES", 300),
            self.assertRaises(export.ExportError),
        ):
            exported(self.game)

    def test_a_lost_file_is_left_out(self):
        self.records["map"].file.storage.delete(self.records["map"].file.name)
        with self.assertLogs("taflor_server.transfer.export", "WARNING"):
            found = parts(exported(self.game))
        objects = {item["id"]: item for item in found["tables/1.json"]["objects"]}
        self.assertIsNone(objects[str(self.records["map"].pk)]["file"])

    def test_a_game_without_a_stored_lock_names_the_bundled_plugins(self):
        self.named_locks["main"] = Lock(game_pk=self.game.pk)
        meta = parts(exported(self.game))["export.json"]
        self.assertEqual(
            [(entry["id"], entry["scope"]) for entry in meta["lock"]],
            [(plugin.id, "bundled") for plugin in bundled.plugins()],
        )
        self.assertTrue(all(entry["sha256"] is None for entry in meta["lock"]))

    def test_no_entry_unpacks_more_than_an_import_takes(self):
        # A fog of one value deflates about 1,000 times.
        battlemap = self.records["map"]
        battlemap.fog_explored = b"\xff" * 400_000
        battlemap.save()
        out = io.BytesIO()
        export.export_game(self.game, out)
        with zipfile.ZipFile(io.BytesIO(out.getvalue())) as archive:
            infos = {info.filename: info for info in archive.infolist()}
        for name, info in infos.items():
            with self.subTest(name):
                self.assertLessEqual(info.file_size, 100 * max(info.compress_size, 1))
        self.assertEqual(infos["tables/1.json"].compress_type, zipfile.ZIP_STORED)
        self.assertEqual(infos["export.json"].compress_type, zipfile.ZIP_DEFLATED)
        media = [info for name, info in infos.items() if name.startswith("media/")]
        self.assertTrue(media)
        self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in media))

    def test_one_export_of_a_game_at_a_time(self):
        other = connections.create_connection("default")
        self.addCleanup(other.close)
        with other.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_lock(%s::integer, %s::integer)",
                [export.LOCK_NAMESPACE, self.game.pk],
            )
        with self.assertRaises(export.ExportBusy):
            exported(self.game)
        # Another game isn't held up.
        self.locks[self.other_game.pk] = Lock(game_pk=self.other_game.pk)
        self.assertIn("export.json", exported(self.other_game))
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock_all()")
        self.assertIn("export.json", exported(self.game))

    def test_the_estimate_covers_the_archive(self):
        out = io.BytesIO()
        export.export_game(self.game, out)
        size = len(out.getvalue())
        guess = export.estimate(self.game)
        self.assertGreaterEqual(guess, size)
        self.assertLess(guess, 20 * size)
