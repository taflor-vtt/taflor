"""The docs against the server: the tables website/docs_hooks.py generates
(the bundled plugins the docs list are the ones the server bundles, the
registries it checks are the server's), and the dice system examples and the
example system plugin of docs/extending/systems.md roll through the core."""

import ast
import importlib.util
import json
import random
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from taflor_server import bundled, dice, dice_spec, host, manifests
from taflor_server.documents import tokens

ROOT = Path(__file__).resolve().parents[3]
HOOKS = ROOT / "website" / "docs_hooks.py"
PBTA = ROOT / "docs" / "examples" / "systems" / "pbta_dice.py"
D20 = ROOT / "docs" / "examples" / "hosts" / "d20_dice.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _hooks():
    return _load("docs_hooks", HOOKS)


class DocsGeneratedTests(SimpleTestCase):
    def setUp(self):
        self.hooks = _hooks()

    def test_the_bundled_plugin_list_is_the_servers(self):
        listed = self.hooks.bundled_manifests()
        self.assertEqual(sorted(listed), sorted(bundled.plugin_ids()))
        table = self.hooks.bundled_table()
        for plugin_id, manifest in listed.items():
            self.assertIn(f"| `{plugin_id}` | {manifest['kind']} (", table)

    def test_the_data_file_registries_are_the_servers(self):
        self.assertEqual(self.hooks.data_registries(), set(manifests.DATA_REGISTRIES))


class DocsDiceSystemTests(SimpleTestCase):
    def setUp(self):
        self.system = _load("pbta_dice", PBTA).PbtaDice()

    def roll(self, expression, seed=3):
        with (
            patch.object(
                type(host.get_host()), "dice_system", return_value=self.system
            ),
            patch("taflor_server.dice.random", random.Random(seed)),
        ):
            return dice.roll_expression(None, expression)

    def test_it_is_a_dice_system(self):
        self.assertIsInstance(self.system, host.DiceSystem)

    def test_a_move_rolls_2d6_with_its_modifier_and_its_name_in_ext(self):
        result = self.roll("2d6+1 Go aggro")
        self.assertEqual([face.sides for face in result.dice], [6, 6])
        self.assertEqual(result.total, sum(face.value for face in result.dice) + 1)
        self.assertEqual(result.expression, "2d6+1")
        message = dice.roll_message(result)
        self.assertEqual(message["ext"], {"pbta": {"move": "Go aggro"}})
        self.assertEqual(self.roll("2d6").ext, {})

    def test_classes_follow_the_bands(self):
        for seed in range(30):
            result = self.roll("2d6-1", seed)
            band = (
                ["success"]
                if result.total >= 10
                else ["fail"]
                if result.total < 7
                else []
            )
            self.assertEqual(result.classes, band)

    def test_anything_else_is_refused(self):
        with self.assertRaises(ValueError):
            self.roll("3d6")


