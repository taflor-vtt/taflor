"""The characters host's dice system (``characters.dice``) on its own. The
cases at a table (the tray, the combat) are the host's tests."""

import ast
import random
from pathlib import Path

from django.test import SimpleTestCase

from taflor_server import dice as core_dice
from taflor_server.host import InitiativeSpec, SourceRecord, SourceRef
from taflor_server.standalone.characters import dice
from taflor_server.standalone.characters.dice import DICE, D20System

#: Rolls at the edges of what the core's standard rolls take.
CASES = (
    "d20",
    "W6",
    " 2 d 6 + 1 ",
    "100d6",
    "101d6",
    "0d6",
    "1d1",
    "1d9999",
    "1d10000",
    "2d6+1d4",
    "1d20+10000",
    "1d20-9999",
    "3D8 - 2",
    "2w10",
    "",
    "d",
    "1d20+",
    "roll 1d20",
)


class Fixed:
    """An ``rng`` whose dice all show ``value``."""

    def __init__(self, value):
        self.value = value

    def randint(self, low, high):
        return self.value


class ParseTests(SimpleTestCase):
    def test_it_takes_what_the_cores_standard_rolls_take(self):
        # The core rolls these itself without a dice system (FakeHost has none).
        for expression in CASES:
            with self.subTest(expression=expression):
                try:
                    core = core_dice.roll_expression(None, expression)
                except ValueError:
                    core = None
                try:
                    plan = DICE.parse(expression)
                except ValueError:
                    plan = None
                self.assertEqual(plan is None, core is None)
                if plan is not None:
                    self.assertEqual(plan.expression, core.expression)
                    self.assertEqual(plan.count, len(core.dice))
                    self.assertEqual(plan.sides, core.dice[0].sides)
                    self.assertEqual(plan.modifier, core.detail["modifier"])

    def test_the_cases_cover_both_answers(self):
        self.assertEqual(DICE.parse("d20").count, 1)
        self.assertEqual(DICE.parse(" 2 d 6 + 1 ").modifier, 1)
        self.assertEqual(DICE.parse("3D8 - 2").modifier, -2)
        for expression in ("101d6", "0d6", "1d1", "2d6+1d4", "1d20+10000"):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                DICE.parse(expression)

    def test_no_text_no_roll(self):
        for value in (None, 20, ["1d20"]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                DICE.parse(value)


class EvaluateTests(SimpleTestCase):
    def test_the_total_is_the_dice_and_the_modifier(self):
        result = DICE.evaluate(DICE.parse("3d6+2"), {}, random.Random(7))
        self.assertEqual(len(result.dice), 3)
        self.assertTrue(
            all(1 <= face.value <= 6 and face.sides == 6 for face in result.dice)
        )
        self.assertEqual(result.total, sum(face.value for face in result.dice) + 2)
        self.assertEqual(result.expression, "3d6+2")
        self.assertEqual(result.detail, {"modifier": 2})
        self.assertFalse(any(face.exploded or face.rerolled for face in result.dice))

    def test_it_draws_with_the_rng_it_is_given(self):
        plan = DICE.parse("4d10")
        first = DICE.evaluate(plan, {}, random.Random(3))
        second = DICE.evaluate(plan, {}, random.Random(3))
        self.assertEqual(first.dice, second.dice)

    def test_a_single_d20_marks_a_20_and_a_1(self):
        for expression in ("1d20", "d20", "1d20+5", "1W20-3"):
            plan = DICE.parse(expression)
            with self.subTest(expression=expression):
                self.assertEqual(DICE.evaluate(plan, {}, Fixed(20)).classes, ["crit"])
                self.assertEqual(DICE.evaluate(plan, {}, Fixed(1)).classes, ["fail"])
                self.assertEqual(DICE.evaluate(plan, {}, Fixed(12)).classes, [])

    def test_other_rolls_have_no_classes(self):
        for expression, value in (("2d20", 20), ("2d20", 1), ("1d6", 1), ("1d100", 20)):
            with self.subTest(expression=expression, value=value):
                result = DICE.evaluate(DICE.parse(expression), {}, Fixed(value))
                self.assertEqual(result.classes, [])


class InitiativeTests(SimpleTestCase):
    ref = SourceRef("characters", "character", "1")

    def test_a_sources_spec_wins(self):
        spec = InitiativeSpec("1d20+2", tiebreak=(2,), label="Initiative (1d20+2)")
        record = SourceRecord(self.ref, "Anna", initiative=spec)
        self.assertIs(DICE.initiative(record, None), spec)

    def test_any_other_token_rolls_1d20(self):
        for record in (None, SourceRecord(self.ref, "Goblin")):
            with self.subTest(record=record):
                spec = DICE.initiative(record, None)
                self.assertEqual(spec.expression, "1d20")
                self.assertFalse(spec.manual)
                self.assertEqual(spec.label, "Initiative (1d20)")
                self.assertEqual(DICE.parse(spec.expression).sides, 20)


class ModuleTests(SimpleTestCase):
    def test_one_instance(self):
        self.assertIsInstance(DICE, D20System)
        self.assertEqual(DICE.id, "standalone-d20")
        self.assertEqual(DICE.spec, {})

    def test_it_imports_only_the_host_interface_of_the_core(self):
        tree = ast.parse(Path(dice.__file__).read_text())
        modules = {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        } | {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        core = {name for name in modules if name.startswith("taflor_server")}
        self.assertEqual(core, {"taflor_server.host"})
