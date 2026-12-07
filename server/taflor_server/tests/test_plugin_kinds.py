"""Plugin object kinds on the server (SPEC §7.7, ``plugin_kinds``): the
bounds of a ``dataSchema``, the budget of one check, and a bundled and an
installed plugin's kind created, changed and refused through the socket."""

import json
import shutil
import tempfile
from pathlib import Path

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from taflor_server import bundled, locks, plugin_kinds, protocol
from taflor_server.installs.tests.archives import plugin
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.testing.fixtures import make_table
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.test_bundled import FIXTURES
from taflor_server.tests.test_locks import MAIN, InstallMixin
from taflor_server.tests.utils import create_table_world

LANTERN = "fixture-base:lantern"
SIGN = "fixture-base:sign"
LAMP = "glow:lamp"

LANTERN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"lit": {"type": "boolean"}, "label": {"type": "string"}},
}
SIGN_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string", "maxLength": 40}},
}


def spec(schema, **fields):
    return plugin_kinds.KindSpec("test:kind", "test", fields, schema)


def refused(test, call, *args, code=protocol.PAYLOAD_INVALID):
    with test.assertRaises(ProtocolError) as caught:
        call(*args)
    test.assertEqual(caught.exception.code, code, str(caught.exception))
    return str(caught.exception)


class SchemaProblemsTests(SimpleTestCase):
    def test_a_plain_schema_passes(self):
        self.assertEqual(plugin_kinds.schema_problems(LANTERN_SCHEMA), [])
        self.assertEqual(
            plugin_kinds.schema_problems(
                {
                    "$schema": plugin_kinds.SCHEMA_DIALECT,
                    "$defs": {"point": {"type": "number"}},
                    "type": "array",
                    "items": {"$ref": "#/$defs/point"},
                    "uniqueItems": True,
                    "maxItems": 10,
                    "properties": {"tag": {"enum": ["a", 1, None, True]}},
                }
            ),
            [],
        )
        self.assertEqual(plugin_kinds.schema_problems(True), [])

    def problem(self, schema, size=None):
        problems = plugin_kinds.schema_problems(schema, size=size)
        self.assertEqual(len(problems), 1, problems)
        return problems[0]

    def test_size_depth_and_dialect(self):
        self.assertIn("larger than 16 KB", self.problem({}, size=16 * 1024 + 1))
        deep = {}
        for _level in range(20):
            deep = {"items": deep}
        self.assertIn("nests deeper than 16", self.problem(deep))
        self.assertIn("no JSON Schema", self.problem({"type": 5}))
        self.assertIn(
            "no draft 2020-12",
            self.problem({"$schema": "http://json-schema.org/draft-07/schema#"}),
        )

    def test_keywords_outside_the_allowlist(self):
        for keyword, value in (
            ("pattern", "^(a+)+$"),
            ("patternProperties", {"^a": {}}),
            ("unevaluatedProperties", False),
            ("$id", "https://example.org/x"),
            ("$dynamicRef", "#x"),
            ("x-custom", 1),
        ):
            with self.subTest(keyword):
                self.assertIn(
                    f"keyword {keyword} is not allowed",
                    self.problem({"properties": {"a": {keyword: value}}}),
                )

    def test_unique_items_needs_a_small_max_items(self):
        for schema in (
            {"uniqueItems": True},
            {"uniqueItems": True, "maxItems": 257},
        ):
            self.assertIn("maxItems of at most 256", self.problem(schema))
        self.assertEqual(
            plugin_kinds.schema_problems({"uniqueItems": False}), [], "off is fine"
        )

    def test_enum_and_const_hold_scalars_only(self):
        for schema in ({"enum": ["a", {"b": 1}]}, {"const": [1, 2]}):
            self.assertIn("strings, numbers, booleans and null", self.problem(schema))

    def test_refs_stay_inside_and_their_expansion_is_bounded(self):
        for ref in ("#/definitions/a", "https://example.org/s", "#/$defs/missing"):
            self.assertIn("points outside", self.problem({"$ref": ref}))
        self.assertEqual(
            plugin_kinds.schema_problems({"$defs": {"a": {"$ref": "#/$defs/b"}}}),
            ["$ref #/$defs/b points outside the schema's $defs"],
        )
        cycle = {
            "$defs": {
                "a": {"$ref": "#/$defs/b"},
                "b": {"items": {"$ref": "#/$defs/a"}},
            },
            "$ref": "#/$defs/a",
        }
        self.assertIn("$ref cycle", self.problem(cycle))
        self.assertIn("$ref cycle", self.problem({"items": {"$ref": "#"}}))
        # Each level doubles the schema: d1 stands for 1021 subschemas.
        defs = {
            f"d{i}": {"allOf": [{"$ref": f"#/$defs/d{i + 1}"}] * 2} for i in range(9)
        }
        defs["d9"] = {"type": "integer"}
        self.assertIn(
            "more than 512 subschemas",
            self.problem({"$defs": defs, "$ref": "#/$defs/d1"}),
        )
        # 3 + 2 * 253 below d2, and the root and its $ref: 511.
        self.assertEqual(
            plugin_kinds.schema_problems({"$defs": defs, "$ref": "#/$defs/d2"}), []
        )


