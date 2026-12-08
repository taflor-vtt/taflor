"""The declarative dice spec (``dice_spec``, SPEC §8.5): the shared vectors of
``protocol/conformance/dice/v1.json``, the caps, and which game gets which dice
(``DefaultHost.dice_system``)."""

import json
import random
import re
import time
from types import SimpleNamespace
from unittest.mock import patch

import taflor_protocol
from django.test import SimpleTestCase, TestCase

from taflor_server import bundled, dice, dice_spec
from taflor_server.host import DefaultHost, InitiativeSpec, SourceRecord, SourceRef
from taflor_server.models import Game, Table

VECTORS = json.loads(
    (taflor_protocol.conformance_dir() / "dice" / "v1.json").read_text(encoding="utf-8")
)


class Draws:
    """A random source that gives the vector's faces in order."""

    def __init__(self, faces):
        self.faces = list(faces)

    def randint(self, low, high):
        value = self.faces.pop(0)
        assert low <= value <= high, (low, value, high)
        return value


class VectorTests(SimpleTestCase):
    def test_rolls(self):
        for vector in VECTORS["rolls"]:
            with self.subTest(vector["name"]):
                system = dice_spec.SpecSystem("test", vector["spec"])
                if vector.get("error"):
                    with self.assertRaises(ValueError):
                        system.parse(vector["expression"])
                    continue
                draws = Draws(vector["draws"])
                result = system.evaluate(system.parse(vector["expression"]), {}, draws)
                self.assertEqual(draws.faces, [], "the vector gives more faces")
                expected = vector["result"]
                self.assertEqual(result.total, expected["total"])
                self.assertEqual(
                    [[face.sides, face.value, face.exploded] for face in result.dice],
                    expected["dice"],
                )
                self.assertEqual(result.classes, expected["classes"])
                self.assertEqual(result.summary, expected.get("summary"))
                self.assertEqual(result.detail["modifier"], expected["modifier"])
                self.assertEqual(result.detail.get("dropped"), expected.get("dropped"))
                self.assertEqual(result.expression, vector["expression"].strip())

    def test_actor_expressions(self):
        for vector in VECTORS["actor"]:
            with self.subTest(vector["name"]):
                self.assertEqual(
                    dice_spec.actor_expression(vector["expression"], vector["data"]),
                    vector["result"],
                )
                # The result is an expression of the spec.
                dice_spec.SpecSystem("test", {}).parse(vector["result"])

    def test_the_vectors_expressions_are_the_schemas(self):
        # What a manifest may write (dice/v1.json) the interpreter takes.
        pattern = re.compile(
            taflor_protocol.schema("dice/v1.json")["$defs"]["expression"]["pattern"]
        )
        for vector in VECTORS["rolls"]:
            expression = vector["expression"]
            if vector.get("error") or expression.startswith("@"):
                continue
            with self.subTest(expression):
                self.assertTrue(pattern.search(expression.replace(" - ", " -")))


