"""Importing a game archive (``transfer.importer``, SPEC §11.4): a round trip gives an equal
game, and every rule of an untrusted archive refuses it without leaving rows or files."""

import base64
import io
import json
import shutil
import tempfile
import zipfile
import zlib
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from taflor_server import covers, fog, protocol
from taflor_server.api import create_file_object
from taflor_server.models import Combat, Document, Game, Table, TableObject
from taflor_server.tests.utils import webp_with_own_chunk
from taflor_server.transfer import export, importer
from taflor_server.transfer.archive import ImportRefused
from taflor_server.transfer.tests.helpers import (
    EXPLORED,
    GameMixin,
    parts,
    png,
    read_archive,
)


def zip_of(files, compression=zipfile.ZIP_DEFLATED):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=compression) as archive:
        for name, content in files.items():
            if isinstance(content, (dict, list)):
                content = json.dumps(content).encode()
            archive.writestr(name, content)
    return out.getvalue()


class ImportMixin(GameMixin):
    def setUp(self):
        super().setUp()
        self.data_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data_dir, True)
        self.enterContext(override_settings(TABLE_DATA_DIR=str(self.data_dir)))
        self.install_records()
        self.records = self.build()

    def archive_bytes(self):
        out = io.BytesIO()
        export.export_game(self.game, out)
        return out.getvalue()

    def write(self, data):
        path = self.data_dir / "upload.zip"
        path.write_bytes(data)
        return path

    def run_import(self, data, **options):
        return importer.import_game(self.write(data), self.gm, **options)

    def media_files(self):
        root = Path(self.media_root)
        return sorted(
            str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()
        )

    def assertRefused(self, data, text=None, **options):
        games, media = Game.objects.count(), self.media_files()
        counts = (
            Table.objects.count(),
            TableObject.objects.count(),
            Document.objects.count(),
        )
        with self.assertRaises(ImportRefused) as raised:
            self.run_import(data, **options)
        if text is not None:
            self.assertIn(text, str(raised.exception))
        self.assertEqual(Game.objects.count(), games)
        self.assertEqual(
            (
                Table.objects.count(),
                TableObject.objects.count(),
                Document.objects.count(),
            ),
            counts,
        )
        self.assertEqual(self.media_files(), media)
        return raised.exception