class CheckDataTests(SimpleTestCase):
    def test_data_is_checked_without_its_ext(self):
        kind = spec(LANTERN_SCHEMA)
        plugin_kinds.check_data(kind, {"lit": True, "ext": {"other": {"x": 1}}})
        message = refused(self, plugin_kinds.check_data, kind, {"lit": "yes"})
        self.assertEqual(message, "data doesn't match the kind test:kind at $.lit")

    def test_a_long_path_is_cut(self):
        kind = spec({"additionalProperties": {"type": "integer"}})
        message = refused(self, plugin_kinds.check_data, kind, {"k" * 500: "x"})
        self.assertTrue(message.endswith("…"), message)
        self.assertLess(len(message), 300)

    def test_large_whole_numbers_and_deep_data_are_refused(self):
        kind = spec(True)
        plugin_kinds.check_data(kind, {"n": 2**53 - 1, "m": -(2**53 - 1), "f": 1e300})
        self.assertIn(
            "whole number",
            refused(self, plugin_kinds.check_data, kind, {"n": [-(2**53)]}),
        )
        deep = [1]
        for _level in range(20):
            deep = [deep]
        refused(
            self,
            plugin_kinds.check_data,
            kind,
            {"d": deep},
            code=protocol.PAYLOAD_TOO_LARGE,
        )

    def test_unique_items(self):
        kind = spec({"properties": {"a": {"uniqueItems": True, "maxItems": 256}}})
        check = plugin_kinds.check_data
        check(kind, {"a": [f"tag{i}" for i in range(256)]})
        check(kind, {"a": [1, True, "1", None, 0, False]})
        check(kind, {"a": [{"k": i} for i in range(20)]})
        for duplicate in ([1, 1.0], ["a", "b", "a"], [{"k": [1]}, {"k": [1]}]):
            with self.subTest(duplicate):
                refused(self, check, kind, {"a": duplicate})

    def test_the_budget_stops_a_check_that_would_take_minutes(self):
        # 500 branches, only the last matching, for each of 5,000 items: the
        # check refuses after the budget instead of trying 2.5 million.
        branches = [{"const": -i - 1} for i in range(500)] + [{"type": "integer"}]
        kind = spec({"properties": {"a": {"items": {"anyOf": branches}}}})
        self.assertEqual(plugin_kinds.schema_problems(kind.schema), [])
        plugin_kinds.check_data(kind, {"a": [1]})
        message = refused(
            self,
            plugin_kinds.check_data,
            kind,
            {"a": [1] * 5000},
            code=protocol.PAYLOAD_TOO_LARGE,
        )
        self.assertEqual(message, "data of the kind test:kind is too large to check")
        self.assertIsNone(plugin_kinds._left.get(), "the budget is the check's own")
        # Many objects of a dozen fields pass.
        point = {
            "type": "object",
            "properties": {"x": {"type": "number"}, "y": {"type": "number"}},
            "required": ["x", "y"],
            "additionalProperties": False,
        }
        kind = spec({"properties": {"points": {"items": point}}})
        plugin_kinds.check_data(
            kind, {"points": [{"x": i, "y": i} for i in range(400)]}
        )

    def test_absent_properties_count_too(self):
        # jsonschema looks up each of the 509 names in each empty object:
        # 3,000 of them (8 KB) took 107 ms before the names were counted.
        names = {f"p{i}": {} for i in range(509)}
        kind = spec({"properties": {"a": {"items": {"properties": names}}}})
        self.assertEqual(plugin_kinds.schema_problems(kind.schema), [])
        plugin_kinds.check_data(kind, {"a": [{}] * 40})
        refused(
            self,
            plugin_kinds.check_data,
            kind,
            {"a": [{}] * 3000},
            code=protocol.PAYLOAD_TOO_LARGE,
        )
        kind = spec({"properties": {"a": {"items": {"dependentSchemas": names}}}})
        refused(
            self,
            plugin_kinds.check_data,
            kind,
            {"a": [{}] * 3000},
            code=protocol.PAYLOAD_TOO_LARGE,
        )

    def test_player_fields_never_hand_out_the_gms_fields(self):
        kind = spec(
            True,
            playerFields={
                "update": ["x", "hidden", "locked", "layer", "controlled_by", "data.a"]
            },
        )
        self.assertEqual(kind.player_object_fields, ("x", "data"))

    def test_errors_print_no_data(self):
        copy = plugin_kinds._cheap({"a": ["x" * 1000, {"b": 1}]})
        self.assertEqual(repr(copy), "{…}")
        self.assertEqual(repr(copy["a"]), "[…]")
        self.assertEqual(repr(copy["a"][0]), "'…'")
        self.assertEqual(copy, {"a": ["x" * 1000, {"b": 1}]})
        self.assertEqual((copy.nodes, copy["a"].nodes), (5, 4))