class CapTests(SimpleTestCase):
    def test_a_roll_draws_a_bounded_number_of_faces(self):
        # 100 dice that always explode: 11 faces each, never more.
        system = dice_spec.SpecSystem("test", {"explode": True})
        always_high = SimpleNamespace(randint=lambda low, high: high)
        result = system.evaluate(system.parse("100d2"), {}, always_high)
        self.assertEqual(len(result.dice), 100 * (dice_spec.MAX_EXPLOSIONS + 1))
        self.assertEqual(result.total, 2 * 100 * (dice_spec.MAX_EXPLOSIONS + 1))

    def test_long_and_odd_input_is_refused_quickly(self):
        system = dice_spec.SpecSystem("test", {"rolls": {"a": {"expression": "@a"}}})
        for text in (
            "2d6" + "+1" * 99,
            "2d6" + " " * 20000 + "x",
            "1" * 20000,
            "@a",
            "@a+1",
            None,
            42,
        ):
            started = time.perf_counter()
            with self.assertRaises(ValueError):
                system.parse(text)
            self.assertLess(time.perf_counter() - started, 0.05)

    def test_a_spec_from_a_manifest_with_odd_values_rolls_plainly(self):
        # The pipeline checks manifests, a dev link may still bring anything.
        system = dice_spec.SpecSystem(
            "test", {"explode": "yes", "success": "5", "classes": [1, {"name": 2}]}
        )
        result = system.evaluate(system.parse("2d6"), {}, Draws([6, 5]))
        self.assertEqual((result.total, result.classes), (11, []))

    def test_a_blank_label_text_breaks_no_roll(self):
        # The manifest's schema refuses it; a dev link may still bring one.
        # The roll keeps the other texts, or has no line without English.
        labels = (
            ({"en": "Hit", "de": "  ", "Not a language": "x"}, {"en": "Hit"}),
            ({"en": " \n ", "de": "Treffer"}, None),
            ({"de": "Treffer"}, None),
        )
        for label, summary in labels:
            with self.subTest(label=label):
                system = dice_spec.SpecSystem(
                    "test",
                    {"classes": [{"name": "hit", "total": {"min": 2}, "label": label}]},
                )
                result = system.evaluate(system.parse("2d6"), {}, Draws([1, 1]))
                self.assertEqual(result.summary, summary)
                self.assertEqual(dice.roll_message(result, None)["summary"], summary)
        many = {
            "en": "Hit",
            **{
                "x" + chr(97 + index // 26) + chr(97 + index % 26): "x"
                for index in range(40)
            },
        }
        system = dice_spec.SpecSystem(
            "test", {"classes": [{"name": "hit", "total": {}, "label": many}]}
        )
        result = system.evaluate(system.parse("1d6"), {}, Draws([3]))
        self.assertEqual(
            len(dice.roll_message(result, None)["summary"]), dice.SUMMARY_LANGS
        )


class InitiativeTests(SimpleTestCase):
    def test_the_sources_own_spec_first(self):
        own = InitiativeSpec("1d6+2", label="Initiative (Quick)")
        record = SourceRecord(SourceRef("x", "y", "1"), "Mira", None, initiative=own)
        system = dice_spec.SpecSystem("test", {"initiative": "1d20"})
        self.assertIs(system.initiative(record, None), own)

    def test_the_specs_expression_else(self):
        system = dice_spec.SpecSystem("test", {"initiative": "1d20"})
        spec = system.initiative(None, None)
        self.assertEqual(spec.expression, "1d20")
        self.assertIn("1d20", spec.label)

    def test_by_hand_without_one(self):
        for spec in ({}, {"initiative": None}):
            self.assertIsNone(dice_spec.SpecSystem("test", spec).initiative(None, None))


def plugin(plugin_id, kind, manifest=None):
    return SimpleNamespace(
        id=plugin_id,
        version="1.0.0",
        kind=kind,
        manifest={"id": plugin_id, "kind": kind, **(manifest or {})},
    )


class GameSystemTests(TestCase):
    """Which dice ``DefaultHost`` gives a game (SPEC §5.8, §8.1)."""

    @classmethod
    def setUpTestData(cls):
        cls.game = Game.objects.create(key="g", name="G")
        cls.table = Table.objects.create(game=cls.game, name="T")

    def dice_of(self, system, plugins):
        self.table.game.system = system
        with patch.object(bundled, "plugins", return_value=plugins):
            return DefaultHost().dice_system(self.table)

    def test_no_system_no_dice(self):
        self.assertIsNone(self.dice_of("", [plugin("standard", "system")]))

    def test_a_system_plugin_gives_its_spec(self):
        found = self.dice_of(
            "pbta", [plugin("pbta", "system", {"dice": {"initiative": "1d6"}})]
        )
        self.assertEqual((found.id, found.spec), ("pbta", {"initiative": "1d6"}))

    def test_a_host_system_with_a_client_plugin_of_its_id_gives_none(self):
        # PhaseSix: Game.system "phasesix", a client plugin "phasesix" on.
        self.assertIsNone(self.dice_of("phasesix", [plugin("phasesix", "client")]))

    def test_a_host_system_without_a_plugin_gives_none(self):
        self.assertIsNone(self.dice_of("phasesix", [plugin("standard", "system")]))

    def test_the_bundled_standard_is_a_system_with_the_plain_spec(self):
        self.table.game.system = "standard"
        found = DefaultHost().dice_system(self.table)
        self.assertEqual((found.id, found.spec), ("standard", {}))

    def test_standard_rolls_as_the_core_without_a_system(self):
        # The same results and message fields as dice.roll_expression without one.
        self.table.game.system = "standard"
        for expression in ("2d6+1", " d20 ", "3W6 - 2"):
            with self.subTest(expression):
                random.seed(7)
                ours = dice.roll_expression(self.table, expression)
                self.table.game.system = ""
                random.seed(7)
                core = dice.roll_expression(self.table, expression)
                self.table.game.system = "standard"
                self.assertEqual(ours, core)

    def test_a_game_that_stores_no_lock_costs_no_query(self):
        self.table.game.system = "standard"
        with self.assertNumQueries(0):
            DefaultHost().dice_system(self.table)
