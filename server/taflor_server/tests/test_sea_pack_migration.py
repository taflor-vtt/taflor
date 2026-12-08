"""Migration 0002 renames the sea entries' stored ids to sea-pack's (D18).

By kind and JSON path, never by string; every other value stays. The cases
include the stored ids an existing host's database holds at the cut: there it
runs after the host's pass 2, against the same JSON paths.
"""

import importlib

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TransactionTestCase

migration = importlib.import_module("taflor_server.migrations.0002_sea_pack_ids")

APP = "table"
BEFORE = [(APP, "0001_taflor_initial")]
AFTER = [(APP, "0002_sea_pack_ids")]


def sea(name):
    return f"sea-pack:{name}"


class TableTests(SimpleTestCase):
    def test_its_table_stays_as_it_was_written(self):
        # The live table (renamed_ids) went with N1: 0003 renames every base
        # plugin's id, and no reader keeps aliases. 0002's own copy stays frozen.
        self.assertEqual(sum(len(names) for names in migration.SEA_IDS.values()), 53)
        self.assertEqual(len(migration.SEA_IDS), 15)
        self.assertEqual(migration.OLDER, {"diceSkins": {"scrimshaw": "whalebone"}})
        self.assertEqual(
            migration.FORWARD,
            {
                registry: {
                    **{name: sea(name) for name in names},
                    **{
                        old: sea(new)
                        for old, new in migration.OLDER.get(registry, {}).items()
                    },
                }
                for registry, names in migration.SEA_IDS.items()
            },
        )
        self.assertNotIn("oldprint", migration.SEA_IDS["noteFonts"])
        self.assertNotIn("ocean_storm", migration.SEA_IDS["tableEffects"])