class RoundTripTest(ImportMixin, TestCase):
    def test_an_equal_game(self):
        data = self.archive_bytes()
        report = self.run_import(data)
        game = report.game
        self.assertEqual(game.key, f"{self.game.key}-2")
        self.assertEqual(
            (game.name, game.system, game.public_view),
            (self.game.name, "pbta", True),
        )
        # The lock pins what the archive had.
        self.assertEqual(
            game.settings["plugins"],
            {"off": [], "pins": {"clocks": "2.0.0", "pbta": "1.0.0"}},
        )
        self.assertEqual(game.settings["clock-size"], 6)
        self.assertEqual(
            (report.tables, report.objects, report.documents, report.media),
            (1, 4, 3, 3),
        )
        self.assertEqual(report.dropped_sources, 1)
        # The new game exports to the same records, but for ids and the key.
        again = io.BytesIO()
        export.export_game(game, again)
        before, after = parts(read_archive(data)), parts(read_archive(again.getvalue()))
        self.assertEqual(self.normal(before, self.game), self.normal(after, game))

    def test_every_grid_unit_comes_through(self):
        table = self.game.tables.get()
        for unit in protocol.GRID_UNITS:
            with self.subTest(unit=unit):
                table.settings["grid_defaults"] = {"unit": unit, "amount": 5}
                table.save()
                grid = {"enabled": True, "size": 50, "unit": unit, "amount": 5}
                battlemap = create_file_object(
                    table,
                    self.gm,
                    png(),
                    "image/png",
                    0,
                    0,
                    name="units",
                    kind="map",
                    fields={"data": {"grid": grid}},
                )
                new = self.run_import(self.archive_bytes()).game.tables.get()
                self.assertEqual(new.settings["grid_defaults"]["unit"], unit)
                copy = new.tableobject_set.get(name="units")
                self.assertEqual(copy.data["grid"]["unit"], unit)
                battlemap.delete()

    def test_images_stay_byte_for_byte_the_same(self):
        """A WebP with a RIFF chunk of its own, in both file formats."""
        contents = [webp_with_own_chunk(extended) for extended in (False, True)]
        table = self.game.tables.get()
        for number, content in enumerate(contents):
            create_file_object(
                table, self.gm, content, "image/webp", 0, 0, name=f"own {number}"
            )
        data = self.archive_bytes()
        packed = read_archive(data).values()
        game = self.run_import(data).game
        for number, content in enumerate(contents):
            with self.subTest(number):
                self.assertIn(content, packed)
                obj = TableObject.objects.get(table__game=game, name=f"own {number}")
                with obj.file.open("rb") as file:
                    self.assertEqual(file.read(), content)

    def normal(self, found, game):
        """The parts without ids, the key and what an import changes by design."""
        tables = []
        for name in found["export.json"]["tables"]:
            part = json.loads(json.dumps(found[name]))
            part["table"].pop("id")
            part["table"].pop("cloth")
            names = {}
            for item in part["objects"]:
                names[item.pop("id")] = item["name"]
                item.pop("file")
                # Worked out again on import (FogImportTest).
                item.pop("fogged")
                if item["source"] and item["source"]["provider"] == "docs":
                    item["source"].pop("id")
                elif item["source"]:
                    item["source"] = None
            combat = part["combat"]
            combat["active"] = names[combat["active"]]
            for combatant in combat["combatants"]:
                combatant["token"] = names[combatant["token"]]
            combat["combatants"].sort(key=lambda c: c["token"])
            part["objects"].sort(
                key=lambda item: (item["z"], item["name"], item["kind"])
            )
            tables.append(part)
        documents = []
        for name in found["export.json"]["documents"]:
            for document in found[name]["documents"]:
                document = dict(document, id=None, image=bool(document["image"]))
                document["parent"] = document["parent"] and "child"
                documents.append(document)
        documents.sort(key=lambda d: d["name"])
        meta = dict(found["export.json"], exported_at=None, tables=None, documents=None)
        meta["game"] = dict(meta["game"], key=None, settings=None)
        return meta, tables, documents

    def test_the_importer_leads_the_game_and_owns_its_documents(self):
        game = self.run_import(self.archive_bytes()).game
        documents = Document.objects.filter(game=game)
        self.assertEqual(
            {(d.name, d.owner_id, d.default_access) for d in documents},
            {("Rook", self.gm.pk, 1), ("Clock", self.gm.pk, 2), ("Go aggro", None, 0)},
        )
        objects = TableObject.objects.filter(table__game=game)
        self.assertEqual({obj.created_by_id for obj in objects}, {self.gm.pk})
        self.assertFalse(any(obj.controlled_by.exists() for obj in objects))
        rook = documents.get(name="Rook")
        token = objects.get(name="Rook")
        self.assertEqual(token.source["id"], str(rook.pk))
        self.assertIsNone(objects.get(name="Foe").source)
        self.assertEqual(objects.get(name="Foe").data, {})
        combat = Combat.objects.get(table__game=game)
        self.assertEqual(combat.active.token.name, "Foe")
        self.assertEqual(objects.get(kind="map").fog_explored, EXPLORED)

    def test_a_key_of_ones_own(self):
        game = self.run_import(self.archive_bytes(), key="harbour", name="Hafen").game
        self.assertEqual((game.key, game.name), ("harbour", "Hafen"))
        self.assertRefused(self.archive_bytes(), "harbour", key="harbour")


def entry(name, content, *, mode=None, flags=0, compression=zipfile.ZIP_DEFLATED):
    info = zipfile.ZipInfo(name)
    info.compress_type = compression
    if mode is not None:
        info.external_attr = mode << 16
    info.flag_bits |= flags
    return info, content


def zip_entries(entries):
    """A zip of ``entries``. ``zipfile`` writes no flag of its own choice, so the flags an
    entry asks for (the encrypted bit) are set in its headers afterwards."""
    encrypted = [info for info, _content in entries if info.flag_bits & 0x1]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for info, content in entries:
            archive.writestr(info, content)
    data = bytearray(out.getvalue())
    for info in encrypted:
        if True:
            name = info.filename.encode()
            for signature, flags_at, length_at, name_at in (
                (b"PK\x03\x04", 6, 26, 30),
                (b"PK\x01\x02", 8, 28, 46),
            ):
                start = data.find(signature)
                while start != -1:
                    length = int.from_bytes(
                        data[start + length_at : start + length_at + 2], "little"
                    )
                    if bytes(data[start + name_at : start + name_at + length]) == name:
                        data[start + flags_at] |= 0x1
                    start = data.find(signature, start + 4)
    return bytes(data)


