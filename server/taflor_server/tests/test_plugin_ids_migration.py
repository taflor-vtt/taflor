"""Migration 0003 gives every plugin's stored ids and kinds the plugin's prefix (N1).

By kind and JSON path, never by string. The core's own values, reserved values, prefixed and
unknown ids stay. The cases include the adopt path: a previous app's database that
``taflor_adopt_tables`` hands to Taflor, which then runs 0002 and 0003 on it.
"""

import importlib
import json
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from taflor_server import bundled

migration = importlib.import_module("taflor_server.migrations.0003_plugin_ids")
sea_migration = importlib.import_module("taflor_server.migrations.0002_sea_pack_ids")

APP = "table"
INITIAL = [(APP, "0001_taflor_initial")]
BEFORE = [(APP, "0002_sea_pack_ids")]
AFTER = [(APP, "0003_plugin_ids")]
IDS_UPGRADE = Path(__file__).resolve().parent.parent / "static/table/js/idsUpgrade.json"
#: The registries of the browser's remembered looks and its old trail (design N1 §2.3).
LOOKS_REGISTRIES = (
    "noteFonts",
    "noteInks",
    "notePapers",
    "pathMarkers",
    "pathMotions",
    "pathStyles",
    "trails",
)
#: The core's own entries and the reserved values, per registry: never renamed.
CORE_VALUES = {
    "tokenFrames": ("classic",),
    "pingStyles": ("ripple",),
    "cursorStyles": ("arrow",),
    "notePapers": ("label",),
    "pathMarkers": ("none",),
    "pathMotions": ("none", "own"),
    "tableEffects": ("none",),
    "trails": ("none",),
    "diceEffects": ("none",),
    "clothPatterns": ("image",),
}


def sea(name):
    return f"sea-pack:{name}"


def forward(kind, data):
    """``(new kind, data)`` after 0003, and whether anything changed."""
    changed = migration.rename_object_data(kind, data, migration.FORWARD)
    new = migration.rename_kind(kind)
    return new, data, changed or new != kind


def backward(kind, data):
    changed = migration.rename_object_data(
        kind, data, migration.BACKWARD, forward=False
    )
    old = migration.rename_kind(kind, forward=False)
    return old, data, changed or old != kind


