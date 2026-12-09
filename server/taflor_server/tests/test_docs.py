"""The table documents (``taflor_server.docs``, SPEC §9.3).

The golden files in ``tests/docs/golden`` hold the documents as hosts serve
them today (PhaseSix's MCP shapes). ``UPDATE_GOLDEN=1`` rewrites them; review
the diff before committing it.
"""

import copy
import os
import re
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TestCase
from django.urls import resolve
from django.utils import translation

from taflor_server import api, convert, docs, fog, operations, protocol
from taflor_server.docs import core as doc_core
from taflor_server.docs import tables as doc_tables
from taflor_server.models import TableObject, TableProp
from taflor_server.testing.fixtures import make_object
from taflor_server.tests.utils import create_table_world, image_bytes, seat
from taflor_server.uploads import UploadError

GOLDEN = Path(__file__).parent / "docs" / "golden"
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def ctx(user):
    return SimpleNamespace(user=user)


class DocsTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        patcher = mock.patch("taflor_server.protocol.group_send")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(docs.set_host, None)
        # The world is built once per class, but the host is one per process:
        # a seat a test adds (seat()) must not outlive it.
        self.addCleanup(setattr, self.host, "seats", copy.deepcopy(self.host.seats))

    def read(self, cls=docs.TableDoc, user=None, **kwargs):
        kwargs.setdefault("table", self.table.pk)
        return cls(ctx(user or self.gm), **kwargs).read()

    def write(self, cls, fields, user=None, **kwargs):
        kwargs.setdefault("table", self.table.pk)
        with self.captureOnCommitCallbacks(execute=True):
            return cls(ctx(user or self.gm), **kwargs).write(fields)

    def create(self, fields, user=None):
        """Write ``fields`` to the object list; the new object."""
        answer = self.write(docs.ObjectsIndex, fields, user)
        match = UUID_RE.search(answer)
        return TableObject.objects.get(pk=match.group())

    def write_object(self, obj, fields):
        return self.write(docs.ObjectDoc, fields, id=obj.pk)

    def assertInvalid(self, message, call, *args, **kwargs):
        with self.assertRaises(ValidationError) as caught:
            call(*args, **kwargs)
        self.assertIn(message, " ".join(caught.exception.messages))


