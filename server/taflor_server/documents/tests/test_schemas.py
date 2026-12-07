"""The schemas of document types (``documents.schemas``): their limits, the validation
budget and its worst case."""

import json
import time

from taflor_server.documents import schemas
from taflor_server.documents.errors import DOC_INVALID
from taflor_server.documents.tests.helpers import DocumentTestCase
from taflor_server.protocol import PAYLOAD_TOO_LARGE

#: A generous ceiling for the worst case in a test run on a busy machine: without the
#: budget the checks below take seconds. The measured numbers are in the report of M3-2.
CEILING = 1.0


class SchemaLimitsTest(DocumentTestCase):
    def write(self, schema):
        (self.folders["pbta"] / "schemas/move.json").write_text(json.dumps(schema))

    def create_move(self, data):
        return self.create(type="item", subtype="move", name="Move", data=data)

    def test_a_schema_past_256_kib_is_unusable(self):
        self.write({"type": "object", "description": "x" * (256 * 1024)})
        with self.assertLogs("taflor_server.documents.schemas", "WARNING"):
            error = self.assertRefused(DOC_INVALID, self.create_move, {})
        self.assertIn("256 KB", str(error))

    def test_a_schema_past_8192_subschemas_is_unusable(self):
        leaf = {
            "$defs": {
                "x": {
                    "type": "object",
                    "properties": {f"p{i}": {"type": "integer"} for i in range(100)},
                }
            }
        }
        leaf["type"] = "object"
        leaf["properties"] = {f"r{i}": {"$ref": "#/$defs/x"} for i in range(90)}
        self.write(leaf)
        with self.assertLogs("taflor_server.documents.schemas", "WARNING"):
            self.assertRefused(DOC_INVALID, self.create_move, {})

    def test_the_limited_marker_is_a_known_keyword(self):
        self.write(
            {
                "type": "object",
                "properties": {"text": {"type": "string", "x-taflor-limited": True}},
            }
        )
        self.create_move({"text": "x"})
        self.assertEqual(
            schemas.entry(
                self.game, self.locks[self.game.pk], "pbta", "item", "move"
            ).limited_keys,
            {"text"},
        )

    def test_other_x_keywords_are_refused(self):
        self.write({"type": "object", "x-other": 1})
        with self.assertLogs("taflor_server.documents.schemas", "WARNING"):
            self.assertRefused(DOC_INVALID, self.create_move, {})

    def test_schemas_are_compiled_once_per_plugin_version(self):
        self.write(
            MOVE_TEXT := {"type": "object", "properties": {"text": {"type": "string"}}}
        )
        self.create_move({"text": "x"})
        self.write({"type": "object", "properties": {"text": {"type": "integer"}}})
        self.create_move({"text": "still a string"})
        self.assertTrue(MOVE_TEXT)


class WorstCaseTest(DocumentTestCase):
    """A schema at the limits, built to be slow, against a 256 KiB document: the budget
    stops the check (``payload.too_large``) instead of letting it run for seconds."""

    def check(self, schema, data):
        (self.folders["pbta"] / "schemas/move.json").write_text(json.dumps(schema))
        # Compiled ahead, as store.create does before the game's lock.
        schemas.entry(self.game, self.locks[self.game.pk], "pbta", "item", "move")
        size = len(json.dumps({"name": "Move", "data": data}, separators=(",", ":")))
        self.assertLessEqual(size, 256 * 1024)
        self.assertGreater(size, 150 * 1024)
        started = time.perf_counter()
        self.assertRefused(
            PAYLOAD_TOO_LARGE,
            self.create,
            type="item",
            subtype="move",
            name="Move",
            data=data,
        )
        self.assertLess(time.perf_counter() - started, CEILING)

    def test_failing_anyof_branches_for_every_item(self):
        branches = [
            {
                "type": "object",
                "required": [f"k{i}"],
                "properties": {f"k{i}": {"type": "integer"}},
            }
            for i in range(1300)
        ]
        self.check(
            {
                "type": "object",
                "properties": {"a": {"type": "array", "items": {"anyOf": branches}}},
            },
            {"a": [{"z": 1}] * 20_000},
        )

    def test_conditionals_for_every_item(self):
        conditional = {
            "if": {"type": "object", "required": ["a"]},
            "then": {"properties": {"a": {"not": {"type": "string"}}}},
            "else": {"dependentSchemas": {"b": {"required": ["c"]}}},
        }
        self.check(
            {
                "type": "object",
                "properties": {"a": {"type": "array", "items": conditional}},
            },
            {"a": [{"a": 1, "b": 2, "c": 3}] * 10_000},
        )

    def test_many_refs_for_every_item(self):
        defs = {
            f"d{i}": {
                "type": "object",
                "properties": {
                    "x": {"type": "array", "items": {"type": "integer", "maximum": 5}}
                },
            }
            for i in range(200)
        }
        self.check(
            {
                "$defs": defs,
                "type": "object",
                "properties": {
                    "a": {
                        "type": "array",
                        "items": {
                            "allOf": [{"$ref": f"#/$defs/d{i}"} for i in range(200)]
                        },
                    }
                },
            },
            {"a": [{"x": [1, 2, 3, 4, 5, 1, 2, 3, 4, 5]}] * 7_000},
        )

    def test_a_large_document_of_text_passes(self):
        (self.folders["pbta"] / "schemas/move.json").write_text(
            json.dumps({"type": "object", "properties": {"text": {"type": "string"}}})
        )
        self.create(
            type="item", subtype="move", name="Move", data={"text": "x" * 250_000}
        )