class TableTests(SimpleTestCase):
    def test_every_name_in_its_table_is_in_its_plugins_manifest(self):
        # The table is frozen: it was the base manifests' names when 0003 was written,
        # and the counts below pin how many. A later entry is stored with its prefix
        # from the start, so it is not added here. Every frozen name must still come
        # from the plugin and registry the table gives it.
        plugins = {plugin.id: plugin for plugin in bundled._bundle.plugins}
        for registry, names_by_plugin in migration.BASE_IDS.items():
            for plugin_id, names in names_by_plugin.items():
                with self.subTest(registry=registry, plugin=plugin_id):
                    self.assertNotEqual(plugin_id, "sea-pack")
                    self.assertIn(plugin_id, plugins)
                    contributed = plugins[plugin_id].contributions(registry)
                    self.assertEqual(
                        [name for name in names if name not in contributed], []
                    )

    def test_the_counts(self):
        # How many names each base plugin's manifest had per registry when 0003 was
        # written (without sea-pack's). With the test above, the table is that day's
        # manifests, no name left out.
        self.assertEqual(
            {
                registry: {plugin: len(names) for plugin, names in plugins.items()}
                for registry, plugins in migration.BASE_IDS.items()
            },
            {
                "clothPatterns": {"cloth-patterns": 13},
                "cursorStyles": {"cursors": 14},
                "diceEffects": {"dice-effects": 16},
                "diceSkins": {"dice-skins": 43},
                "fogStyles": {"fog-styles": 10},
                "imageFrames": {"image-frames": 25},
                "markerStyles": {"markers": 21},
                "noteFonts": {"papers": 9},
                "noteInks": {"papers": 6},
                "notePapers": {"papers": 8},
                "pathMarkers": {"paths": 4},
                "pathMotions": {"paths": 15},
                "pathStyles": {"paths": 34},
                "pingStyles": {"pings": 14},
                "props": {"props-basic": 2},
                "tableEffects": {
                    "effects-magic": 5,
                    "effects-water": 2,
                    "effects-weather": 5,
                    "effects-wonders": 5,
                },
                "tokenFrames": {"token-frames": 25},
                "trails": {"trails": 10},
            },
        )
        counts = {r: len(names) for r, names in migration.FORWARD.items()}
        self.assertEqual(len(counts), 18)
        # 286 ids and the old ocean_storm.
        self.assertEqual(sum(counts.values()), 287)
        self.assertEqual(len(migration.KINDS), 7)

    def test_a_name_is_one_plugins_per_registry(self):
        for registry, plugins in migration.BASE_IDS.items():
            names = [name for names in plugins.values() for name in names]
            with self.subTest(registry=registry):
                self.assertEqual(len(names), len(set(names)))
                self.assertEqual(len(migration.BACKWARD[registry]), len(names))

    def test_the_core_values_and_sea_pack_are_not_in_it(self):
        for registry, values in CORE_VALUES.items():
            for value in values:
                with self.subTest(registry=registry, value=value):
                    self.assertNotIn(value, migration.FORWARD.get(registry, {}))
        for registry, names in sea_migration.SEA_IDS.items():
            with self.subTest(registry=registry):
                self.assertFalse(set(names) & set(migration.FORWARD[registry]))

    def test_the_browsers_upgrade_table_is_generated_from_0002_and_0003(self):
        expected = {
            registry: dict(
                sorted(
                    {
                        **sea_migration.FORWARD.get(registry, {}),
                        **migration.FORWARD.get(registry, {}),
                    }.items()
                )
            )
            for registry in LOOKS_REGISTRIES
        }
        text = IDS_UPGRADE.read_text(encoding="utf-8")
        self.assertEqual(json.loads(text), expected)
        # Byte for byte as generated, so a hand edit shows.
        self.assertEqual(text, json.dumps(expected, indent=2) + "\n")
        self.assertEqual(sum(len(names) for names in expected.values()), 101)


