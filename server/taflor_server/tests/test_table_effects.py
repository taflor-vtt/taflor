import json
import re
from pathlib import Path

from django.test import TestCase

from taflor_server import bundled, table_settings
from taflor_server.api import clone_table
from taflor_server.labels import table_labels
from taflor_server.protocol import ProtocolError
from taflor_server.table_settings import (
    EFFECT_DEFAULTS,
    apply_table_patch,
    clean_settings_patch,
    effect_kinds,
    table_effect,
)
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world

PACKAGE = Path(__file__).resolve().parents[1]
TABLE_EFFECTS_JS = PACKAGE / "static/table/js/TableEffects.js"
SEA_PACK = bundled.PLUGINS_DIR / "sea-pack"
#: The bundled plugins of SPEC §7.16 row 1 (the sea's effects are sea-pack's).
EFFECT_PLUGINS = (
    "effects-weather",
    "effects-magic",
    "effects-water",
    "effects-wonders",
)
#: The 21 effects, each under its plugin's prefix (N1).
ALL_EFFECTS = {
    *(f"effects-weather:{name}" for name in ("rain", "thunderstorm", "snow", "fog")),
    "effects-weather:sandstorm",
    *(f"effects-magic:{name}" for name in ("glow", "embers", "leaves", "fireflies")),
    "effects-magic:starfield",
    "effects-water:ocean", "effects-water:ocean-storm",
    *(f"effects-wonders:{name}" for name in ("aurora", "blossoms", "underwater")),
    "effects-wonders:arcane", "effects-wonders:hologram",
    "sea-pack:seagulls", "sea-pack:bioluminescence", "sea-pack:shallows",
    "sea-pack:tradewinds",
}  # fmt: skip


def effect_defs(path):
    """``{id: (label key, group)}`` of the ``EFFECTS``/``SEA`` map of a module."""
    source = path.read_text()
    block = source[
        re.search(r"^export const (EFFECTS|SEA) = \{", source, re.M).start() :
    ]
    defs = {}
    # An entry starts with `  id: {` or `  "id": {` and runs until the next one.
    for match in re.finditer(
        r'^  "?([a-z0-9-]+)"?: \{(.*?)(?=^  "?[a-z0-9-]+"?: \{|^\};)',
        block,
        re.M | re.S,
    ):
        label = re.search(r'label: "([\w.-]+)"', match.group(2))
        group = re.search(r'group: "([\w-]+)"', match.group(2))
        defs[match.group(1)] = (label and label.group(1), group and group.group(1))
    return defs


class TableEffectSettingTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_invalid_effects_are_refused(self):
        for value in (
            "rain",
            {"kind": "volcano"},
            {"kind": "rain"},
            {"kind": "ocean_storm"},
            {"layer": "middle"},
            {"intensity": 0},
            {"intensity": 1.5},
            {"intensity": True},
            {"speed": 2},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                clean_settings_patch(self.table, {"effect": value})

    def test_broken_stored_effect_falls_back(self):
        # New tables have no effect.
        self.assertEqual(table_effect(self.table), EFFECT_DEFAULTS)
        self.assertEqual(self.table.as_dict()["settings"]["effect"], EFFECT_DEFAULTS)

        # Partial patches merge and save, next to the grid defaults.
        cleaned = clean_settings_patch(
            self.table, {"effect": {"kind": "effects-weather:fog"}}
        )
        apply_table_patch(self.table, cleaned)
        cleaned = clean_settings_patch(
            self.table, {"effect": {"layer": "above", "intensity": 0.333}}
        )
        apply_table_patch(self.table, cleaned)

        self.table.refresh_from_db()
        self.assertEqual(
            self.table.as_dict()["settings"]["effect"],
            {"kind": "effects-weather:fog", "layer": "above", "intensity": 0.33},
        )
        cleaned = clean_settings_patch(
            self.table,
            {"effect": {"kind": "effects-weather:rain"}, "grid_defaults": {"size": 70}},
        )
        apply_table_patch(self.table, cleaned)

        self.table.refresh_from_db()
        self.assertEqual(self.table.settings["effect"]["kind"], "effects-weather:rain")
        self.assertEqual(self.table.settings["grid_defaults"]["size"], 70)

        # Cloned tables keep the effect.
        apply_table_patch(
            self.table,
            clean_settings_patch(
                self.table, {"effect": {"kind": "effects-weather:snow"}}
            ),
        )

        copy = clone_table(self.table, self.game)

        self.assertEqual(table_effect(copy)["kind"], "effects-weather:snow")

        self.table.settings = {
            "effect": {"kind": "volcano", "layer": "above", "intensity": 9}
        }

        self.assertEqual(
            table_effect(self.table), {**EFFECT_DEFAULTS, "layer": "above"}
        )

    def test_server_kinds_match_the_client(self):
        self.assertEqual(table_settings.EFFECT_LAYERS, ("below", "above"))
        self.assertEqual(set(effect_kinds()), ALL_EFFECTS | {"none"})

        # The bundled plugins declare what their modules register; the core has none.
        defs = {}
        for plugin in EFFECT_PLUGINS:
            folder = bundled.PLUGINS_DIR / plugin
            manifest = json.loads((folder / "table-plugin.json").read_text())
            module = folder / f"{plugin.removeprefix('effects-')}.js"
            own = effect_defs(module)
            with self.subTest(plugin=plugin):
                self.assertEqual(manifest["contributes"]["tableEffects"], list(own))
                self.assertIn(plugin, bundled.plugin_ids())
            defs |= {f"{plugin}:{name}": def_ for name, def_ in own.items()}
        sea = effect_defs(SEA_PACK / "effects.js")
        manifest = json.loads((SEA_PACK / "table-plugin.json").read_text())
        self.assertEqual(manifest["contributes"]["tableEffects"], list(sea))
        defs |= {f"sea-pack:{name}": def_ for name, def_ in sea.items()}
        self.assertEqual(set(defs), ALL_EFFECTS)

        # Every effect is accepted on both layers ...
        for kind in effect_kinds():
            for layer in ("below", "above"):
                with self.subTest(kind=kind, layer=layer):
                    cleaned = clean_settings_patch(
                        self.table,
                        {"effect": {"kind": kind, "layer": layer, "intensity": 0.8}},
                    )
                    apply_table_patch(self.table, cleaned)

                    self.table.refresh_from_db()
                    self.assertEqual(
                        table_effect(self.table),
                        {"kind": kind, "layer": layer, "intensity": 0.8},
                    )

        # ... and every client effect has a known group and labels (the core's: D4).
        source = TABLE_EFFECTS_JS.read_text()
        groups = re.search(r"export const EFFECT_GROUPS = \[(.*?)\]", source, re.S)
        groups = re.findall(r'"(\w+)"', groups.group(1))
        keys = table_labels()
        for kind, (label, group) in defs.items():
            with self.subTest(kind=kind):
                self.assertIn(group.removeprefix("effect-"), groups)
                self.assertIn(label, keys)
        for group in groups:
            with self.subTest(group=group):
                self.assertIn(f"effect.group.{group}", keys)


class TableEffectUpdateTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_gm_sets_the_effect_for_everyone(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        gm.send_json_to(
            {
                "type": "table.update",
                "patch": {
                    "settings": {"effect": {"kind": "effects-weather:thunderstorm"}}
                },
            }
        )

        for socket in (gm, player):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "table.updated")
            self.assertEqual(
                message["table"]["settings"]["effect"]["kind"],
                "effects-weather:thunderstorm",
            )

    def test_players_may_not_set_the_effect(self):
        player = self.join(self.player)

        player.send_json_to(
            {
                "type": "table.update",
                "patch": {"settings": {"effect": {"kind": "effects-weather:rain"}}},
            }
        )

        message = player.receive_json_from()
        self.assertEqual(message["type"], "error")