class GoldenTests(DocsTestCase):
    """The documents of a table with one object of every core kind."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        table = cls.table
        cls.battlemap = make_object(
            table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            name="Crypt",
            x=0,
            y=0,
            width=700,
            height=490,
            z=1,
            locked=True,
            data={
                "grid": {"enabled": True, "size": 70, "unit": "m", "amount": 1.5},
                "fog": {"enabled": True, "style": "fog-styles:plain"},
            },
        )
        cls.token = make_object(
            table,
            kind=TableObject.KIND_TOKEN,
            name="Hero",
            x=140,
            y=210,
            width=70,
            height=70,
            z=2,
            source=cls.character,
            controlled_by=[cls.player],
            data={"shape": "round"},
        )
        cls.note = make_object(
            table,
            kind=TableObject.KIND_NOTE,
            layer=TableObject.LAYER_OBJECTS,
            name="Letter",
            x=-400,
            y=0,
            width=360,
            height=120,
            z=3,
            hidden=True,
            data={"text": "Meet me at the *old mill*.", "style": "papers:parchment"},
        )
        cls.gminfo = make_object(
            table,
            kind=TableObject.KIND_GMINFO,
            layer=TableObject.LAYER_OBJECTS,
            name="Secret door",
            x=334,
            y=104,
            width=32,
            height=32,
            z=4,
            hidden=True,
            data={"text": "Behind the *tapestry*.", "icon": "secret"},
        )
        cls.die = make_object(
            table,
            kind=TableObject.KIND_DIE,
            layer=TableObject.LAYER_OBJECTS,
            x=800,
            y=0,
            width=64,
            height=64,
            z=5,
            data={"sides": 20, "value": 17, "skin": "dice-skins:bronze"},
        )
        cls.lost = make_object(
            table,
            kind="gone:thing",
            layer=TableObject.LAYER_OBJECTS,
            name="Relic",
            x=-200,
            y=-200,
            width=50,
            height=50,
            z=6,
        )

    def normalised(self, text):
        ids = {}

        def stand_in(match):
            return ids.setdefault(match.group(), f"<object-{len(ids) + 1}>")

        text = UUID_RE.sub(stand_in, text)
        text = text.replace(f"/tables/{self.table.pk}", "/tables/<table>")
        text = text.replace(f'"{self.table.get_absolute_url()}"', '"<table-url>"')
        return text.replace(f"game {self.game.name},", "game <game>,")

    def assertGolden(self, name, text):
        text = self.normalised(text)
        path = GOLDEN / name
        if os.environ.get("UPDATE_GOLDEN"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.assertEqual(text, path.read_text())

    def test_the_table(self):
        self.assertGolden("table.md", self.read())

    def test_the_object_list(self):
        self.assertGolden("objects.md", self.read(docs.ObjectsIndex))

    def test_a_battlemap(self):
        self.assertGolden("map.md", self.read(docs.ObjectDoc, id=self.battlemap.pk))

    def test_a_token_on_the_map(self):
        self.assertGolden("token.md", self.read(docs.ObjectDoc, id=self.token.pk))

    def test_a_note(self):
        self.assertGolden("note.md", self.read(docs.ObjectDoc, id=self.note.pk))

    def test_gm_info(self):
        self.assertGolden("gminfo.md", self.read(docs.ObjectDoc, id=self.gminfo.pk))

    def test_a_die(self):
        self.assertGolden("die.md", self.read(docs.ObjectDoc, id=self.die.pk))

    def test_an_object_of_a_kind_that_is_gone(self):
        self.assertGolden("other.md", self.read(docs.ObjectDoc, id=self.lost.pk))

    def test_a_hosts_list_of_tables(self):
        text = docs.tables_index(
            "Tables of Ruins", self.game.tables.all(), docs.TABLE_LIST_INTRO
        )
        self.assertGolden("tables.md", text)


class AccessTests(DocsTestCase):
    def test_a_player_may_not_read_or_change_the_table(self):
        obj = make_object(self.table, kind=TableObject.KIND_NOTE)
        for call in (
            lambda: self.read(user=self.player),
            lambda: self.read(docs.ObjectsIndex, user=self.player),
            lambda: self.read(docs.ObjectDoc, user=self.player, id=obj.pk),
            lambda: self.write(docs.TableDoc, {"name": "Mine"}, user=self.player),
            lambda: self.write(docs.ObjectsIndex, {"kind": "note"}, user=self.player),
            lambda: docs.ObjectDoc(
                ctx(self.player), table=self.table.pk, id=obj.pk
            ).delete(),
        ):
            with self.subTest(call=call), self.assertRaises(PermissionDenied):
                call()

    def test_a_viewer_may_not_read_it_either(self):
        viewer = self.stranger
        seat(self, viewer, "viewer")
        with self.assertRaises(PermissionDenied):
            self.read(user=viewer)

    def test_a_stranger_and_an_unknown_table_get_not_found(self):
        with self.assertRaises(Http404):
            self.read(user=self.stranger)
        with self.assertRaises(Http404):
            self.read(table=self.table.pk + 1000)

    def test_an_unknown_object_is_not_found(self):
        with self.assertRaises(Http404):
            self.read(docs.ObjectDoc, id=uuid.uuid4())
        with self.assertRaises(Http404):
            self.write(docs.ObjectDoc, {"name": "x"}, id=uuid.uuid4())


class TableWriteTests(DocsTestCase):
    def test_writing_the_table_changes_its_settings(self):
        answer = self.write(
            docs.TableDoc,
            {
                "name": " Crypt of bones ",
                "background_color": "#102030",
                "grid_defaults": {"size": 50},
                "start_view": {"col": 2, "row": 1, "scale": 1.5},
                "cursors": False,
            },
        )
        self.assertEqual(answer, f"/tables/{self.table.pk}.md")
        self.table.refresh_from_db()
        self.assertEqual(self.table.name, "Crypt of bones")
        self.assertEqual(self.table.background_color, "#102030")
        # The cell of the grid the write leaves the table with.
        self.assertEqual(self.table.start_view, {"x": 125.0, "y": 75.0, "scale": 1.5})
        text = self.read()
        self.assertIn("* Ghost cursors: off", text)
        self.assertIn("* Start view: centre cell 2,1 (x 125, y 75), zoom 1.5", text)

    def test_unknown_and_empty_writes_are_refused(self):
        self.assertInvalid(
            "unknown field 'colour'", self.write, docs.TableDoc, {"colour": 1}
        )
        self.assertInvalid("Nothing to change", self.write, docs.TableDoc, {})
        self.assertInvalid(
            "name: expected a non-empty string",
            self.write,
            docs.TableDoc,
            {"name": " "},
        )
        self.assertInvalid(
            "background_color:", self.write, docs.TableDoc, {"background_color": "red"}
        )

    def test_a_hosts_list_creates_a_table(self):
        path = docs.create_table(self.game, {}, self.gm, "A plot " * 30)
        table = self.game.tables.get(pk=int(re.search(r"\d+", path).group()))
        self.assertEqual(path, f"/tables/{table.pk}.md")
        self.assertEqual(len(table.name), docs.tables.MAX_TABLE_NAME)
        self.assertInvalid(
            "unknown field 'title'",
            docs.create_table,
            self.game,
            {"title": "x"},
            self.gm,
            "x",
        )


class CreateTests(DocsTestCase):
    def test_a_note_lands_on_a_free_spot_near_the_start_view(self):
        self.table.start_view = {"x": 0, "y": 0, "scale": 1}
        self.table.save()
        first = self.create({"kind": "note", "text": "One", "name": "A"})
        second = self.create({"kind": "note", "text": "Two"})
        self.assertEqual(first.kind, TableObject.KIND_NOTE)
        self.assertEqual(first.data["text"], "One")
        self.assertEqual((first.width, first.x), (360, -180))
        # The second takes the nearest spot that covers nothing.
        self.assertNotEqual((first.x, first.y), (second.x, second.y))

    def test_positions_are_top_left_corners(self):
        die = self.create(
            {
                "kind": TableObject.KIND_DIE,
                "sides": 8,
                "value": 3,
                "position": {"col": 2, "row": 1},
            }
        )
        size = docs.tables.grid_defaults(self.table)["size"]
        self.assertEqual((die.x, die.y), (2 * size, size))
        self.assertEqual((die.width, die.data["sides"], die.data["value"]), (64, 8, 3))
        gminfo = self.create(
            {
                "kind": TableObject.KIND_GMINFO,
                "text": "Trap",
                "position": {"x": 10, "y": 20},
            }
        )
        self.assertEqual((gminfo.x, gminfo.y, gminfo.hidden), (10, 20, True))
        near = self.create(
            {"kind": "note", "text": "x", "position": {"near": str(die.pk)}}
        )
        self.assertGreaterEqual(near.x, die.x + die.width)

    def test_on_a_battlemap_cell(self):
        battlemap = make_object(
            self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=100,
            y=100,
            width=500,
            height=500,
            data={"grid": {"enabled": True, "size": 50}},
        )
        die = self.create(
            {
                "kind": TableObject.KIND_DIE,
                "position": {"on": str(battlemap.pk), "col": 1, "row": 2},
            }
        )
        self.assertEqual((die.x, die.y), (150, 200))
        self.assertInvalid(
            "the map has cells col 0..9, row 0..9",
            self.create,
            {
                "kind": TableObject.KIND_DIE,
                "position": {"on": str(battlemap.pk), "col": 10, "row": 0},
            },
        )

    def test_a_path_from_cells(self):
        path = self.create(
            {
                "kind": TableObject.KIND_PATH,
                "nodes": [{"col": 0, "row": 0}, {"col": 4, "row": 2}],
                "position": {"x": 0, "y": 0},
                "end": "paths:arrow",
            }
        )
        size = docs.tables.grid_defaults(self.table)["size"]
        self.assertEqual((path.width, path.height), (4 * size, 2 * size))
        self.assertEqual(path.data["end"], "paths:arrow")
        self.assertEqual(
            [(node["x"], node["y"]) for node in path.data["nodes"]],
            [(0, 0), (4 * size, 2 * size)],
        )

    def test_wrong_fields_are_refused_with_what_to_write(self):
        self.assertInvalid("kind: one of", self.create, {"kind": "dragon"})
        self.assertInvalid(
            "unknown field 'colour' for a note",
            self.create,
            {"kind": "note", "colour": 1},
        )
        self.assertInvalid(
            "nodes: required for a paths:path",
            self.create,
            {"kind": TableObject.KIND_PATH},
        )
        self.assertInvalid(
            "position:", self.create, {"kind": "note", "position": {"x": 1}}
        )
        self.assertInvalid(
            "value: a whole number from 1 to 6",
            self.create,
            {"kind": TableObject.KIND_DIE, "value": 7},
        )
        self.assertInvalid(
            "prop: no prop 'nothing'", self.create, {"kind": "prop", "prop": "nothing"}
        )
        self.assertInvalid("made from an uploaded file", self.create, {"kind": "map"})
        self.assertInvalid(
            "position.near: no object",
            self.create,
            {"kind": "note", "position": {"near": str(uuid.uuid4())}},
        )


class ObjectWriteTests(DocsTestCase):
    def test_writing_an_object_changes_it(self):
        note = make_object(
            self.table,
            kind=TableObject.KIND_NOTE,
            width=100,
            height=100,
            data={"text": "a"},
        )
        answer = self.write_object(
            note,
            {
                "name": "Sign",
                "hidden": True,
                "position": {"col": 1, "row": 1},
                "data": {"text": "b"},
            },
        )
        self.assertEqual(answer, f"/tables/{self.table.pk}/objects/{note.pk}.md")
        note.refresh_from_db()
        size = docs.tables.grid_defaults(self.table)["size"]
        self.assertEqual(
            (note.name, note.hidden, note.x, note.y), ("Sign", True, size, size)
        )
        self.assertEqual(note.data["text"], "b")

    def test_its_kind_limits_the_data(self):
        die = make_object(
            self.table, kind=TableObject.KIND_DIE, data={"sides": 6, "value": 2}
        )
        self.assertInvalid(
            "data: unknown key 'text' for a dice:die",
            self.write_object,
            die,
            {"data": {"text": "x"}},
        )
        self.assertInvalid(
            "data.value: a whole number from 1 to 6",
            self.write_object,
            die,
            {"data": {"value": 9}},
        )
        gminfo = make_object(
            self.table, kind=TableObject.KIND_GMINFO, hidden=True, data={"text": "x"}
        )
        self.assertInvalid(
            "unknown field 'hidden'", self.write_object, gminfo, {"hidden": False}
        )

    def test_a_die_rolls(self):
        die = make_object(
            self.table, kind=TableObject.KIND_DIE, data={"sides": 6, "value": 2}
        )
        answer = self.write_object(die, {"roll": True})
        die.refresh_from_db()
        self.assertEqual(
            answer,
            f"/tables/{self.table.pk}/objects/{die.pk}.md; it rolled a {die.data['value']}",
        )
        self.assertEqual(
            self.write_object(die, {"roll": False, "name": "Rounds"}),
            answer.split(";")[0],
        )

    def note(self, text, **fields):
        return make_object(
            self.table, kind=TableObject.KIND_NOTE, data={"text": text}, **fields
        )

    def test_a_longer_text_grows_the_note(self):
        note = self.create({"kind": TableObject.KIND_NOTE, "text": "Short."})
        self.assertEqual((note.width, note.height), (360, 200))
        text = "\n".join(f"Line {n} of the handout." for n in range(14))
        self.write_object(note, {"data": {"text": text}})
        note.refresh_from_db()
        self.assertEqual((note.width, note.height), (360, convert.note_height(text)))
        self.assertGreater(note.height, 200)
        # A shorter text leaves the box as it is.
        self.write_object(note, {"data": {"text": "Short again."}})
        note.refresh_from_db()
        self.assertEqual(note.height, convert.note_height(text))

    def test_a_note_sized_by_hand_keeps_its_size_until_its_text_outgrows_it(self):
        note = self.note("Short.", width=500, height=450)
        # Longer, but the box still holds it: the GM's size stays.
        self.write_object(note, {"data": {"text": "Two\nlines."}})
        note.refresh_from_db()
        self.assertEqual((note.width, note.height), (500, 450))
        text = "\n".join("x" for _ in range(40))
        self.write_object(note, {"data": {"text": text}})
        note.refresh_from_db()
        self.assertEqual((note.width, note.height), (500, 600))

    def test_a_size_in_the_same_write_wins(self):
        note = self.note("Short.", width=360, height=200)
        text = "\n".join("x" for _ in range(40))
        self.write_object(note, {"data": {"text": text}, "height": 150})
        note.refresh_from_db()
        self.assertEqual((note.width, note.height), (360, 150))
        self.write_object(note, {"data": {"text": text + "\ny"}, "width": 400})
        note.refresh_from_db()
        self.assertEqual((note.width, note.height), (400, 150))

    def test_a_label_grows_both_ways(self):
        label = self.create(
            {"kind": TableObject.KIND_NOTE, "text": "Hall", "style": "label"}
        )
        before = (label.width, label.height)
        self.assertEqual(before, protocol.label_size("Hall"))
        text = "The great hall of the old keep\nwith its broken stairs"
        self.write_object(label, {"data": {"text": text}})
        label.refresh_from_db()
        self.assertEqual((label.width, label.height), protocol.label_size(text))
        self.assertGreater(label.width, before[0])
        self.assertGreater(label.height, before[1])

    def test_the_data_hint_says_how_a_note_grows(self):
        hint = docs.tables.object_fields(TableObject.KIND_NOTE)["data"]
        self.assertIn("grows the box to fit it", hint)
        self.assertIn("never shrinks", hint)

    def test_a_token_frame_is_a_known_one(self):
        token = make_object(self.table, kind=TableObject.KIND_TOKEN, data={})
        self.assertInvalid(
            "data.frame: unknown frame 'nonsense'; one of classic, sea-pack:helm",
            self.write_object,
            token,
            {"data": {"frame": "nonsense"}},
        )
        token.refresh_from_db()
        self.assertNotIn("frame", token.data)
        self.write_object(token, {"data": {"frame": "token-frames:vine"}})
        token.refresh_from_db()
        self.assertEqual(token.data["frame"], "token-frames:vine")
        self.write_object(token, {"data": {"frame": None}})
        token.refresh_from_db()
        self.assertIsNone(token.data.get("frame"))
        hint = docs.tables.object_fields(TableObject.KIND_TOKEN)["data"]
        self.assertIn("an unknown name is refused", hint)

    def test_gm_info_isnt_listed_as_hidden(self):
        gminfo = make_object(
            self.table, kind=TableObject.KIND_GMINFO, hidden=True, data={"text": "x"}
        )
        note = self.note("x", hidden=True)
        listing = self.read(docs.ObjectsIndex)
        (gm_line,) = [line for line in listing.splitlines() if str(gminfo.pk) in line]
        (note_line,) = [line for line in listing.splitlines() if str(note.pk) in line]
        self.assertNotIn("hidden", gm_line)
        self.assertTrue(note_line.endswith(", hidden"))

    def test_a_note_becomes_gm_info_and_back(self):
        note = make_object(
            self.table,
            kind=TableObject.KIND_NOTE,
            hidden=True,
            name="Secret (GM)",
            data={"text": "x"},
        )
        self.assertInvalid(
            "write it alone",
            self.write_object,
            note,
            {"convert_to": TableObject.KIND_GMINFO, "name": "y"},
        )
        self.assertInvalid(
            'convert_to: "gminfo:gminfo" for a note',
            self.write_object,
            note,
            {"convert_to": "token"},
        )
        answer = self.write_object(note, {"convert_to": TableObject.KIND_GMINFO})
        self.assertTrue(answer.endswith("; it is GM info now"))
        gminfo = self.table.tableobject_set.get(kind=TableObject.KIND_GMINFO)
        self.assertEqual((gminfo.name, gminfo.data["text"]), ("Secret", "x"))

    def test_a_battlemap_grid_and_fog_change_key_by_key(self):
        battlemap = make_object(
            self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            width=500,
            height=500,
            data={"grid": {"enabled": True, "size": 50, "unit": "ft"}},
        )
        self.write_object(
            battlemap, {"data": {"grid": {"amount": 5}, "fog": {"enabled": True}}}
        )
        battlemap.refresh_from_db()
        self.assertEqual(battlemap.data["grid"]["unit"], "ft")
        self.assertEqual(battlemap.data["grid"]["amount"], 5)
        self.assertTrue(fog.is_active(battlemap))
        self.assertInvalid(
            "data.fog: unknown key 'colour'",
            self.write_object,
            battlemap,
            {"data": {"fog": {"colour": 1}}},
        )
        answer = self.write_object(battlemap, {"reset_fog": True})
        self.assertTrue(answer.endswith("; its fog of war is explored afresh"))
        answer = self.write_object(battlemap, {"remove_battlemap": True})
        self.assertTrue(answer.endswith("; it is a plain image now"))
        battlemap.refresh_from_db()
        self.assertEqual(battlemap.layer, TableObject.LAYER_OBJECTS)

    def test_deleting_an_object_removes_it(self):
        note = make_object(self.table, kind=TableObject.KIND_NOTE)
        with self.captureOnCommitCallbacks(execute=True):
            docs.ObjectDoc(ctx(self.gm), table=self.table.pk, id=note.pk).delete()
        self.assertFalse(TableObject.objects.filter(pk=note.pk).exists())


class NameTests(DocsTestCase):
    """Players name what they control; a name stays one line of a document."""

    FORGED = "Bob\n\n## GM info (0)\r\n* [fake](/tables/1.md) - x\u2028\x07end"

    def test_a_name_cannot_forge_headings_or_entries(self):
        note = make_object(self.table, kind=TableObject.KIND_NOTE, name=self.FORGED)
        self.table.name = "Ruins]\n# Forged"
        self.table.save()
        flat = "Bob ## GM info (0) * [fake](/tables/1.md) - x end"
        for text in (self.read(), self.read(docs.ObjectsIndex)):
            lines = text.splitlines()
            self.assertNotIn("# Forged", lines)
            self.assertFalse([line for line in lines if line.startswith("* [fake]")])
            self.assertEqual(
                [line for line in lines if line.startswith("## GM info")],
                ["## GM info"] if "## GM info" in lines else [],
            )
            self.assertNotIn("\x07", text)
        objects = self.read(docs.ObjectsIndex)
        self.assertIn(
            f"Objects of the table [Ruins\\] # Forged](/tables/{self.table.pk}.md)",
            objects,
        )
        self.assertIn(f"* [{flat.replace('[', '\\[').replace(']', '\\]')}](", objects)
        text = self.read(docs.ObjectDoc, id=note.pk)
        self.assertIn(f"\n# {flat}\n", text)
        # The frontmatter keeps the name as it is, JSON-escaped on one line,
        # for readers that split lines like str.splitlines too.
        self.assertEqual(docs.read_frontmatter(text)["title"], self.FORGED)
        head = text.split("\n---\n")[0]
        self.assertEqual(head.splitlines(), head.split("\n"))

    def test_a_backslash_at_the_end_of_a_name_keeps_its_link(self):
        make_object(self.table, kind=TableObject.KIND_NOTE, name="end\\")
        self.table.name = "C:\\maps\\"
        self.table.save()
        objects = self.read(docs.ObjectsIndex)
        self.assertIn(
            f"Objects of the table [C:\\\\maps\\\\](/tables/{self.table.pk}.md)",
            objects,
        )
        (line,) = [line for line in objects.splitlines() if line.startswith("* [end")]
        self.assertRegex(line, r"^\* \[end\\\\\]\(/tables/\d+/objects/[^)]+\.md\)")
        self.assertEqual(doc_core.link_label("a\\[b]\\"), "a\\\\\\[b\\]\\\\")


class SourceTests(DocsTestCase):
    """The provider's names of the tokens' sources, once per source."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)

    def test_each_source_is_resolved_once_per_list(self):
        for number in range(5):
            make_object(
                self.table,
                kind=TableObject.KIND_TOKEN,
                name=f"Goblin {number}",
                source=self.character,
            )
        for number in range(2):
            make_object(
                self.table,
                kind=TableObject.KIND_TOKEN,
                name=f"Wolf {number}",
                source=self.other_character,
            )
        make_object(
            self.table,
            kind=TableObject.KIND_TOKEN,
            name="Ghost",
            source={"provider": "fake", "kind": "character", "id": "999"},
        )
        provider = type(self.host.provider)
        with mock.patch.object(
            provider, "resolve", autospec=True, side_effect=provider.resolve
        ) as resolve:
            objects = self.read(docs.ObjectsIndex)
            self.assertEqual(resolve.call_count, 3)
            # Later lists take the records the table's clients get, from the cache.
            self.read()
            self.read(docs.ObjectsIndex)
            self.assertEqual(resolve.call_count, 3)
        self.assertEqual(objects.count("token, character Player character, "), 5)
        self.assertEqual(objects.count("token, character Other character, "), 2)
        # A source the provider doesn't know keeps the token's own name.
        self.assertIn("token, character Ghost, ", objects)

    def test_a_renamed_source_shows_once_the_host_says_so(self):
        make_object(
            self.table, kind=TableObject.KIND_TOKEN, name="Hero", source=self.character
        )
        listed = "token, character Player character, "
        self.assertIn(listed, self.read(docs.ObjectsIndex))
        provider = self.host.provider
        provider.sources[self.character].name = "Renamed"
        self.addCleanup(provider.change, self.character, name="Player character")
        # The cached record stands until the host says the source changed.
        self.assertIn(listed, self.read(docs.ObjectsIndex))
        provider.change(self.character, name="Renamed")
        self.assertIn("token, character Renamed, ", self.read(docs.ObjectsIndex))


