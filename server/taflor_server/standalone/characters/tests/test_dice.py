"""The characters' dice (``characters.dice``) on their own: the ``standard``
spec with the single d20's marks and 1d20 initiative. The cases at a table
(the tray, the combat) are the host's tests."""

import random

from django.test import SimpleTestCase

from taflor_server import bundled, dice_spec
from taflor_server.host import InitiativeSpec, SourceRecord, SourceRef
from taflor_server.standalone.characters.dice import (
    DICE,
    STANDARD,
    CharactersDice,
    standard,
)


class Fixed:
    """An ``rng`` whose dice show ``values`` in turn, the last one for good."""

    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        return self.values.pop(0) if len(self.values) > 1 else self.values[0]


class ParseTests(SimpleTestCase):
    def test_it_takes_the_standard_suffixes(self):
        for expression, fields in (
            ("4d6kh3", {"count": 4, "keep": "h", "keep_count": 3}),
            ("2d20kl1+2", {"keep": "l", "keep_count": 1, "modifier": 2}),
            ("2d6!", {"explode": True}),
            ("6d10>=8", {"target": 8}),
            (" 2 d 6 + 1 ", {"count": 2, "modifier": 1}),
            ("W20", {"count": 1, "sides": 20}),
        ):
            plan = DICE.parse(expression)
            with self.subTest(expression=expression):
                for name, value in fields.items():
                    self.assertEqual(getattr(plan, name), value)

    def test_it_refuses_what_the_spec_refuses(self):
        for expression in ("101d6", "1d1", "2d6+1d4", "4d6kh5", "roll 1d20", "", None):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                DICE.parse(expression)


class EvaluateTests(SimpleTestCase):
    def test_four_d6_keep_three_drops_the_lowest(self):
        result = DICE.evaluate(DICE.parse("4d6kh3"), {}, Fixed(2, 6, 1, 5))
        self.assertEqual(result.total, 13)
        self.assertEqual(result.detail["dropped"], [2])
        self.assertEqual(result.classes, [])

    def test_a_single_d20_marks_a_20_and_a_1(self):
        for expression in ("1d20", "d20", "1d20+5", "1W20-3", "1d20kh1"):
            plan = DICE.parse(expression)
            with self.subTest(expression=expression):
                self.assertEqual(DICE.evaluate(plan, {}, Fixed(20)).classes, ["crit"])
                self.assertEqual(DICE.evaluate(plan, {}, Fixed(1)).classes, ["fail"])
                self.assertEqual(DICE.evaluate(plan, {}, Fixed(12)).classes, [])

    def test_other_rolls_have_no_marks(self):
        # Two dice, other sides, an explosion or a success count: the total
        # is no longer the one d20's face.
        for expression, values in (
            ("2d20", (20,)),
            ("2d20kh1", (20, 3)),
            ("2d20", (1,)),
            ("1d6", (1,)),
            ("1d100", (20,)),
            ("1d20!", (20, 4)),
            ("1d20>=10", (20,)),
            ("1d20>=10", (1,)),
        ):
            with self.subTest(expression=expression, values=values):
                result = DICE.evaluate(DICE.parse(expression), {}, Fixed(*values))
                self.assertEqual(result.classes, [])

    def test_a_mark_comes_after_the_specs_classes_and_once(self):
        system = CharactersDice(
            STANDARD,
            {
                "classes": [
                    {"name": "crit", "total": {"min": 20}},
                    {"name": "high", "total": {}},
                ]
            },
        )
        result = system.evaluate(system.parse("1d20"), {}, Fixed(20))
        self.assertEqual(result.classes, ["crit", "high"])
        result = system.evaluate(system.parse("1d20"), {}, Fixed(1))
        self.assertEqual(result.classes, ["high", "fail"])

    def test_it_draws_with_the_rng_it_is_given(self):
        plan = DICE.parse("4d10!")
        first = DICE.evaluate(plan, {}, random.Random(3))
        second = DICE.evaluate(plan, {}, random.Random(3))
        self.assertEqual(first.dice, second.dice)


class InitiativeTests(SimpleTestCase):
    ref = SourceRef("characters", "character", "1")

    def test_a_sources_spec_wins(self):
        spec = InitiativeSpec("1d20+2", tiebreak=(2,), label="Initiative (1d20+2)")
        record = SourceRecord(self.ref, "Anna", initiative=spec)
        self.assertIs(DICE.initiative(record, None), spec)

    def test_then_the_specs_own(self):
        system = CharactersDice(STANDARD, {"initiative": "2d6"})
        self.assertEqual(system.initiative(None, None).expression, "2d6")

    def test_any_other_token_rolls_1d20(self):
        for record in (None, SourceRecord(self.ref, "Goblin")):
            with self.subTest(record=record):
                spec = DICE.initiative(record, None)
                self.assertEqual(spec.expression, "1d20")
                self.assertFalse(spec.manual)
                self.assertEqual(spec.label, "Initiative (1d20)")


class StandardTests(SimpleTestCase):
    def test_no_system_is_the_bundled_standard_spec(self):
        (plugin,) = [p for p in bundled.plugins() if p.id == STANDARD]
        self.assertEqual(plugin.kind, "system")
        self.assertIs(standard(None), DICE)
        self.assertEqual(DICE.id, STANDARD)
        self.assertEqual(DICE.spec, plugin.manifest["dice"])

    def test_the_games_standard_spec_gets_the_characters_rules(self):
        spec = {"explode": True}
        system = standard(dice_spec.SpecSystem(STANDARD, spec))
        self.assertIsInstance(system, CharactersDice)
        self.assertEqual((system.id, system.spec), (STANDARD, spec))

    def test_an_extensions_own_system_keeps_its_rules(self):
        class Own:
            id, spec = STANDARD, {}

        own = Own()
        self.assertIs(standard(own), own)

    def test_one_instance_per_spec_system(self):
        base = dice_spec.SpecSystem(STANDARD, {})
        self.assertIs(standard(base), standard(base))