class DocsD20SystemTests(SimpleTestCase):
    """The host's own dice system of docs/integrating/dice.md
    (docs/examples/hosts/d20_dice.py): the core's standard rolls, a single
    d20's marks and 1d20 initiative."""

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
        "4d6kh3",
        "",
        "roll 1d20",
    )

    def setUp(self):
        self.module = _load("d20_dice", D20)
        self.system = self.module.D20System()

    def test_it_is_a_dice_system_and_the_host_hands_it_out(self):
        self.assertIsInstance(self.system, host.DiceSystem)
        example = self.module.D20Host()
        self.assertIs(example.dice_system(None), example.dice_system(None))

    def test_it_takes_what_the_cores_standard_rolls_take(self):
        for expression in self.CASES:
            with self.subTest(expression=expression):
                with patch.object(
                    type(host.get_host()), "dice_system", return_value=None
                ):
                    try:
                        core = dice.roll_expression(None, expression)
                    except ValueError:
                        core = None
                try:
                    plan = self.system.parse(expression)
                except ValueError:
                    plan = None
                self.assertEqual(plan is None, core is None)
                if plan is not None:
                    self.assertEqual(plan.expression, core.expression)
                    self.assertEqual(plan.count, len(core.dice))
                    self.assertEqual(plan.modifier, core.detail["modifier"])

    def test_a_single_d20_marks_a_20_and_a_1(self):
        class Fixed:
            def __init__(self, value):
                self.value = value

            def randint(self, low, high):
                return self.value

        for expression, value, classes in (
            ("1d20+5", 20, ["crit"]),
            ("d20", 1, ["fail"]),
            ("1d20", 12, []),
            ("2d20", 20, []),
            ("1d6", 1, []),
        ):
            with self.subTest(expression=expression, value=value):
                plan = self.system.parse(expression)
                result = self.system.evaluate(plan, {}, Fixed(value))
                self.assertEqual(result.classes, classes)
                self.assertEqual(result.total, value * plan.count + plan.modifier)

    def test_a_token_without_a_spec_rolls_1d20(self):
        ref = host.SourceRef("characters", "character", "1")
        own = host.InitiativeSpec("1d20+2", tiebreak=(2,))
        self.assertIs(
            self.system.initiative(
                host.SourceRecord(ref, "Anna", initiative=own), None
            ),
            own,
        )
        self.assertEqual(self.system.initiative(None, None).expression, "1d20")

    def test_it_imports_only_the_host_interface_of_the_core(self):
        tree = ast.parse(D20.read_text())
        modules = {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        core = {name for name in modules if name.startswith("taflor_server")}
        self.assertEqual(core, {"taflor_server.host"})


class DocsExampleSystemTests(SimpleTestCase):
    """The example system plugin of docs/extending/systems.md (docs/examples/plugins/
    pbta-system): its dice spec rolls through the core's interpreter with the
    classes the guide names, and its token mapping reads health and initiative
    from a character."""

    def setUp(self):
        folder = ROOT / "docs" / "examples" / "plugins" / "pbta-system"
        self.manifest = json.loads((folder / "table-plugin.json").read_text())
        self.system = dice_spec.system_of(
            "pbta-system", self.manifest["version"], self.manifest["dice"]
        )

    def test_2d6_plus_a_stat_misses_hits_weakly_or_hits_strongly(self):
        seen = set()
        for seed in range(60):
            plan = self.system.parse("2d6+1")
            result = self.system.evaluate(plan, {}, random.Random(seed))
            self.assertEqual(result.total, sum(face.value for face in result.dice) + 1)
            band = (
                "success"
                if result.total >= 10
                else "weak-hit"
                if result.total >= 7
                else "fail"
            )
            self.assertEqual(result.classes, [band])
            seen.add(band)
        self.assertEqual(seen, {"fail", "weak-hit", "success"})

    def test_a_miss_a_weak_hit_and_a_strong_hit_are_the_line_under_the_total(self):
        # The first labelled class, with the roll and into its log entry
        # (SPEC §8.5): the dice tray and the dice log show it.
        class Faces(random.Random):
            def __init__(self, faces):
                super().__init__()
                self.faces = list(faces)

            def randint(self, low, high):
                return self.faces.pop(0)

        lines = []
        for faces in ((1, 2), (3, 4), (5, 4), (5, 5), (6, 6)):
            result = self.system.evaluate(self.system.parse("2d6"), {}, Faces(faces))
            entry = dice.log_entry(dice.roll_message(result, None))
            lines.append((result.total, entry["summary"]["en"], entry["summary"]["de"]))
        self.assertEqual(
            lines,
            [
                (3, "Miss", "Fehlschlag"),
                (7, "Weak hit, at a cost", "Teilerfolg, mit Preis"),
                (9, "Weak hit, at a cost", "Teilerfolg, mit Preis"),
                (10, "Strong hit", "Voller Erfolg"),
                (12, "Strong hit", "Voller Erfolg"),
            ],
        )

    def test_the_token_mapping_reads_harm_and_cool(self):
        mapping = tokens.Mapping(
            "pbta-system", "character", self.manifest["types"]["actor"]["character"]
        )
        data = {"stats": {"cool": 2, "hard": 0, "hot": 0, "sharp": 0}}
        data["harm"] = {"left": 4, "max": 6}
        self.assertEqual(mapping.health_of(data), {"value": 4, "max": 6})
        self.assertEqual(dice_spec.actor_expression(mapping.initiative, data), "2d6+2")