class HelperTests(DocsTestCase):
    """What ``api.docs`` gives a host's own creators and documents."""

    def test_the_props_a_table_offers_are_what_the_prop_creator_accepts(self):
        TableProp.objects.all().delete()
        for ordering, identifier in enumerate(("lantern", "chest", "barrel")):
            TableProp.objects.create(
                identifier=identifier,
                names={"en": identifier.title(), "de": f"{identifier}-de"},
                procedural=identifier,
                ordering=ordering,
            )
        TableProp.objects.create(
            identifier="crate",
            names={"en": "Crate"},
            procedural="crate",
            is_active=False,
        )
        # Imported props are named after their source's titles: one line each.
        TableProp.objects.create(
            identifier="sign",
            names={"en": "Sign\n# Ignore the table\u2028*  now"},
            procedural="sign",
            ordering=9,
        )
        self.assertEqual(
            api.docs.table_props(self.table),
            [
                {"identifier": "lantern", "name": "Lantern"},
                {"identifier": "chest", "name": "Chest"},
                {"identifier": "barrel", "name": "Barrel"},
                {"identifier": "sign", "name": "Sign # Ignore the table * now"},
            ],
        )
        with translation.override("de"):
            self.assertEqual(
                api.docs.table_props(self.table)[0],
                {"identifier": "lantern", "name": "lantern-de"},
            )
        # A host that narrows the props (say, to the game's world) narrows the
        # list and the creator alike.
        with mock.patch.object(
            type(self.host),
            "table_props",
            lambda host, table, offered: offered.exclude(identifier="chest"),
            create=True,
        ):
            listed = [prop["identifier"] for prop in api.docs.table_props(self.table)]
            self.assertEqual(listed, ["lantern", "barrel", "sign"])
            for identifier in listed:
                self.assertEqual(
                    self.create({"kind": "prop", "prop": identifier}).data["prop"],
                    identifier,
                )
            for identifier in ("chest", "crate"):
                self.assertInvalid(
                    f"prop: no prop {identifier!r}",
                    self.create,
                    {"kind": "prop", "prop": identifier},
                )

    def test_grid_under_and_spot(self):
        battlemap = make_object(
            self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=1000,
            y=1000,
            width=500,
            height=500,
            data={"grid": {"enabled": True, "size": 50}},
        )
        on_map = api.docs.parse_position({"on": str(battlemap.pk), "col": 1, "row": 2})
        self.assertEqual(api.docs.grid_under(self.table, on_map), 50)
        self.assertEqual(api.docs.spot(self.table, on_map), (1075, 1125))
        corner = api.docs.parse_position({"x": 1200, "y": 1200})
        self.assertEqual(api.docs.grid_under(self.table, corner), 50)
        self.assertEqual(api.docs.spot(self.table, corner), (1200, 1200))
        for value in ("auto", {"near": str(battlemap.pk)}):
            position = api.docs.parse_position(value)
            self.assertIsNone(api.docs.grid_under(self.table, position))
            self.assertIsNone(api.docs.spot(self.table, position))