class RenameTests(SimpleTestCase):
    """The rename functions on the shapes the server stores."""

    table = migration.FORWARD

    def object_data(self, kind, data):
        changed = migration.rename_object_data(kind, data, self.table)
        return changed, data

    def test_ids_a_host_holds_at_the_cut(self):
        cases = [
            (
                "image",
                {"imageFrame": "treasuremap"},
                {"imageFrame": sea("treasuremap")},
            ),
            (
                "map",
                {"imageFrame": "treasuremap", "grid": {"size": 50}},
                {"imageFrame": sea("treasuremap"), "grid": {"size": 50}},
            ),
            ("token", {"frame": "waves"}, {"frame": sea("waves")}),
            (
                "die",
                {"sides": 6, "value": 3, "skin": "doubloon"},
                {"sides": 6, "value": 3, "skin": sea("doubloon")},
            ),
            (
                "marker",
                {"group": "position", "style": "anchor"},
                {"group": "position", "style": sea("anchor")},
            ),
            (
                "marker",
                {"group": "position", "style": "jollyroger"},
                {"group": "position", "style": sea("jollyroger")},
            ),
            (
                "note",
                {"style": "logbook", "font": "oldprint"},
                {"style": sea("logbook"), "font": "oldprint"},
            ),
            (
                "note",
                {"style": "wanted", "font": "pirate"},
                {"style": sea("wanted"), "font": sea("pirate")},
            ),
        ]
        for kind, data, expected in cases:
            with self.subTest(kind=kind, data=data):
                changed, renamed = self.object_data(kind, data)
                self.assertTrue(changed)
                self.assertEqual(renamed, expected)
        settings = {
            "effect": {"kind": "seagulls", "intensity": 0.5},
            "grid": {"size": 50},
        }
        self.assertTrue(migration.rename_settings(settings, self.table))
        self.assertEqual(
            settings,
            {
                "effect": {"kind": sea("seagulls"), "intensity": 0.5},
                "grid": {"size": 50},
            },
        )
        settings = {"effect": {"kind": "tradewinds"}}
        self.assertTrue(migration.rename_settings(settings, self.table))
        self.assertEqual(settings["effect"]["kind"], sea("tradewinds"))
        values = {"token-frames.frame": "lifebuoy", "core.color": "#aabbcc"}
        self.assertTrue(migration.rename_prefs(values, self.table))
        self.assertEqual(
            values, {"token-frames.frame": sea("lifebuoy"), "core.color": "#aabbcc"}
        )

    def test_by_kind_and_path_never_by_string(self):
        # The same short names in several registries: the place decides.
        cases = [
            # A token's own frame and an image's frame are both "porthole".
            ("token", {"frame": "porthole"}, {"frame": sea("porthole")}),
            ("image", {"imageFrame": "porthole"}, {"imageFrame": sea("porthole")}),
            # data.frame of an image is no token frame; data.style of a token is nothing.
            ("image", {"frame": "porthole"}, {"frame": "porthole"}),
            ("token", {"style": "wanted"}, {"style": "wanted"}),
            # data.style: a note paper, a path style, a marker style.
            ("note", {"style": "wanted"}, {"style": sea("wanted")}),
            ("path", {"style": "wanted"}, {"style": "wanted"}),
            (
                "path",
                {"style": "wake", "motion": "tide", "start": "anchor", "end": "anchor"},
                {
                    "style": sea("wake"),
                    "motion": sea("tide"),
                    "start": sea("anchor"),
                    "end": sea("anchor"),
                },
            ),
            ("marker", {"style": "wake"}, {"style": "wake"}),
            (
                "marker",
                {"group": "effect", "style": "whirlpool"},
                {"group": "effect", "style": sea("whirlpool")},
            ),
            # A die's skin and a fog style are both "seachart".
            ("die", {"skin": "seachart"}, {"skin": sea("seachart")}),
            (
                "map",
                {"fog": {"style": "seachart", "enabled": True}},
                {"fog": {"style": sea("seachart"), "enabled": True}},
            ),
            ("map", {"skin": "seachart"}, {"skin": "seachart"}),
            # The image effect of any kind.
            (
                "image",
                {"effect": {"kind": "bioluminescence"}},
                {"effect": {"kind": sea("bioluminescence")}},
            ),
            # The legacy skin.
            ("die", {"skin": "scrimshaw"}, {"skin": sea("whalebone")}),
        ]
        for kind, data, expected in cases:
            with self.subTest(kind=kind, data=data):
                _, renamed = self.object_data(kind, data)
                self.assertEqual(renamed, expected)

    def test_everything_else_stays(self):
        cases = [
            (
                "note",
                {
                    "style": "parchment",
                    "font": "oldprint",
                    "text": "porthole wake anchor",
                },
            ),
            ("note", {"style": sea("logbook"), "font": sea("pirate")}),
            ("image", {"effect": {"kind": "ocean_storm"}, "imageFrame": "parchment"}),
            ("map", {"effect": {"kind": "ocean"}, "fog": {"style": "mist"}}),
            ("token", {"frame": "coral"}),
            ("path", {"style": "river", "motion": "wave", "start": "none"}),
            ("die", {"skin": "light"}),
            ("die", {"skin": 7}),
            ("marker", {"style": "treasure"}),
            ("image", {"imageFrame": None, "effect": "seagulls", "fog": "seachart"}),
            ("note", {}),
        ]
        for kind, data in cases:
            with self.subTest(kind=kind, data=data):
                before = repr(data)
                changed, renamed = self.object_data(kind, data)
                self.assertFalse(changed)
                self.assertEqual(repr(renamed), before)
        values = {
            "pings.style": "splash",
            "cursors.style": "compass",
            "dice-effects.effects": "nope",
        }
        self.assertFalse(migration.rename_prefs(values, self.table))
        self.assertFalse(migration.rename_settings({"effect": "seagulls"}, self.table))
        self.assertFalse(migration.rename_settings({}, self.table))

    def test_every_pref_and_every_dice_event(self):
        values = {
            "token-frames.frame": "helm",
            "pings.style": "anchor",
            "cursors.style": "spyglass",
            "trails.style": "wake",
            "dice-skins.skin": "scrimshaw",
            "dice-effects.effects": {
                "one": "tidalwave",
                "six": "glow",
                "crit": "doubloons",
                "megacrit": "cannonfire",
            },
            "dice-effects.tint": "event",
        }
        self.assertTrue(migration.rename_prefs(values, self.table))
        self.assertEqual(
            values,
            {
                "token-frames.frame": sea("helm"),
                "pings.style": sea("anchor"),
                "cursors.style": sea("spyglass"),
                "trails.style": sea("wake"),
                "dice-skins.skin": sea("whalebone"),
                "dice-effects.effects": {
                    "one": sea("tidalwave"),
                    "six": "glow",
                    "crit": sea("doubloons"),
                    "megacrit": sea("cannonfire"),
                },
                "dice-effects.tint": "event",
            },
        )
        # Twice is once.
        self.assertFalse(migration.rename_prefs(values, self.table))

    def test_backward_strips_the_prefix_at_the_same_places(self):
        data = {
            "style": sea("logbook"),
            "font": sea("pirate"),
            "text": "sea-pack:pirate",
        }
        self.assertTrue(migration.rename_object_data("note", data, migration.BACKWARD))
        self.assertEqual(
            data, {"style": "logbook", "font": "pirate", "text": "sea-pack:pirate"}
        )
        values = {
            "dice-skins.skin": sea("whalebone"),
            "dice-effects.effects": {"one": sea("tidalwave")},
        }
        self.assertTrue(migration.rename_prefs(values, migration.BACKWARD))
        self.assertEqual(
            values,
            {
                "dice-skins.skin": "whalebone",
                "dice-effects.effects": {"one": "tidalwave"},
            },
        )
        # Another plugin's namespaced id stays.
        data = {"imageFrame": "other-pack:porthole"}
        self.assertFalse(
            migration.rename_object_data("image", data, migration.BACKWARD)
        )