def lantern_bundle(test, lantern=None):
    """The fixture plugins, fixture-base's lantern declared with ``lantern``
    (default: everything a kind may declare) and a fixed-size sign."""
    folder = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, folder)
    shutil.copytree(FIXTURES / "fixture-base", folder / "fixture-base")
    base = folder / "fixture-base"
    manifest = json.loads((base / "table-plugin.json").read_text())
    if lantern is None:
        lantern = {
            "dataSchema": "kinds/lantern.json",
            "layer": "objects",
            "unit": "cell",
            "minSize": 0.5,
            "maxSize": 2,
            "carriedByMaps": True,
            "defaults": {"width": 1, "height": 1, "data": {"lit": False}},
            "playerFields": {
                "create": True,
                # The GM's fields, listed or not, stay the GM's.
                "update": ["x", "y", "data.lit", "hidden", "locked", "controlled_by"],
            },
        }
        (base / "kinds" / "lantern.json").write_text(json.dumps(LANTERN_SCHEMA))
    (base / "kinds" / "sign.json").write_text(json.dumps(SIGN_SCHEMA))
    manifest["contributes"]["objectKinds"] = {
        "lantern": lantern,
        "sign": {
            "dataSchema": "kinds/sign.json",
            "layer": "tokens",
            "fixedSize": True,
            "defaults": {"width": 80, "height": 40},
        },
    }
    (base / "table-plugin.json").write_text(json.dumps(manifest))
    return bundled.discover(folder)


class SocketMixin(TableSocketTestMixin):
    def create(self, socket, kind, **fields):
        socket.send_json_to(
            {"type": "object.create", "kind": kind, "request": "r", **fields}
        )
        messages = [socket.receive_json_from()]
        while messages[-1]["type"] not in ("object.created", "error"):
            messages.append(socket.receive_json_from())
        reply = messages[-1]
        if reply["type"] == "error":
            return reply
        return TableObject.objects.get(pk=reply["id"])

    def update(self, socket, obj, **patch):
        socket.send_json_to(
            {"type": "object.update", "id": str(obj.pk), "patch": patch}
        )
        reply = socket.receive_json_from()
        socket.receive_all()
        return reply

    def assert_error(self, reply, code):
        self.assertEqual((reply["type"], reply.get("code")), ("error", code), reply)