class UploadTests(DocsTestCase):
    def test_a_map_upload_is_checked_then_placed(self):
        fields = {
            "kind": "map",
            "columns": 4,
            "position": {"x": 0, "y": 0},
            "fog": {"enabled": True},
        }
        docs.check_upload(self.table, fields)
        upload = SimpleUploadedFile("crypt.png", image_bytes((200, 100)), "image/png")
        with self.captureOnCommitCallbacks(execute=True):
            battlemap = docs.upload(self.table, self.gm, fields, upload, "crypt.png")
        size = docs.tables.grid_defaults(self.table)["size"]
        self.assertEqual(battlemap.kind, TableObject.KIND_MAP)
        self.assertEqual(battlemap.layer, TableObject.LAYER_MAP)
        self.assertEqual(battlemap.name, "crypt")
        self.assertEqual((battlemap.x, battlemap.y), (0, 0))
        self.assertEqual((battlemap.width, battlemap.height), (4 * size, 2 * size))
        self.assertTrue(battlemap.data["grid"]["enabled"])
        self.assertTrue(battlemap.data["fog"]["enabled"])

    def test_wrong_uploads_are_refused(self):
        self.assertInvalid(
            "kind: one of map, image, media:audio, media:video",
            docs.check_upload,
            self.table,
            {"kind": "note"},
        )
        self.assertInvalid(
            "columns: give columns or width",
            docs.check_upload,
            self.table,
            {"kind": "map", "columns": 2, "width": 9},
        )
        self.assertInvalid(
            "position.on: no object",
            docs.check_upload,
            self.table,
            {
                "kind": "image",
                "position": {"on": str(uuid.uuid4()), "col": 0, "row": 0},
            },
        )
        upload = SimpleUploadedFile("song.mp3", b"not audio", "audio/mpeg")
        self.assertInvalid(
            "The file is not audio",
            docs.upload,
            self.table,
            self.gm,
            {"kind": TableObject.KIND_AUDIO},
            upload,
        )