class RenameTests(SimpleTestCase):
    """The rename functions on the shapes the server stores."""

    def test_every_object_place(self):
        cases = [
            (
                "image",
                {"effect": {"kind": "rain"}, "imageFrame": "gilded"},
                "image",
                {
                    "effect": {"kind": "effects-weather:rain"},
                    "imageFrame": "image-frames:gilded",
                },
            ),
            (
                "map",
                {"fog": {"style": "plain", "enabled": True}},
                "map",
                {"fog": {"style": "fog-styles:plain", "enabled": True}},
            ),
            ("token", {"frame": "crystal"}, "token", {"frame": "token-frames:crystal"}),
            (
                "die",
                {"sides": 6, "skin": "light"},
                "dice:die",
                {"sides": 6, "skin": "dice-skins:light"},
            ),
            (
                "path",
                {"style": "solid", "motion": "ripple", "start": "arrow", "end": "none"},
                "paths:path",
                {
                    "style": "paths:solid",
                    "motion": "paths:ripple",
                    "start": "paths:arrow",
                    "end": "none",
                },
            ),
            (
                "marker",
                {"group": "effect", "style": "light"},
                "markers:marker",
                {"group": "effect", "style": "markers:light"},
            ),
            (
                "note",
                {"style": "sticky", "font": "typewriter", "ink": "light"},
                "note",
                {
                    "style": "papers:sticky",
                    "font": "papers:typewriter",
                    "ink": "papers:light",
                },
            ),
            ("measure", {"shape": "line"}, "measure:measure", {"shape": "line"}),
            ("gminfo", {"icon": "info"}, "gminfo:gminfo", {"icon": "info"}),
            ("audio", {"volume": 1}, "media:audio", {"volume": 1}),
            ("video", {}, "media:video", {}),
        ]
        for kind, data, new_kind, expected in cases:
            with self.subTest(kind=kind, data=data):
                original = json.loads(json.dumps(data))
                renamed_kind, renamed, changed = forward(kind, data)
                self.assertTrue(changed)
                self.assertEqual((renamed_kind, renamed), (new_kind, expected))
                # Twice is once.
                self.assertEqual(forward(renamed_kind, renamed)[2], False)
                # And back.
                old_kind, restored, _ = backward(renamed_kind, renamed)
                self.assertEqual((old_kind, restored), (kind, original))

    def test_by_kind_and_path_never_by_string(self):
        # The same short names in several registries: the place decides.
        cases = [
            # ripple: the core's ping, a paths motion.
            ("path", {"motion": "ripple"}, {"motion": "paths:ripple"}),
            ("token", {"motion": "ripple"}, {"motion": "ripple"}),
            # arrow: the core's cursor, a pings style, a paths marker.
            (
                "path",
                {"start": "arrow", "style": "arrow"},
                {"start": "paths:arrow", "style": "arrow"},
            ),
            ("marker", {"style": "arrow"}, {"style": "arrow"}),
            # light: dice skin, note ink, marker style; not a note paper.
            ("die", {"skin": "light"}, {"skin": "dice-skins:light"}),
            (
                "note",
                {"ink": "light", "style": "light"},
                {"ink": "papers:light", "style": "light"},
            ),
            ("marker", {"style": "light"}, {"style": "markers:light"}),
            ("token", {"skin": "light"}, {"skin": "light"}),
            # parchment: fog, image frame, paper, ink.
            (
                "map",
                {"fog": {"style": "parchment"}, "imageFrame": "parchment"},
                {
                    "fog": {"style": "fog-styles:parchment"},
                    "imageFrame": "image-frames:parchment",
                },
            ),
            (
                "note",
                {"style": "parchment", "ink": "parchment"},
                {"style": "papers:parchment", "ink": "papers:parchment"},
            ),
            ("path", {"style": "parchment"}, {"style": "parchment"}),
            # stars: fog style (cloth and trails live in settings and prefs).
            (
                "map",
                {"fog": {"style": "stars"}},
                {"fog": {"style": "fog-styles:stars"}},
            ),
            # typewriter: paper and font.
            (
                "note",
                {"style": "typewriter", "font": "typewriter"},
                {"style": "papers:typewriter", "font": "papers:typewriter"},
            ),
            # scales: a token frame; data.frame of an image is nothing.
            ("token", {"frame": "scales"}, {"frame": "token-frames:scales"}),
            ("image", {"frame": "scales"}, {"frame": "scales"}),
        ]
        for kind, data, expected in cases:
            with self.subTest(kind=kind, data=data):
                self.assertEqual(forward(kind, data)[1], expected)

    def test_everything_else_stays(self):
        cases = [
            ("token", {"frame": "classic", "name": "crystal"}),
            ("note", {"style": "label", "text": "sticky typewriter light"}),
            ("path", {"style": sea("wake"), "motion": "own", "start": "none"}),
            ("path", {"style": "other-pack:solid", "motion": "none"}),
            ("image", {"effect": {"kind": "none"}, "imageFrame": "nope"}),
            ("map", {"effect": {"kind": "whirl"}, "fog": {"style": "mist"}}),
            ("die", {"skin": 7}),
            ("die", {"skin": None}),
            ("image", {"imageFrame": None, "effect": "rain", "fog": "plain"}),
            ("prop", {"prop": "candle"}),
            ("note", {}),
        ]
        for kind, data in cases:
            with self.subTest(kind=kind, data=data):
                before = repr(data)
                changed = migration.rename_object_data(kind, data, migration.FORWARD)
                self.assertFalse(changed)
                self.assertEqual(repr(data), before)
        self.assertFalse(migration.rename_object_data("note", None, migration.FORWARD))
        self.assertFalse(migration.rename_object_data("note", "x", migration.FORWARD))

    def test_a_kind_already_renamed_keeps_its_places(self):
        _, data, changed = forward("paths:path", {"style": "solid"})
        self.assertTrue(changed)
        self.assertEqual(data, {"style": "paths:solid"})
        self.assertEqual(migration.rename_kind("paths:path"), "paths:path")
        self.assertEqual(migration.rename_kind("sea-pack:handout"), "sea-pack:handout")
        self.assertEqual(migration.rename_kind("token"), "token")

    def test_the_old_ocean_storm(self):
        settings = {"effect": {"kind": "ocean_storm", "intensity": 0.4}}
        self.assertTrue(migration.rename_settings(settings, migration.FORWARD))
        self.assertEqual(settings["effect"]["kind"], "effects-water:ocean-storm")
        _, data, _ = forward("image", {"effect": {"kind": "ocean_storm"}})
        self.assertEqual(data["effect"]["kind"], "effects-water:ocean-storm")
        # It comes back under its current name.
        self.assertTrue(migration.rename_settings(settings, migration.BACKWARD, False))
        self.assertEqual(settings["effect"]["kind"], "ocean-storm")

    def test_table_settings(self):
        settings = {
            "effect": {"kind": "snow"},
            "pattern": {"key": "stars", "opacity": 0.5},
            "player_permissions": {
                "path": {"create": True},
                "die": {"roll": False},
                "measure": {"create": True},
                "token": {"move": True},
                "cursors": True,
            },
            "grid": {"size": 50},
        }
        self.assertTrue(migration.rename_settings(settings, migration.FORWARD))
        self.assertEqual(
            settings,
            {
                "effect": {"kind": "effects-weather:snow"},
                "pattern": {"key": "cloth-patterns:stars", "opacity": 0.5},
                "player_permissions": {
                    "paths:path": {"create": True},
                    "dice:die": {"roll": False},
                    "measure:measure": {"create": True},
                    "token": {"move": True},
                    "cursors": True,
                },
                "grid": {"size": 50},
            },
        )
        # In the same order, so the stored JSON only changes where it must.
        self.assertEqual(
            list(settings["player_permissions"]),
            ["paths:path", "dice:die", "measure:measure", "token", "cursors"],
        )
        self.assertFalse(migration.rename_settings(settings, migration.FORWARD))
        self.assertTrue(migration.rename_settings(settings, migration.BACKWARD, False))
        self.assertEqual(
            list(settings["player_permissions"]),
            ["path", "die", "measure", "token", "cursors"],
        )
        self.assertEqual(settings["pattern"]["key"], "stars")
        self.assertEqual(settings["effect"]["kind"], "snow")

    def test_settings_that_stay(self):
        for settings in (
            {},
            None,
            {"effect": {"kind": "none"}, "pattern": {"key": "image"}},
            {"pattern": "linen", "player_permissions": ["path"]},
            {"player_permissions": {"token": {"move": True}}},
        ):
            with self.subTest(settings=settings):
                before = repr(settings)
                self.assertFalse(migration.rename_settings(settings, migration.FORWARD))
                self.assertEqual(repr(settings), before)

    def test_a_permission_key_whose_new_name_is_there_stays(self):
        permissions = {"path": {"create": False}, "paths:path": {"create": True}}
        self.assertEqual(
            migration.rename_permission_keys(permissions),
            {"path": {"create": False}, "paths:path": {"create": True}},
        )

    def test_every_pref_and_every_dice_event(self):
        values = {
            "token-frames.frame": "scales",
            "pings.style": "arrow",
            "cursors.style": "arrow",
            "trails.style": "stars",
            "dice-skins.skin": "light",
            "dice-effects.effects": {
                "one": "none",
                "six": "glow",
                "crit": "burst",
                "megacrit": sea("doubloons"),
            },
            "dice-effects.tint": "event",
            "core.color": "#aabbcc",
        }
        self.assertTrue(migration.rename_prefs(values, migration.FORWARD))
        self.assertEqual(
            values,
            {
                "token-frames.frame": "token-frames:scales",
                "pings.style": "pings:arrow",
                # The core's cursor.
                "cursors.style": "arrow",
                "trails.style": "trails:stars",
                "dice-skins.skin": "dice-skins:light",
                "dice-effects.effects": {
                    "one": "none",
                    "six": "dice-effects:glow",
                    "crit": "dice-effects:burst",
                    "megacrit": sea("doubloons"),
                },
                "dice-effects.tint": "event",
                "core.color": "#aabbcc",
            },
        )
        self.assertFalse(migration.rename_prefs(values, migration.FORWARD))
        self.assertTrue(migration.rename_prefs(values, migration.BACKWARD))
        self.assertEqual(values["pings.style"], "arrow")
        self.assertEqual(values["dice-effects.effects"]["six"], "glow")
        self.assertEqual(values["dice-effects.effects"]["megacrit"], sea("doubloons"))
        self.assertFalse(
            migration.rename_prefs({"pings.style": "ripple"}, migration.FORWARD)
        )
        self.assertFalse(migration.rename_prefs(None, migration.FORWARD))

    def test_retired_shapes(self):
        cases = [
            # animate played the style's own animation: now its own motion.
            (
                "path",
                {"style": "solid", "animate": True},
                {"style": "paths:solid", "motion": "own"},
            ),
            ("path", {"animate": True, "motion": "none"}, {"motion": "own"}),
            # A motion of its own wins, and a false flag just goes.
            ("path", {"animate": True, "motion": "ripple"}, {"motion": "paths:ripple"}),
            ("path", {"animate": False}, {}),
            ("path", {"animate": "yes"}, {}),
            # The border's line style and glow go; the rest stays.
            (
                "token",
                {
                    "border": {
                        "style": "dashed",
                        "glow": True,
                        "color": "#ff0000",
                        "width": 2,
                    }
                },
                {"border": {"color": "#ff0000", "width": 2}},
            ),
            ("image", {"border": {"glow": False}}, {"border": {}}),
        ]
        for kind, data, expected in cases:
            with self.subTest(kind=kind, data=data):
                _, renamed, changed = forward(kind, data)
                self.assertTrue(changed)
                self.assertEqual(renamed, expected)
        # Other kinds keep a key named animate; a border that is no object stays.
        for kind, data in [("token", {"animate": True}), ("token", {"border": "gold"})]:
            with self.subTest(kind=kind, data=data):
                self.assertFalse(forward(kind, data)[2])
        # Backward brings no retired shape back.
        _, data, _ = backward("paths:path", {"motion": "own", "style": "paths:solid"})
        self.assertEqual(data, {"motion": "own", "style": "solid"})

    def test_production_cases_through_0002_then_0003(self):
        # Rows as a previous app stored them, with bare sea ids and a legacy skin: 0002
        # takes the sea ids, 0003 the rest, and neither touches the other's.
        cases = [
            (
                "image",
                {"imageFrame": "treasuremap"},
                "image",
                {"imageFrame": sea("treasuremap")},
            ),
            ("token", {"frame": "waves"}, "token", {"frame": sea("waves")}),
            ("die", {"skin": "doubloon"}, "dice:die", {"skin": sea("doubloon")}),
            ("die", {"skin": "scrimshaw"}, "dice:die", {"skin": sea("whalebone")}),
            (
                "marker",
                {"group": "position", "style": "anchor"},
                "markers:marker",
                {"group": "position", "style": sea("anchor")},
            ),
            (
                "note",
                {"style": "logbook", "font": "oldprint"},
                "note",
                {"style": sea("logbook"), "font": "papers:oldprint"},
            ),
            (
                "path",
                {"style": "kelp", "motion": "bob", "end": "arrow"},
                "paths:path",
                {"style": sea("kelp"), "motion": sea("bob"), "end": "paths:arrow"},
            ),
        ]
        for kind, data, new_kind, expected in cases:
            with self.subTest(kind=kind, data=data):
                sea_migration.rename_object_data(kind, data, sea_migration.FORWARD)
                renamed_kind, renamed, _ = forward(kind, data)
                self.assertEqual((renamed_kind, renamed), (new_kind, expected))