class BundledKindTests(SocketMixin, TestCase):
    """``fixture-base:lantern`` as a bundled plugin brings it."""

    def setUp(self):
        super().setUp()
        create_table_world(self)
        using = bundled.using(lantern_bundle(self))
        using.__enter__()
        self.addCleanup(using.__exit__, None, None, None)
        self.gm_socket = self.join(self.gm)
        self.player_socket = self.join(self.player)

    def test_the_gm_creates_and_changes_one(self):
        lantern = self.create(self.gm_socket, LANTERN, x=10, y=20, data={"lit": True})
        self.assertEqual(
            (lantern.layer, lantern.data, lantern.width, lantern.height),
            ("objects", {"lit": True}, 64.0, 64.0),
            "the default size, one cell without a map under it",
        )
        reply = self.update(self.gm_socket, lantern, data={"label": "Hall"})
        self.assertEqual(reply["type"], "object.upserted", reply)
        lantern.refresh_from_db()
        self.assertEqual(lantern.data, {"lit": True, "label": "Hall"})

    def test_data_is_checked_and_the_layer_is_fixed(self):
        self.assert_error(
            self.create(self.gm_socket, LANTERN, x=0, y=0, data={"lit": "yes"}),
            protocol.PAYLOAD_INVALID,
        )
        self.assert_error(
            self.create(self.gm_socket, LANTERN, x=0, y=0, layer="tokens"),
            protocol.PAYLOAD_INVALID,
        )
        lantern = self.create(self.gm_socket, LANTERN, x=0, y=0)
        self.assertEqual(lantern.data, {"lit": False}, "the default data")
        self.assert_error(
            self.update(self.gm_socket, lantern, data={"colour": "red"}),
            protocol.PAYLOAD_INVALID,
        )
        self.assert_error(
            self.update(self.gm_socket, lantern, layer="map"), protocol.PAYLOAD_INVALID
        )
        lantern.refresh_from_db()
        self.assertEqual((lantern.layer, lantern.data), ("objects", {"lit": False}))

    def test_sizes_are_clamped_in_cells(self):
        lantern = self.create(self.gm_socket, LANTERN, x=0, y=0, width=500, height=5)
        self.assertEqual((lantern.width, lantern.height), (128.0, 32.0))
        self.update(self.gm_socket, lantern, width=1000, height=10)
        lantern.refresh_from_db()
        self.assertEqual((lantern.width, lantern.height), (128.0, 32.0))

    def test_a_fixed_size_kind_keeps_its_size(self):
        sign = self.create(
            self.gm_socket, SIGN, x=0, y=0, width=300, data={"text": "Inn"}
        )
        self.assertEqual((sign.layer, sign.width, sign.height), ("tokens", 80.0, 40.0))
        self.assert_error(
            self.update(self.gm_socket, sign, width=120), protocol.PAYLOAD_INVALID
        )
        reply = self.update(self.gm_socket, sign, width=80, x=5)
        self.assertEqual(reply["type"], "object.upserted", reply)

    def test_a_player_creates_and_changes_only_what_player_fields_name(self):
        lantern = self.create(self.player_socket, LANTERN, x=0, y=0)
        self.assertEqual(list(lantern.controlled_by.all()), [self.player])
        reply = self.update(self.player_socket, lantern, x=40, data={"lit": True})
        self.assertEqual(reply["type"], "object.upserted", reply)
        lantern.refresh_from_db()
        self.assertEqual((lantern.x, lantern.data), (40.0, {"lit": True}))
        self.assert_error(
            self.update(self.player_socket, lantern, data={"label": "Mine"}),
            protocol.ROLE_DENIED,
        )
        self.assert_error(
            self.update(self.player_socket, lantern, width=100), protocol.ROLE_DENIED
        )
        for patch in ({"hidden": True}, {"locked": True}, {"controlled_by": []}):
            with self.subTest(patch):
                self.assert_error(
                    self.update(self.player_socket, lantern, **patch),
                    protocol.ROLE_DENIED,
                )
        # The sign has no playerFields: the GM's alone.
        self.assert_error(
            self.create(self.player_socket, SIGN, x=0, y=0), protocol.ROLE_DENIED
        )
        lantern.refresh_from_db()
        self.assertEqual((lantern.width, lantern.data), (64.0, {"lit": True}))
        self.assertEqual((lantern.hidden, lantern.locked), (False, False))
        self.assertEqual(list(lantern.controlled_by.all()), [self.player])

    def test_a_battlemap_carries_it(self):
        battlemap = TableObject.objects.create(
            table=self.table,
            kind="map",
            layer="map",
            x=0,
            y=0,
            width=1000,
            height=1000,
            data={"grid": {"enabled": True, "size": 50}},
        )
        lantern = self.create(self.gm_socket, LANTERN, x=100, y=100)
        self.assertEqual((lantern.width, lantern.height), (50.0, 50.0), "one cell")
        sign = self.create(self.gm_socket, SIGN, x=300, y=300)
        self.gm_socket.receive_all()
        self.update(self.gm_socket, battlemap, x=200, y=-100)
        lantern.refresh_from_db()
        sign.refresh_from_db()
        self.assertEqual((lantern.x, lantern.y), (300.0, 0.0))
        self.assertEqual((sign.x, sign.y), (300.0, 300.0), "not carried")

    def test_one_update_costs_no_query_more_than_a_core_kinds(self):
        lantern = self.create(self.gm_socket, LANTERN, x=0, y=0)
        note = self.create(self.gm_socket, TableObject.KIND_NOTE, x=0, y=0)
        self.gm_socket.receive_all()
        counts = {}
        for obj in (note, lantern):
            self.update(self.gm_socket, obj, x=10)
            with CaptureQueriesContext(connection) as queries:
                self.update(self.gm_socket, obj, x=20, data={})
            counts[obj.kind] = len(queries)
        self.assertEqual(counts[LANTERN], counts[TableObject.KIND_NOTE], counts)