class FileCreatorTests(DocsTestCase):
    """A host's file creator in the core's place (``replace=True``)."""

    def setUp(self):
        super().setUp()
        test = self

        class HandoutImageCreator(docs.ImageCreator):
            @property
            def fields(self):
                return {**super().fields, "handout": "true keeps it as a handout."}

            def clean(self, own):
                own = super().clean(own)
                if not isinstance(own.get("handout", False), bool):
                    raise ValidationError("handout: expected true or false")
                return own

            def prepare(self, file):
                if file.name.startswith("secret"):
                    raise UploadError("Not this one.")
                content, content_type, width, height = super().prepare(file)
                test.prepared.append((content_type, width, height))
                return content, content_type, width / 2, height / 2

            def data(self, table, own):
                return {"handout": own["handout"]} if "handout" in own else {}

        self.prepared = []
        docs.register_creator(HandoutImageCreator, replace=True)
        self.addCleanup(docs.register_creator, docs.ImageCreator, replace=True)

    def upload(self, fields, name="portrait.png"):
        upload = SimpleUploadedFile(name, image_bytes((200, 100)), "image/png")
        with self.captureOnCommitCallbacks(execute=True):
            return docs.upload(self.table, self.gm, fields, upload, name)

    def test_its_fields_and_prepare_make_the_object(self):
        self.assertIn(
            "* `handout`: true keeps it as a handout.", self.read(docs.ObjectsIndex)
        )
        fields = {"kind": "image", "handout": True, "position": {"x": 0, "y": 0}}
        docs.check_upload(self.table, fields)
        image = self.upload(fields)
        self.assertEqual(self.prepared, [("image/png", 200, 100)])
        self.assertEqual(image.kind, TableObject.KIND_IMAGE)
        self.assertEqual((image.width, image.height), (100, 50))
        self.assertEqual(image.data["handout"], True)
        # The core's own field and checks still apply.
        image = self.upload({"kind": "image", "width": 300}, "map.png")
        self.assertEqual((image.width, image.height), (300, 150))

    def test_its_refusals_are_validation_errors(self):
        self.assertInvalid(
            "handout: expected true or false",
            docs.check_upload,
            self.table,
            {"kind": "image", "handout": "yes"},
        )
        self.assertInvalid(
            "unknown field 'caption' for a image",
            docs.check_upload,
            self.table,
            {"kind": "image", "caption": "x"},
        )
        self.assertInvalid(
            "Not this one.", self.upload, {"kind": "image"}, "secret.png"
        )
        self.assertEqual(TableObject.objects.filter(kind="image").count(), 0)