#: A previous app's migrations (``TABLE_ADOPTED_MIGRATIONS``).
PREVIOUS = [f"{n:04}_previous_{n}" for n in range(1, 39)]


def record_only(names):
    """The app ``table`` has exactly ``names`` recorded."""
    recorder = MigrationRecorder(connection)
    recorder.migration_qs.filter(app=APP).delete()
    for name in names:
        recorder.record_applied(APP, name)


class MigrationTestCase(TransactionTestCase):
    def tearDown(self):
        recorder = MigrationRecorder(connection)
        recorder.migration_qs.filter(app=APP, name__in=PREVIOUS).delete()
        # After a failed adoption the schema is still at 0001, unrecorded.
        if (APP, INITIAL[0][1]) not in recorder.applied_migrations():
            recorder.record_applied(*INITIAL[0])
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def make_rows(self, target):
        """Rows as stored at ``target``: before 0002 with bare sea ids, as a previous
        app stored them, after it with sea-pack's."""
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        apps = executor.loader.project_state(target).apps
        Game = apps.get_model(APP, "Game")
        Table = apps.get_model(APP, "Table")
        TableObject = apps.get_model(APP, "TableObject")
        TableProp = apps.get_model(APP, "TableProp")
        UserPrefs = apps.get_model(APP, "UserPrefs")
        User = apps.get_model(*get_user_model()._meta.label.split("."))
        bare = target == INITIAL

        def sea_id(name):
            return name if bare else sea(name)

        game = Game.objects.create(key="crypt", name="Crypt")
        self.table = Table.objects.create(
            game=game,
            name="Crypt",
            settings={
                "effect": {"kind": "ocean_storm"},
                "pattern": {"key": "linen"},
                "player_permissions": {"path": {"create": True}, "die": {"roll": True}},
            },
        )
        rows = [
            ("die", {"skin": sea_id("doubloon")}),
            ("die", {"skin": "light"}),
            ("path", {"style": "solid", "animate": True, "end": "arrow"}),
            ("marker", {"group": "position", "style": sea_id("anchor")}),
            ("note", {"style": "sticky", "font": "oldprint", "ink": "light"}),
            (
                "token",
                {"frame": "classic", "border": {"style": "dashed", "color": "#000"}},
            ),
            ("gminfo", {"icon": "info"}),
            ("image", {"imageFrame": sea_id("treasuremap")}),
        ]
        self.objects = [
            TableObject.objects.create(table=self.table, kind=kind, data=data)
            for kind, data in rows
        ]
        self.prop = TableProp.objects.create(
            identifier="candle-1", names={"en": "Candle"}, procedural="candle"
        )
        self.glb = TableProp.objects.create(
            identifier="chest",
            names={"en": "Chest"},
            model_file="table_props/chest.glb",
        )
        user = User.objects.create(username="keeper")
        self.prefs = UserPrefs.objects.create(
            user=user,
            values={
                "trails.style": "steps",
                "pings.style": "ripple",
                "dice-effects.effects": {"one": "scrimshaw", "six": "glow"},
            },
        )

    def state(self):
        from taflor_server.models import Table, TableObject, TableProp, UserPrefs

        return (
            Table.objects.get(pk=self.table.pk).settings,
            [
                (row.kind, row.data)
                for row in (TableObject.objects.get(pk=o.pk) for o in self.objects)
            ],
            [
                TableProp.objects.get(pk=prop.pk).procedural
                for prop in (self.prop, self.glb)
            ],
            UserPrefs.objects.get(pk=self.prefs.pk).values,
        )

    def assertMigrated(self):
        settings, objects, procedural, prefs = self.state()
        self.assertEqual(
            settings,
            {
                "effect": {"kind": "effects-water:ocean-storm"},
                "pattern": {"key": "cloth-patterns:linen"},
                "player_permissions": {
                    "paths:path": {"create": True},
                    "dice:die": {"roll": True},
                },
            },
        )
        self.assertEqual(
            objects,
            [
                ("dice:die", {"skin": sea("doubloon")}),
                ("dice:die", {"skin": "dice-skins:light"}),
                (
                    "paths:path",
                    {"style": "paths:solid", "motion": "own", "end": "paths:arrow"},
                ),
                ("markers:marker", {"group": "position", "style": sea("anchor")}),
                (
                    "note",
                    {
                        "style": "papers:sticky",
                        "font": "papers:oldprint",
                        "ink": "papers:light",
                    },
                ),
                ("token", {"frame": "classic", "border": {"color": "#000"}}),
                ("gminfo:gminfo", {"icon": "info"}),
                ("image", {"imageFrame": sea("treasuremap")}),
            ],
        )
        self.assertEqual(procedural, ["props-basic:candle", ""])
        self.assertEqual(
            prefs,
            {
                "trails.style": "trails:steps",
                "pings.style": "ripple",
                # Not a dice effect: it stays.
                "dice-effects.effects": {
                    "one": "scrimshaw",
                    "six": "dice-effects:glow",
                },
            },
        )


