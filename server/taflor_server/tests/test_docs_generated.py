"""The docs against the server: the tables website/docs_hooks.py generates
(the bundled plugins the docs list are the ones the server bundles, the
registries it checks are the server's), and the dice system example of
docs/how-to/systems.md rolls through the core."""

import importlib.util
import random
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from taflor_server import bundled, dice, host, manifests

ROOT = Path(__file__).resolve().parents[3]
HOOKS = ROOT / "website" / "docs_hooks.py"
PBTA = ROOT / "docs" / "examples" / "systems" / "pbta_dice.py"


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