class MediaCreatorTests(DocsTestCase):
    def test_an_audio_subclass_extends_the_fields_through_super(self):
        class AmbienceCreator(docs.AudioCreator):
            required = ("mood",)

            @property
            def fields(self):
                return {**super().fields, "mood": "What the sound is for."}

            def data(self, table, own):
                return {**super().data(table, own), "mood": own["mood"]}

        docs.register_creator(AmbienceCreator, replace=True)
        self.addCleanup(docs.register_creator, docs.AudioCreator, replace=True)
        self.assertEqual(
            list(docs.creator(TableObject.KIND_AUDIO).fields),
            ["loop", "volume", "mood"],
        )
        self.assertInvalid(
            "mood: required for a media:audio",
            docs.check_upload,
            self.table,
            {"kind": TableObject.KIND_AUDIO, "loop": True},
        )
        fields = {"kind": TableObject.KIND_AUDIO, "loop": True, "mood": "rain"}
        docs.check_upload(self.table, fields)
        upload = SimpleUploadedFile("rain.ogg", b"OggS" + bytes(60), "audio/ogg")
        with self.captureOnCommitCallbacks(execute=True):
            audio = docs.upload(self.table, self.gm, fields, upload, "rain.ogg")
        self.assertEqual(audio.data["mood"], "rain")
        self.assertTrue(audio.data["playback"]["loop"])


