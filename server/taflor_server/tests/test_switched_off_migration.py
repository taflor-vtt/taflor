"""Migration 0018: a plugin that Taflor 1.2 to 1.4 switched off as malware stays off.

Those releases left it out of the games' locks and kept the pins (``PluginRecord.switched_off``).
0018 drops the field, so it first takes the pin out of the games it was switched off in.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

APP = "table"
BEFORE = [(APP, "0017_registry_statuses")]
AFTER = [(APP, "0018_drop_switched_off")]


class SwitchedOffMigrationTests(TransactionTestCase):
    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_the_switched_off_pins_go_and_the_rest_stays(self):
        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        Game = apps.get_model(APP, "Game")
        PluginRecord = apps.get_model(APP, "PluginRecord")

        def game(key, pins, off=()):
            return Game.objects.create(
                key=key,
                name=key,
                settings={"plugins": {"off": list(off), "pins": pins}, "other": 1},
            )

        crypt = game("crypt", {"moss": "1.0.0", "fern": "2.0.0"})
        cave = game("cave", {"moss": "1.0.0"})
        later = game("later", {"moss": "1.1.0"})
        game("untouched", {"moss": "1.0.0"})
        PluginRecord.objects.create(
            plugin_id="moss",
            version="1.0.0",
            kind="content",
            tier="content",
            sha256="a" * 64,
            switched_off={
                "reason": "It mines coins.",
                "games": [crypt.pk, cave.pk, later.pk],
            },
        )
        PluginRecord.objects.create(
            plugin_id="fern",
            version="2.0.0",
            kind="content",
            tier="content",
            sha256="b" * 64,
        )

        executor = MigrationExecutor(connection)
        executor.migrate(AFTER)
        Game = executor.loader.project_state(AFTER).apps.get_model(APP, "Game")
        settings = {game.key: game.settings for game in Game.objects.all()}
        self.assertEqual(
            settings["crypt"],
            {"plugins": {"off": [], "pins": {"fern": "2.0.0"}}, "other": 1},
        )
        # Nothing else pinned: the lock goes, the other settings stay.
        self.assertEqual(settings["cave"], {"other": 1})
        # Another version pinned since, and a game it wasn't switched off in, keep theirs.
        self.assertEqual(settings["later"]["plugins"]["pins"], {"moss": "1.1.0"})
        self.assertEqual(settings["untouched"]["plugins"]["pins"], {"moss": "1.0.0"})
        self.assertNotIn(
            "switched_off",
            [
                field.name
                for field in executor.loader.project_state(AFTER)
                .apps.get_model(APP, "PluginRecord")
                ._meta.get_fields()
            ],
        )