class CoverTest(ImportMixin, TestCase):
    """The game's cover goes along (UI-1): its picture and its default cover."""

    def test_the_cover_goes_along(self):
        covers.set_cover(self.game, SimpleUploadedFile("cover.png", png(size=(64, 36))))
        self.game.refresh_from_db()
        data = self.archive_bytes()
        meta = parts(read_archive(data))["export.json"]["game"]
        self.assertTrue(meta["cover"].startswith("media/"))
        report = self.run_import(data)
        game = Game.objects.get(pk=report.game.pk)
        self.assertEqual(report.media, 4)
        self.assertEqual(game.cover_art, "sea")
        self.assertTrue(game.cover.name.startswith("covers/"))
        self.assertNotEqual(game.cover.name, self.game.cover.name)
        self.assertCover(game)

    def assertCover(self, game):
        """Stored as an upload's cover: a still 960x540 WebP."""
        self.assertTrue(game.cover.name.endswith("/cover.webp"))
        with game.cover.open("rb") as stored, Image.open(stored) as image:
            self.assertEqual(
                (image.format, image.size, getattr(image, "n_frames", 1)),
                ("WEBP", (covers.WIDTH, covers.HEIGHT), 1),
            )

    def test_an_archives_cover_is_encoded_as_an_upload(self):
        """A large animated GIF in the archive becomes the cover an upload would."""
        frames = [Image.new("RGB", (1600, 400), color) for color in ("red", "blue")]
        buffer = io.BytesIO()
        frames[0].save(buffer, "GIF", save_all=True, append_images=frames[1:])
        files = read_archive(self.archive_bytes())
        files["media/9.gif"] = buffer.getvalue()
        meta = json.loads(files["export.json"])
        meta["game"]["cover"] = "media/9.gif"
        files["export.json"] = meta
        game = self.run_import(zip_of(files)).game
        self.assertCover(Game.objects.get(pk=game.pk))

    def with_game(self, data, **fields):
        files = read_archive(data)
        meta = json.loads(files["export.json"])
        meta["game"].update(fields)
        for name in [name for name, value in fields.items() if value is ...]:
            del meta["game"][name]
        files["export.json"] = meta
        return zip_of(files)

    def test_an_older_archive_and_an_unknown_cover_get_a_default(self):
        data = self.archive_bytes()
        for fields in ({"cover": ..., "cover_art": ...}, {"cover_art": "moon"}):
            with self.subTest(fields=list(fields)):
                game = self.run_import(self.with_game(data, **fields)).game
                self.assertIn(game.cover_art, covers.DEFAULT_COVERS)
                self.assertFalse(game.cover)

    def test_a_cover_that_isnt_a_picture_is_refused(self):
        data = self.archive_bytes()
        files = read_archive(data)
        files["media/9.png"] = b"no picture"
        meta = json.loads(files["export.json"])
        meta["game"]["cover"] = "media/9.png"
        files["export.json"] = meta
        self.assertRefused(zip_of(files))