class FixtureLanternTests(SocketMixin, TestCase):
    """The fixture's lantern as it is: a layer and a schema, nothing for
    players."""

    def setUp(self):
        super().setUp()
        create_table_world(self)
        using = bundled.using(bundled.discover(FIXTURES))
        using.__enter__()
        self.addCleanup(using.__exit__, None, None, None)

    def test_the_gm_only(self):
        gm = self.join(self.gm)
        lantern = self.create(gm, LANTERN, x=0, y=0, data={"lit": True})
        self.assertEqual((lantern.layer, lantern.data), ("objects", {"lit": True}))
        self.assert_error(
            self.create(gm, LANTERN, x=0, y=0, data={"wick": 1}),
            protocol.PAYLOAD_INVALID,
        )
        player = self.join(self.player)
        self.assert_error(self.create(player, LANTERN, x=0, y=0), protocol.ROLE_DENIED)


def lamp(version="1.0.0", **kind):
    """An installed plugin ``glow`` with the kind ``glow:lamp``."""
    return plugin(
        {
            "main.js": MAIN,
            "lib.js": b"export {};\n",
            "kinds/lamp.json": {
                "type": "object",
                "properties": {"glow": {"type": "number", "minimum": 0}},
            },
        },
        id="glow",
        version=version,
        kind="client",
        api="^1.0",
        entry="main.js",
        contributes={
            "objectKinds": {"lamp": {"dataSchema": "kinds/lamp.json", **kind}}
        },
    )


class InstalledKindTests(InstallMixin, SocketMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.install(lamp())
        locks.enable(self.game, "glow")
        self.elsewhere = make_table(seats={"gm-elsewhere": "gm"}, host=self.host)

    def test_a_game_that_enables_the_plugin_takes_its_kind(self):
        here = self.join(self.gm)
        lamp_object = self.create(here, LAMP, x=0, y=0, data={"glow": 2})
        self.assertEqual(lamp_object.data, {"glow": 2})
        self.assert_error(
            self.create(here, LAMP, x=0, y=0, data={"glow": -1}),
            protocol.PAYLOAD_INVALID,
        )
        there = self.join(self.elsewhere["gm-elsewhere"], self.elsewhere.table)
        self.assert_error(self.create(there, LAMP, x=0, y=0), protocol.KIND_UNAVAILABLE)

    def test_an_object_whose_plugin_is_off_is_kept_and_refused(self):
        socket = self.join(self.gm)
        lamp_object = self.create(socket, LAMP, x=0, y=0, data={"glow": 2})
        socket.disconnect()
        locks.disable(self.reload_game(), "glow")
        socket = self.sockets.open(self.table, self.gm)
        socket.connect()
        state = socket.receive_json_from()
        self.assertIn(
            str(lamp_object.pk), [obj["id"] for obj in state["objects"]], "kept, sent"
        )
        self.assert_error(
            self.update(socket, lamp_object, x=50), protocol.KIND_UNAVAILABLE
        )
        lamp_object.refresh_from_db()
        self.assertEqual((lamp_object.x, lamp_object.data), (0.0, {"glow": 2}))

    def reload_game(self):
        return self.game.__class__.objects.get(pk=self.game.pk)

    def test_an_install_with_an_unbounded_schema_is_refused(self):
        from taflor_server.installs import validate

        files = lamp(version="1.1.0")
        files["kinds/lamp.json"] = json.dumps(
            {"properties": {"name": {"pattern": "^(a+)+$"}}}
        ).encode()
        with self.assertRaises(validate.InvalidPlugin) as caught:
            validate.check(files)
        self.assertIn("keyword pattern is not allowed", str(caught.exception))


class NoPluginKindTests(TestCase):
    """Without plugin kinds nothing changes: core and base kinds don't read
    the lock, and a table's lock is taken by its game's id."""

    def setUp(self):
        create_table_world(self)

    def test_core_and_base_kinds_skip_the_lock(self):
        class Boom:
            def kinds(self):
                raise AssertionError("read the lock")

        with locks.using(Boom()):
            for kind in (*TableObject.CORE_KINDS, *TableObject.BUNDLED_KINDS):
                self.assertIsNone(protocol.kind_spec(kind))
                self.assertTrue(protocol.kind_available(kind))

    def test_for_table_reuses_the_current_lock_of_the_tables_game(self):
        # Without its game loaded: reading it would cost a query.
        table = self.table.__class__.objects.get(pk=self.table.pk)
        lock = locks.resolve(self.game)
        seen = []

        @locks.for_table
        def call(table):
            seen.append(locks.current())

        with locks.using(lock), self.assertNumQueries(0):
            call(table)
        self.assertEqual(seen, [lock])