class MigrationTests(TransactionTestCase):
    """0002 on a database: forward from 0001, then back."""

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.executor.migrate(BEFORE)
        self.executor.loader.build_graph()
        apps = self.executor.loader.project_state(BEFORE).apps
        Game = apps.get_model(APP, "Game")
        Table = apps.get_model(APP, "Table")
        TableObject = apps.get_model(APP, "TableObject")
        UserPrefs = apps.get_model(APP, "UserPrefs")
        User = apps.get_model(*get_user_model()._meta.label.split("."))
        game = Game.objects.create(key="sea", name="Sea")
        self.table = Table.objects.create(
            game=game, name="Deck", settings={"effect": {"kind": "seagulls"}}
        )
        other = Table.objects.create(
            game=game, name="Shore", settings={"effect": {"kind": "ocean_storm"}}
        )
        self.other = other
        objects = [
            ("image", {"imageFrame": "treasuremap"}),
            ("token", {"frame": "porthole"}),
            ("image", {"imageFrame": "porthole", "frame": "porthole"}),
            ("die", {"skin": "doubloon"}),
            ("note", {"style": "logbook", "font": "oldprint"}),
            ("path", {"style": "kelp", "motion": "bob", "end": "anchor"}),
            ("marker", {"style": "jollyroger"}),
            ("note", {"style": "parchment"}),
        ]
        self.objects = [
            TableObject.objects.create(table=self.table, kind=kind, data=data)
            for kind, data in objects
        ]
        user = User.objects.create(username="sailor")
        self.prefs = UserPrefs.objects.create(
            user=user,
            values={
                "token-frames.frame": "lifebuoy",
                "dice-effects.effects": {"one": "tidalwave"},
            },
        )
        self.game_prefs = UserPrefs.objects.create(
            user=user, game=game, values={"pings.style": "splash"}
        )

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def state(self):
        from taflor_server.models import Table, TableObject, UserPrefs

        return (
            [
                Table.objects.get(pk=table.pk).settings
                for table in (self.table, self.other)
            ],
            # Only the data: the model has columns later migrations add.
            [
                TableObject.objects.values_list("data", flat=True).get(pk=row.pk)
                for row in self.objects
            ],
            [
                UserPrefs.objects.get(pk=row.pk).values
                for row in (self.prefs, self.game_prefs)
            ],
        )

    def test_forward_and_back(self):
        before = self.state()
        self.executor.loader.build_graph()
        self.executor.migrate(AFTER)
        settings, data, prefs = self.state()
        self.assertEqual(
            settings,
            [
                {"effect": {"kind": sea("seagulls")}},
                {"effect": {"kind": "ocean_storm"}},
            ],
        )
        self.assertEqual(
            data,
            [
                {"imageFrame": sea("treasuremap")},
                {"frame": sea("porthole")},
                {"imageFrame": sea("porthole"), "frame": "porthole"},
                {"skin": sea("doubloon")},
                {"style": sea("logbook"), "font": "oldprint"},
                {"style": sea("kelp"), "motion": sea("bob"), "end": sea("anchor")},
                {"style": sea("jollyroger")},
                {"style": "parchment"},
            ],
        )
        self.assertEqual(
            prefs,
            [
                {
                    "token-frames.frame": sea("lifebuoy"),
                    "dice-effects.effects": {"one": sea("tidalwave")},
                },
                {"pings.style": "splash"},
            ],
        )
        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        self.assertEqual(self.state(), before)
