"""Characters migration 0002 moves a 0.10 database's ``CharacterRoll`` rows
into the core's log (``RollRecord``), in their order, and drops the model.
Nothing else changes, and a user and a game can still be deleted."""

import datetime

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [("taflor_characters", "0001_characters"), ("table", "0006_game_archived_at")]
AFTER = [("taflor_characters", "0002_rolls_to_core")]
THEN = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)


class RollsToCoreTests(TransactionTestCase):
    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.executor.migrate(BEFORE)
        self.executor.loader.build_graph()
        apps = self.executor.loader.project_state(BEFORE).apps
        Game = apps.get_model("table", "Game")
        Table = apps.get_model("table", "Table")
        TableObject = apps.get_model("table", "TableObject")
        CharacterRoll = apps.get_model("taflor_characters", "CharacterRoll")
        User = apps.get_model(*get_user_model()._meta.label.split("."))
        self.user = User.objects.create(username="rolling")
        self.game = Game.objects.create(key="g", name="G")
        self.other = Game.objects.create(key="o", name="O")
        table = Table.objects.create(game=self.game, name="T")
        TableObject.objects.create(table=table, kind="token", data={"frame": "x"})
        actor = {"provider": "taflor-characters", "kind": "character", "id": "7"}
        self.entries = [
            {"roll_id": "r1", "at": 1000, "total": 3, "actor": actor},
            {"roll_id": "r2", "at": 2000, "total": 9, "actor": None},
            {"roll_id": "x1", "at": 3000, "total": 4},
        ]
        CharacterRoll.objects.create(
            game=self.game, user=self.user, entry=self.entries[0]
        )
        CharacterRoll.objects.create(game=self.game, user=None, entry=self.entries[1])
        CharacterRoll.objects.create(
            game=self.other, user=self.user, entry=self.entries[2]
        )
        # Times of the past, so a round trip that stamps "now" shows.
        for days, pk in enumerate(CharacterRoll.objects.values_list("pk", flat=True)):
            at = THEN - datetime.timedelta(days=days)
            CharacterRoll.objects.filter(pk=pk).update(at=at)
        self.times = list(
            CharacterRoll.objects.order_by("pk").values_list("at", flat=True)
        )
        self.before = self.core_rows(apps)

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    @staticmethod
    def core_rows(apps):
        return {
            name: list(apps.get_model("table", name).objects.order_by("pk").values())
            for name in ("Game", "Table", "TableObject")
        }

    def test_forward_moves_every_roll_in_order(self):
        self.executor.loader.build_graph()
        self.executor.migrate(AFTER)
        apps = self.executor.loader.project_state(AFTER).apps
        RollRecord = apps.get_model("table", "RollRecord")
        rows = list(
            RollRecord.objects.order_by("pk").values_list(
                "game_id", "user_id", "table_id", "roll_id", "at", "actor", "entry"
            )
        )
        self.assertEqual(
            rows,
            [
                (
                    self.game.pk,
                    self.user.pk,
                    None,
                    "r1",
                    1000,
                    self.entries[0]["actor"],
                    self.entries[0],
                ),
                (self.game.pk, None, None, "r2", 2000, None, self.entries[1]),
                (self.other.pk, self.user.pk, None, "x1", 3000, None, self.entries[2]),
            ],
        )
        self.assertEqual(
            list(
                RollRecord.objects.order_by("pk").values_list("created_at", flat=True)
            ),
            self.times,
        )
        self.assertNotIn(
            "taflor_characters_characterroll", connection.introspection.table_names()
        )
        self.assertEqual(self.core_rows(apps), self.before)
        # A user goes, their rolls stay; a game goes with its rolls.
        apps.get_model(*get_user_model()._meta.label.split(".")).objects.filter(
            pk=self.user.pk
        ).delete()
        self.assertEqual(RollRecord.objects.filter(user__isnull=True).count(), 3)
        apps.get_model("table", "Game").objects.filter(pk=self.game.pk).delete()
        self.assertEqual(
            list(RollRecord.objects.values_list("roll_id", flat=True)), ["x1"]
        )

    def test_back_restores_the_rows(self):
        self.executor.loader.build_graph()
        self.executor.migrate(AFTER)
        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        CharacterRoll = apps.get_model("taflor_characters", "CharacterRoll")
        self.assertEqual(
            list(
                CharacterRoll.objects.order_by("pk").values_list(
                    "game_id", "entry", "at"
                )
            ),
            [
                (self.game.pk, self.entries[0], self.times[0]),
                (self.game.pk, self.entries[1], self.times[1]),
                (self.other.pk, self.entries[2], self.times[2]),
            ],
        )