class RefusalTest(ImportMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.files = read_archive(self.archive_bytes())

    def changed(self, change=None, **extra):
        """The archive with ``change(parts)`` applied to its parsed JSON and ``extra``
        entries."""
        found = parts(self.files)
        if change is not None:
            change(found)
        files = dict(self.files)
        files.update(
            {name: json.dumps(value).encode() for name, value in found.items()}
        )
        files.update(extra)
        return zip_of(files)

    def test_entry_rules(self):
        good = list(self.files.items())
        cases = {
            "'..' in the path": entry("media/../../evil", b"x"),
            "an absolute path": entry("/etc/evil", b"x"),
            "a backslash": entry("media\\evil", b"x"),
            "a symlink": entry("media/link", b"/etc/passwd", mode=0o120777),
            "a device": entry("media/device", b"", mode=0o020666),
            "an encrypted entry": entry("media/secret", b"x", flags=0x1),
            "a compression other than": entry(
                "media/packed", b"x" * 100, compression=zipfile.ZIP_BZIP2
            ),
            "no entry of a game archive": entry("notes.txt", b"hello"),
            "unpacks": entry("media/bomb", b"\0" * 2_000_000),
        }
        for text, bad in cases.items():
            with self.subTest(text):
                data = zip_entries([*(entry(n, c) for n, c in good), bad])
                self.assertRefused(data, text)

    def test_twice(self):
        data = zip_entries(
            [*(entry(n, c) for n, c in self.files.items()), entry("export.json", b"{}")]
        )
        self.assertRefused(data, "twice")

    def test_sizes(self):
        data = self.archive_bytes()
        small = importer.Archive.__init__.__defaults__
        self.assertEqual(small, (None,))
        with mock.patch.object(
            importer,
            "Archive",
            lambda path: export_archive(path, max_archive_bytes=100),
        ):
            self.assertRefused(data, "more than the 0 MB allowed")
        with mock.patch.object(
            importer, "Archive", lambda path: export_archive(path, max_entries=3)
        ):
            self.assertRefused(data, "entries, more than the 3 allowed")
        with mock.patch.object(
            importer,
            "Archive",
            lambda path: export_archive(path, max_unpacked_bytes=1000),
        ):
            self.assertRefused(data, "unpacks to")

    def test_an_oversized_json_part(self):
        with mock.patch("taflor_server.transfer.archive.JSON_BYTES", 200):
            self.assertRefused(self.archive_bytes(), "a JSON file may have")

    def test_no_zip_and_no_game_archive(self):
        self.assertRefused(b"no zip at all", "no zip archive")
        self.assertRefused(zip_of({"media/a.png": png()}), "export.json is missing")

    def test_the_format(self):
        def newer(found):
            found["export.json"]["format"] = 2

        self.assertRefused(self.changed(newer), "doesn't fit the game archive format")

        def protocol(found):
            found["export.json"]["protocol"] = 99

        self.assertRefused(self.changed(protocol), "newer Taflor")

        def user(found):
            found["tables/1.json"]["objects"][0]["controlled_by"] = [1]

        self.assertRefused(self.changed(user), "controlled_by")

    def test_references(self):
        def lost_token(found):
            found["tables/1.json"]["combat"]["combatants"][0]["token"] = (
                "00000000-0000-4000-8000-000000000000"
            )

        self.assertRefused(self.changed(lost_token), "combatant")

        def lost_parent(found):
            for document in found["documents/1.json"]["documents"]:
                if document["parent"]:
                    document["parent"] = "00000000-0000-4000-8000-000000000000"

        self.assertRefused(self.changed(lost_parent), "parent")

        def lost_file(found):
            found["tables/1.json"]["table"]["cloth"] = "media/99.png"

        self.assertRefused(self.changed(lost_file), "media/99.png is missing")

        def twice(found):
            objects = found["tables/1.json"]["objects"]
            objects[1]["id"] = objects[0]["id"]

        self.assertRefused(self.changed(twice), "used twice")

    def test_a_document_that_fails_its_schema(self):
        def harm(found):
            for document in found["documents/1.json"]["documents"]:
                if document["name"] == "Rook":
                    document["data"]["harm"] = 99

        self.assertRefused(self.changed(harm), "/data/harm")

    def test_object_data_beyond_the_protocols_bounds(self):
        def deep(found):
            nested = {}
            for _level in range(40):
                nested = {"a": nested}
            found["tables/1.json"]["objects"][0]["data"] = nested

        self.assertRefused(self.changed(deep), "larger or deeper")

    def test_a_file_that_isnt_what_it_says(self):
        cloth = parts(self.files)["tables/1.json"]["table"]["cloth"]
        self.assertRefused(self.changed(**{cloth: b"<html>no image</html>"}), cloth)

        def audio(found):
            [item] = [
                item
                for item in found["tables/1.json"]["objects"]
                if item["kind"] == "map"
            ]
            item["kind"] = "media:audio"
            item["file"] = "media/sound.mp3"

        self.assertRefused(
            self.changed(audio, **{"media/sound.mp3": png()}), "no audio/mpeg"
        )

    def test_documents_of_a_plugin_the_instance_lacks(self):
        from taflor_server.models import PluginRecord

        PluginRecord.objects.filter(plugin_id="pbta").delete()
        self.assertRefused(self.archive_bytes(), "pbta@1.0.0")

    def test_documents_newer_than_the_installed_schema(self):
        def newer(found):
            for document in found["documents/1.json"]["documents"]:
                if document["name"] == "Rook":
                    document["schema_version"] = 2

        self.assertRefused(self.changed(newer), "pbta@1.0.0")

    def test_an_older_document_without_its_migration_step(self):
        self.character_at(2)
        refused = self.assertRefused(self.archive_bytes(), "Rook")
        self.assertIn("no migration to schema version 2", str(refused))

    def test_an_older_document_is_migrated(self):
        self.character_at(
            2,
            migrations=[
                {
                    "type": "actor",
                    "subtype": "character",
                    "to": 2,
                    "steps": [{"op": "rename", "path": "/look", "name": "notes"}],
                }
            ],
        )
        report = self.run_import(self.archive_bytes())
        self.assertEqual(report.migrated, 1)
        rook = Document.objects.get(game=report.game, name="Rook")
        self.assertEqual(
            (rook.schema_version, rook.data.get("notes"), "look" in rook.data),
            (2, "pale", False),
        )

    def character_at(self, version, migrations=None):
        """``pbta`` installed (and in the lock ``main``) with its characters at schema
        ``version``, after the export of the game's documents at version 1."""
        from dataclasses import replace

        from taflor_server.documents import schemas
        from taflor_server.locks import Lock
        from taflor_server.models import PluginRecord

        files = read_archive(self.archive_bytes())
        manifest = json.loads(json.dumps(self.manifests["pbta"]))
        manifest["types"]["actor"]["character"]["schemaVersion"] = version
        if migrations:
            manifest["migrations"] = migrations
        PluginRecord.objects.filter(plugin_id="pbta").update(manifest=manifest)
        self.named_locks["main"] = Lock(
            members=[
                replace(m, manifest=manifest) if m.id == "pbta" else m
                for m in self.locks[self.game.pk].members
            ]
        )
        schemas.forget()
        self.archive_bytes = lambda: zip_of(files)


def export_archive(path, **limits):
    from taflor_server.installs import validate
    from taflor_server.transfer.archive import Archive

    return Archive(path, validate.Limits(**limits))


class PluginsTest(ImportMixin, TestCase):
    def test_a_missing_plugin_is_reported(self):
        files = read_archive(self.archive_bytes())
        found = parts(files)
        found["export.json"]["lock"].append(
            {"id": "weather", "version": "1.0.0", "sha256": None, "scope": "instance"}
        )
        files["export.json"] = json.dumps(found["export.json"]).encode()
        report = self.run_import(zip_of(files))
        self.assertEqual(report.missing, ["weather@1.0.0"])
        self.assertNotIn("weather", report.game.settings["plugins"]["pins"])

    def test_another_installed_version_is_used(self):
        from dataclasses import replace

        from taflor_server.locks import Lock
        from taflor_server.models import PluginRecord

        data = self.archive_bytes()
        PluginRecord.objects.filter(plugin_id="pbta").update(version="1.1.0")
        members = [
            replace(m, version="1.1.0") if m.id == "pbta" else m
            for m in self.locks[self.game.pk].members
        ]
        self.named_locks["main"] = Lock(members=members)
        report = self.run_import(data)
        self.assertEqual(report.moved, [("pbta", "1.0.0", "1.1.0")])
        self.assertEqual(report.game.settings["plugins"]["pins"]["pbta"], "1.1.0")


CLOCK = "clocks:clock"


def clock_kinds():
    from taflor_server import plugin_kinds

    schema = {
        "type": "object",
        "properties": {"segments": {"type": "integer", "minimum": 2}},
        "required": ["segments"],
    }
    spec = {"layer": "objects", "defaults": {"data": {"segments": 4}}}
    return {CLOCK: plugin_kinds.KindSpec(CLOCK, "clocks", spec, schema)}


class LeftOutPluginTest(ImportMixin, TestCase):
    """An archive whose lock leaves out a plugin the instance has installed: its objects are
    checked against that plugin all the same (``importer._left_out_lock``)."""

    def setUp(self):
        super().setUp()
        from taflor_server import locks
        from taflor_server.locks import Lock

        # The clocks' only document goes, so nothing in the archive needs the plugin.
        self.records["note"].delete()
        self.enterContext(
            mock.patch.object(
                Lock,
                "kinds",
                autospec=True,
                side_effect=lambda lock: (
                    clock_kinds() if "clocks" in lock.ids() else {}
                ),
            )
        )
        self.resolved = []
        self.enterContext(
            mock.patch.object(locks, "resolve", side_effect=self.resolve_by_pins)
        )

    def resolve_by_pins(self, game):
        stored = (game.settings or {}).get("plugins") or {}
        pins = stored.get("pins") or {}
        self.resolved.append(sorted(pins))
        return self.lock_with(*sorted(pins))

    def without_clocks(self, *objects, kind=CLOCK):
        files = read_archive(self.archive_bytes())
        found = parts(files)
        found["export.json"]["lock"] = [
            entry for entry in found["export.json"]["lock"] if entry["id"] != "clocks"
        ]
        files["export.json"] = json.dumps(found["export.json"]).encode()
        part = found["tables/1.json"]
        base = next(item for item in part["objects"] if item["kind"] == "map")
        for number, data in enumerate(objects):
            part["objects"].append(
                {
                    **base,
                    "id": f"00000000-0000-4000-8000-{number:012d}",
                    "kind": kind,
                    "name": "Clock",
                    "layer": "objects",
                    "file": None,
                    "source": None,
                    "fog_explored": None,
                    "data": data,
                }
            )
        files["tables/1.json"] = json.dumps(part).encode()
        return zip_of(files)

    def test_objects_that_dont_fit_the_installed_version_stay_fallbacks(self):
        # A game with the plugin off kept them as fallbacks. The installed version would
        # refuse this data, so the import keeps it unchanged and says so, instead of refusing
        # an archive the GM can't fix.
        report = self.run_import(self.without_clocks({"segments": 1}, {"segments": 0}))
        self.assertIn(["clocks", "pbta"], self.resolved)
        self.assertEqual(report.unfit, {"clocks@2.0.0": 2})
        self.assertEqual(report.as_dict()["unfit"], [["clocks@2.0.0", 2]])
        kept = TableObject.objects.filter(table__game=report.game, kind=CLOCK)
        self.assertEqual(sorted(clock.data["segments"] for clock in kept), [0, 1])
        self.assertTrue(all(clock.unfit for clock in kept), "shown as fallbacks")
        self.assertEqual(report.game.settings["plugins"]["pins"], {"pbta": "1.0.0"})

    def test_objects_that_fit_are_stored_as_the_check_cleaned_them(self):
        report = self.run_import(self.without_clocks({"segments": 6}, {}))
        self.assertEqual(report.unfit, {})
        self.assertEqual(report.game.settings["plugins"]["pins"], {"pbta": "1.0.0"})
        clocks = TableObject.objects.filter(table__game=report.game, kind=CLOCK)
        # The second one got the kind's default, as a create under the plugin gives it.
        self.assertEqual(sorted(clock.data["segments"] for clock in clocks), [4, 6])

    def test_other_problems_still_refuse(self):
        refused = self.assertRefused(
            self.without_clocks({"segments": 6}, kind=TableObject.KIND_DIE),
            "pass the table's checks",
        )
        self.assertIn("00000000-0000-4000-8000-000000000000", str(refused))


class ObjectChecksTest(ImportMixin, TestCase):
    """An archive's objects and table settings go through the checks a create runs
    (``transfer.cleaning``)."""

    def setUp(self):
        super().setUp()
        self.files = read_archive(self.archive_bytes())
        from taflor_server.locks import Lock

        self.enterContext(mock.patch.object(Lock, "kinds", side_effect=clock_kinds))

    def with_objects(self, *objects, table=None):
        """The archive with ``objects`` (``(kind, data, extra fields)``) added to its table,
        and ``table`` changes to its table record."""
        found = parts(self.files)
        part = found["tables/1.json"]
        base = next(item for item in part["objects"] if item["kind"] == "map")
        for number, (kind, data, extra) in enumerate(objects):
            part["objects"].append(
                {
                    **base,
                    "id": f"00000000-0000-4000-8000-{number:012d}",
                    "kind": kind,
                    "name": kind,
                    "layer": "objects",
                    "file": None,
                    "source": None,
                    "fog_explored": None,
                    "data": data,
                    **extra,
                }
            )
        part["table"].update(table or {})
        files = dict(self.files)
        files["tables/1.json"] = json.dumps(part).encode()
        return zip_of(files)

    def imported(self, report, kind):
        return TableObject.objects.get(table__game=report.game, kind=kind)

    def test_valid_objects_of_every_kind(self):
        path = {"nodes": [{"x": 0, "y": 0}, {"x": 10.123, "y": 5}]}
        report = self.run_import(
            self.with_objects(
                (
                    TableObject.KIND_NOTE,
                    {"text": "Hi", "style": "label", "color": "#aabbcc"},
                    {},
                ),
                (TableObject.KIND_PATH, path, {}),
                (TableObject.KIND_MEASURE, {"shape": "cone"}, {}),
                (TableObject.KIND_PROP, {"prop": "barrel", "light": False}, {}),
                (
                    TableObject.KIND_GMINFO,
                    {"text": "Trap", "icon": "danger"},
                    {"hidden": True},
                ),
                (TableObject.KIND_DIE, {"sides": 6, "value": 3}, {}),
                (CLOCK, {"segments": 6}, {}),
                ("weather:cloud", {"anything": [1, 2]}, {"layer": "map"}),
                table={
                    "settings": {
                        "cursors": True,
                        "pattern": {"key": "image", "opacity": 0.5},
                        "junk": 1,
                    }
                },
            )
        )
        note = self.imported(report, TableObject.KIND_NOTE)
        self.assertEqual(note.data["color"], "#aabbcc")
        stored = self.imported(report, TableObject.KIND_PATH).data
        self.assertEqual(stored["nodes"][1]["x"], 10.12)
        self.assertIn("style", stored)
        self.assertEqual(
            self.imported(report, TableObject.KIND_MEASURE).data["angle"], 60
        )
        self.assertEqual(
            self.imported(report, TableObject.KIND_PROP).data,
            {"prop": "barrel", "light": False},
        )
        gminfo = self.imported(report, TableObject.KIND_GMINFO)
        self.assertEqual((gminfo.hidden, gminfo.width), (True, 32))
        self.assertEqual(gminfo.data["section"], False)
        self.assertEqual(self.imported(report, TableObject.KIND_DIE).data["value"], 3)
        self.assertEqual(self.imported(report, CLOCK).data, {"segments": 6})
        # A kind of a plugin the instance lacks keeps its data, for a fallback.
        self.assertEqual(
            self.imported(report, "weather:cloud").data, {"anything": [1, 2]}
        )
        table = report.game.tables.get()
        self.assertEqual(table.settings["cursors"], True)
        self.assertEqual(table.settings["pattern"], {"key": "image", "opacity": 0.5})
        self.assertNotIn("junk", table.settings)

    def test_what_a_create_refuses(self):
        cases = {
            "note colour": (TableObject.KIND_NOTE, {"color": "red"}, {}),
            "marker style": (
                TableObject.KIND_MARKER,
                {"group": "position", "style": "nope"},
                {"layer": "tokens"},
            ),
            "path": (TableObject.KIND_PATH, {"nodes": [{"x": 0, "y": 0}]}, {}),
            "measure": (TableObject.KIND_MEASURE, {"shape": "hexagon"}, {}),
            "measure layer": (TableObject.KIND_MEASURE, {}, {"layer": "map"}),
            "prop": (TableObject.KIND_PROP, {"prop": "barrel", "glow": True}, {}),
            "gminfo": (TableObject.KIND_GMINFO, {"icon": "skull"}, {"hidden": True}),
            "die": (TableObject.KIND_DIE, {"sides": 7, "value": 1}, {}),
            "unknown kind": ("marker", {}, {}),
            "kind of a loaded plugin": ("clocks:dial", {}, {}),
            "ext": (TableObject.KIND_NOTE, {"ext": {"Not An Id": 1}}, {}),
        }
        for name, item in cases.items():
            with self.subTest(name):
                refused = self.assertRefused(
                    self.with_objects(item), "pass the table's checks"
                )
                self.assertIn("00000000-0000-4000-8000-000000000000", str(refused))

    def test_what_its_plugin_kind_refuses_is_kept_unfit(self):
        # The game it came from kept such objects marked (kind_recheck): so does the import,
        # and says so. The table's other checks still hold for them.
        report = self.run_import(
            self.with_objects(
                (CLOCK, {"segments": 1}, {}),
                (CLOCK, {"segments": 4}, {"layer": "map"}),
                (CLOCK, {"segments": 6}, {}),
            )
        )
        self.assertEqual(report.unfit, {"clocks@2.0.0": 2})
        clocks = TableObject.objects.filter(table__game=report.game, kind=CLOCK)
        self.assertEqual(
            sorted(
                (clock.data["segments"], clock.layer, clock.unfit) for clock in clocks
            ),
            [(1, "objects", True), (4, "map", True), (6, "objects", False)],
        )
        self.assertRefused(
            self.with_objects((CLOCK, {"segments": 1, "ext": {"Not An Id": 1}}, {})),
            "pass the table's checks",
        )

    def test_table_settings_a_create_refuses(self):
        cases = {
            "pattern": {"settings": {"pattern": {"key": "nope"}}},
            "cursors": {"settings": {"cursors": "yes"}},
            "permissions": {"settings": {"player_permissions": "all"}},
            "ext": {"settings": {"ext": {"clocks": [1]}}},
            "background": {"background_color": "red"},
        }
        for name, table in cases.items():
            with self.subTest(name):
                self.assertRefused(self.with_objects(table=table), "table:")

    def test_a_missing_plugin_is_named(self):
        files = read_archive(
            self.with_objects((TableObject.KIND_NOTE, {"style": "pirate"}, {}))
        )
        found = parts(files)
        found["export.json"]["lock"].append(
            {"id": "weather", "version": "1.0.0", "sha256": None, "scope": "instance"}
        )
        files["export.json"] = json.dumps(found["export.json"]).encode()
        self.assertRefused(zip_of(files), "weather@1.0.0")


class FogImportTest(ImportMixin, TestCase):
    """The import works out which objects are in the fog: the archive's flags
    held for the source game's controllers and owners, which it drops, and
    archives from before 0.11 bring flags of the centre rule. The map is
    800 × 600 px at 0, 0, its top left 200 × 200 px explored."""

    def setUp(self):
        super().setUp()
        self.files = read_archive(self.archive_bytes())

    with_objects = ObjectChecksTest.with_objects

    def fogged(self, report):
        return {
            obj.name: obj.fogged
            for obj in TableObject.objects.filter(table__game=report.game)
        }

    def test_the_flags_come_from_the_fog_not_from_the_archive(self):
        line = {"nodes": [{"x": 0, "y": 10}, {"x": 400, "y": 10}]}
        box = {"x": 20, "y": 40, "width": 400, "height": 20, "fogged": False}
        report = self.run_import(
            self.with_objects(
                # A player's path in the source game: controlled, so never
                # fogged there. Its centre (220) lies just in the fog.
                (TableObject.KIND_PATH, line, {**box, "name": "trail"}),
                # Archived under the centre rule: its centre (100) is explored,
                # its far end isn't.
                (
                    TableObject.KIND_MEASURE,
                    {"shape": "line"},
                    {**box, "x": -100, "y": 100, "name": "ruler"},
                ),
                # A player character's token in the fog: owned in the source
                # game, its source is dropped here.
                (
                    TableObject.KIND_TOKEN,
                    {},
                    {
                        "name": "scout",
                        "layer": "tokens",
                        "x": 500,
                        "y": 400,
                        "width": 50,
                        "height": 50,
                        "fogged": False,
                        "source": {"provider": "fake", "kind": "character", "id": "9"},
                    },
                ),
                # Flagged in the archive but on explored ground.
                (
                    TableObject.KIND_NOTE,
                    {"text": "Here"},
                    {
                        "name": "clue",
                        "x": 20,
                        "y": 20,
                        "width": 100,
                        "height": 100,
                        "fogged": True,
                    },
                ),
            )
        )
        fogged = self.fogged(report)
        self.assertEqual(
            [fogged[name] for name in ("trail", "ruler", "scout", "clue")],
            [True, True, True, False],
        )
        scout = TableObject.objects.get(table__game=report.game, name="scout")
        self.assertIsNone(scout.source)
        self.assertFalse(scout.controlled_by.exists())
        # The map itself never is.
        self.assertFalse(fogged["Docks"])

    def test_explored_fog_that_doesnt_read_is_refused(self):
        found = parts(self.files)
        part = found["tables/1.json"]
        battlemap = next(item for item in part["objects"] if item["kind"] == "map")
        for broken in (b"\x00\x01", b"\x01\x00\x01\x00not zlib", fog_header(300, 1)):
            battlemap["fog_explored"] = base64.b64encode(broken).decode()
            files = dict(self.files)
            files["tables/1.json"] = json.dumps(part).encode()
            self.assertRefused(zip_of(files), "its explored fog is not readable")


def fog_header(cols, rows):
    """A mask of more samples than a map has, all explored."""
    return fog.HEADER.pack(cols, rows) + zlib.compress(
        b"\xff" * ((cols * rows + 7) // 8)
    )
