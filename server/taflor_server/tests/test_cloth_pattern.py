"""The table cloth's pattern: stored settings and the bundled plugin
``cloth-patterns`` (its manifest, ``patterns.json`` and tiles)."""

import json
import re

from django.test import SimpleTestCase

from taflor_server import bundled, table_settings
from taflor_server.labels import table_labels
from taflor_server.models import Table
from taflor_server.protocol import ProtocolError

PLUGIN = bundled.PLUGINS_DIR / "cloth-patterns"


class PatternSettingsTests(SimpleTestCase):
    def test_stored_and_changed_patterns_are_cleaned(self):
        self.assertEqual(
            table_settings.pattern(Table(settings={})),
            table_settings.PATTERN_DEFAULTS,
        )
        # Broken stored values fall back to the defaults.
        table = Table(
            settings={
                "pattern": {
                    "enabled": "yes",
                    "key": "cloth-patterns:hex",
                    "color": "blue",
                    "opacity": 0.5,
                    "scale": 99,
                    "tint": 3,
                }
            }
        )
        self.assertEqual(
            table_settings.pattern(table),
            {
                **table_settings.PATTERN_DEFAULTS,
                "key": "cloth-patterns:hex",
                "opacity": 0.5,
            },
        )

        # A change is merged over the current pattern.
        table = Table(
            settings={"pattern": {"enabled": True, "key": "cloth-patterns:stars"}}
        )
        self.assertEqual(
            table_settings.clean_pattern(
                table, {"color": "#AABBCC", "scale": 2.345, "opacity": 0}
            ),
            {
                "enabled": True,
                "key": "cloth-patterns:stars",
                "color": "#aabbcc",
                "opacity": 0,
                "scale": 2.35,
            },
        )
        # A colour of None goes back to the one derived from the background.
        self.assertIsNone(table_settings.clean_pattern(table, {"color": None})["color"])

        for value in (
            {"key": "plaid"},
            {"key": None},
            {"enabled": "true"},
            {"opacity": -0.1},
            {"opacity": True},
            {"scale": 5},
            {"color": "#abc"},
            {"unknown": 1},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                table_settings.clean_pattern(table, value)


class PatternPluginTests(SimpleTestCase):
    def setUp(self):
        self.manifest = json.loads(
            (PLUGIN / "table-plugin.json").read_text(encoding="utf-8")
        )
        self.defs = json.loads((PLUGIN / "patterns.json").read_text(encoding="utf-8"))

    def test_server_manifest_and_data_name_the_same_patterns(self):
        names = self.manifest["contributes"]["clothPatterns"]["names"]
        self.assertEqual(self.manifest["kind"], "content")
        self.assertEqual(list(self.defs), names)
        self.assertEqual(
            table_settings.pattern_keys(),
            (
                *(f"cloth-patterns:{name}" for name in names),
                table_settings.PATTERN_IMAGE,
            ),
        )
        # Hosts read the old name; it follows the plugins too.
        self.assertEqual(table_settings.PATTERNS, table_settings.pattern_keys())
        self.assertEqual(len(names), 13)

    def test_every_pattern_has_its_tile_and_label(self):
        labels = table_labels()
        for key, definition in self.defs.items():
            with self.subTest(key=key):
                self.assertEqual(
                    set(definition) - {"noise"}, {"label", "tile", "size", "detail"}
                )
                self.assertIn(definition["label"], labels)
                width, height = definition["size"]
                self.assertGreater(min(width, height, definition["detail"]), 0)
                path = PLUGIN / definition["tile"]
                self.assertTrue(path.is_file())
                self.assertTrue(path.resolve().is_relative_to(PLUGIN))
                svg = path.read_text(encoding="utf-8")
                self.assertIn("<svg", svg)
                # SPEC §10.4 content data: no script, foreign content, handlers,
                # styles or outside references in a plugin's SVG.
                for banned in (
                    r"<script",
                    r"<foreignObject",
                    r"\son\w+\s*=",
                    r"<style",
                    r"javascript:",
                    r"href=\"(?!#)",
                ):
                    self.assertIsNone(re.search(banned, svg, re.IGNORECASE), banned)

    def test_the_tiles_stay_small(self):
        total = sum(path.stat().st_size for path in (PLUGIN / "tiles").glob("*.svg"))
        self.assertLess(total, 300 * 1024)

    def test_the_tiles_are_served_with_the_asset_version(self):
        (entry,) = [e for e in bundled.page_entries() if e["id"] == "cloth-patterns"]
        self.assertIsNone(entry["url"])
        self.assertRegex(entry["asset_version"], r"^[0-9a-f]{12}$")
        self.assertEqual(
            entry["manifest"]["contributes"]["clothPatterns"]["data"], "patterns.json"
        )
        self.assertIsNotNone(
            bundled.served_file("table/plugins/cloth-patterns/tiles/linen.svg")
        )