class MigrationTests(MigrationTestCase):
    """0003 on a Taflor database: forward from 0002, then back."""

    def test_forward_and_back(self):
        self.make_rows(BEFORE)
        before = self.state()
        executor = MigrationExecutor(connection)
        executor.migrate(AFTER)
        self.assertMigrated()
        # Twice is once: the forward function on migrated rows changes nothing.
        executor = MigrationExecutor(connection)
        apps = executor.loader.project_state(AFTER).apps
        migration.forward(apps, None)
        self.assertMigrated()
        executor.migrate(BEFORE)
        settings, objects, procedural, prefs = self.state()
        old_settings, old_objects, old_procedural, old_prefs = before
        # ocean_storm comes back as ocean-storm, the retired shapes don't come back.
        old_settings["effect"]["kind"] = "ocean-storm"
        old_objects[2] = ("path", {"style": "solid", "motion": "own", "end": "arrow"})
        old_objects[5] = ("token", {"frame": "classic", "border": {"color": "#000"}})
        self.assertEqual(
            (settings, objects, procedural, prefs),
            (old_settings, old_objects, old_procedural, old_prefs),
        )


class AdoptedDatabaseTests(MigrationTestCase):
    """A previous app's database at Taflor's 0001 schema, its rows in the old shapes:
    ``taflor_adopt_tables`` records 0001, and ``migrate`` runs 0002 and 0003 on it."""

    def test_adopt_then_migrate(self):
        self.make_rows(INITIAL)
        record_only(PREVIOUS)
        out = StringIO()
        with override_settings(TABLE_ADOPTED_MIGRATIONS=PREVIOUS):
            call_command("taflor_adopt_tables", stdout=out)
        self.assertIn("Recorded table.0001_taflor_initial", out.getvalue())
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        self.assertEqual(
            [m.name for m, _ in plan if m.app_label == APP][:2],
            ["0002_sea_pack_ids", "0003_plugin_ids"],
        )
        executor.migrate(executor.loader.graph.leaf_nodes())
        self.assertMigrated()