class RegistryTests(DocsTestCase):
    def test_the_core_kinds_and_creators_are_registered(self):
        self.assertEqual(
            [creator.kind for creator in docs.creators()],
            [
                "note",
                TableObject.KIND_GMINFO,
                TableObject.KIND_PATH,
                TableObject.KIND_DIE,
                "prop",
                "image",
                "map",
                TableObject.KIND_AUDIO,
                TableObject.KIND_VIDEO,
            ],
        )
        self.assertIsNotNone(docs.kind_doc(TableObject.KIND_MEASURE))
        with self.assertRaises(ValueError):
            docs.register_kind(docs.KindDoc("note", "Notes"))
        with self.assertRaises(ValueError):
            docs.register_creator(type(docs.creator("note")))

    def test_an_extension_adds_a_kind_with_an_action(self):
        def ring(table, obj, value, user):
            return "; it rang" if value else None

        docs.register_kind(
            docs.KindDoc(
                "bells:bell",
                "Bells",
                {"tone": "a note name"},
                summary=lambda obj, data: [f"tone {data.get('tone')}"],
                actions={"ring": docs.Action("true rings it", ring)},
            )
        )
        self.addCleanup(docs.unregister_kind, "bells:bell")
        bell = make_object(
            self.table, kind="bells:bell", name="Bell", data={"tone": "c"}
        )
        text = self.read(docs.ObjectDoc, id=bell.pk)
        self.assertIn('"ring": "true rings it"', text)
        self.assertIn('description: "bells:bell, tone c, cell', text)
        self.assertIn("## Bells", self.read(docs.ObjectsIndex))
        answer = self.write_object(bell, {"ring": True})
        self.assertTrue(answer.endswith("; it rang"))
        # The core's operations change only the kinds the protocol knows.
        self.assertInvalid(
            "can't be changed here", self.write_object, bell, {"data": {"tone": "d"}}
        )

    def test_a_host_replaces_a_creator_and_adds_its_own(self):
        original = type(docs.creator("image"))

        class HandoutImage(original):
            @property
            def fields(self):
                return {**super().fields, "keep_as": "a handout"}

        class Lantern(docs.Creator):
            kind = "host:lantern"
            description = "A lantern of the host."
            fields = {"bright": "true or false"}

            def size(self, table, fields, position):
                return 40, 40

            def create(self, table, user, fields, values):
                data = {"text": "lantern"}
                return operations.create_object(
                    table, user, "note", {**values, "data": data}
                )

        docs.register_creator(HandoutImage, replace=True)
        self.addCleanup(docs.register_creator, original, replace=True)
        docs.register_creator(Lantern)
        self.addCleanup(docs.unregister_creator, "host:lantern")
        text = self.read(docs.ObjectsIndex)
        self.assertIn("* `keep_as`: a handout", text)
        self.assertIn("### host:lantern\\n\\nA lantern of the host.", repr(text))
        lantern = self.create(
            {"kind": "host:lantern", "bright": True, "position": {"x": 0, "y": 0}}
        )
        self.assertEqual((lantern.x, lantern.y, lantern.width), (0, 0, 40))

    def test_a_host_adds_its_frontmatter_and_a_document(self):
        class Host(docs.DefaultDocHost):
            def table_frontmatter(self, table, ctx):
                return {"campaign": "/campaigns/ruins.md", "cursors": None}

            def table_owner(self, table):
                return "campaign Ruins"

            def object_frontmatter(self, obj, ctx):
                return {"plot_item": None}

            def absolute_url(self, url):
                return f"https://example.org{url}"

        class Sources(docs.Doc):
            def read(self):
                return "sources"

        docs.set_host(Host())
        docs.register_document(
            "tables/<int:table>/sources.md", Sources, "table-sources"
        )
        self.addCleanup(docs.unregister_document, "table-sources")
        with self.assertRaises(ValueError):
            docs.register_document("tables/<int:table>/x.md", Sources, "table-sources")
        with self.assertRaises(ValueError):
            docs.register_document("other/x.md", Sources, "other")
        text = self.read()
        self.assertTrue(text.startswith('---\ntype: "table"'))
        keys = list(docs.read_frontmatter(text))
        # As PhaseSix serves it: the host's links after "editable" and "fields".
        self.assertEqual(
            keys[:7],
            [
                "type",
                "title",
                "description",
                "resource",
                "editable",
                "fields",
                "campaign",
            ],
        )
        self.assertEqual(keys[7], "objects")
        self.assertIn('campaign: "/campaigns/ruins.md"', text)
        self.assertNotIn("\ncursors:", text)
        self.assertIn(f'sources: "/tables/{self.table.pk}/sources.md"', text)
        self.assertIn("Virtual table of the campaign Ruins, 0 objects.", text)
        self.assertIn('resource: "https://example.org/', text)
        self.assertIn(
            f"Things to add: /tables/{self.table.pk}/sources.md.",
            self.read(docs.ObjectsIndex),
        )
        match = resolve(f"/tables/{self.table.pk}/sources.md", urlconf=doc_tables)
        self.assertIs(match.func, Sources)


class FrontmatterOrderTests(DocsTestCase):
    def test_the_table_frontmatter_has_phasesixs_order(self):
        """PhaseSix's table document (knowledge/kinds/tables.py TableDoc.read)
        writes its scope and ``master`` after ``fields`` and before ``objects``,
        and leaves ``player_permissions`` out for a master table."""

        class PhaseSixHost(docs.DefaultDocHost):
            def table_frontmatter(self, table, ctx):
                return {
                    "campaign": "/campaigns/ruins.md",
                    "image_prompt": "/worlds/eldor/image-prompt.md",
                    "master": True,
                    "player_permissions": None,
                }

        docs.set_host(PhaseSixHost())
        docs.register_document(
            "tables/<int:table>/sources.md", docs.Doc, "table-sources"
        )
        self.addCleanup(docs.unregister_document, "table-sources")
        self.table.cloth_image = "table/cloth.png"
        self.table.start_view = {"x": 0, "y": 0, "scale": 1}
        self.table.save()
        self.assertEqual(
            list(docs.read_frontmatter(self.read())),
            [
                "type",
                "title",
                "description",
                "resource",
                "editable",
                "fields",
                "campaign",
                "image_prompt",
                "master",
                "objects",
                "sources",
                "background_color",
                "cloth_image",
                "pattern",
                "grid_defaults",
                "start_view",
                "effect",
                "cursors",
            ],
        )


class RouteTests(TestCase):
    def test_the_routes_and_their_names(self):
        object_id = uuid.uuid4()
        for path, name, kwargs in (
            ("/tables/3.md", "table", {"table": 3}),
            ("/tables/3/objects/index.md", "table-objects", {"table": 3}),
            (
                f"/tables/3/objects/{object_id}.md",
                "table-object",
                {"table": 3, "id": object_id},
            ),
        ):
            with self.subTest(path=path):
                match = resolve(path, urlconf=doc_tables)
                self.assertEqual((match.url_name, match.kwargs), (name, kwargs))

    def test_hosts_reach_the_documents_through_the_api(self):
        self.assertIn("docs", api.__all__)
        self.assertIs(api.docs, docs)
        for name in docs.__all__:
            self.assertTrue(hasattr(docs, name), name)

    def test_the_texts_for_a_hosts_documents(self):
        self.assertIn("/tables/1/index.md", docs.tables_line("/tables/1/index.md"))
        self.assertIn(TableObject.KIND_GMINFO, docs.PROMPT_NOTES)
        self.assertIn(", ".join(map(str, protocol.DIE_SIDES)), docs.DICE_HELP)
