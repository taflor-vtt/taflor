"""The document store's migration is additive: rows of the 0.10.0 state stay as they were,
and it goes back and forth."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

APP = "table"
#: The last migration of 0.10.0.
BEFORE = [(APP, "0006_game_archived_at")]


def documents_migration(executor):
    names = [
        name
        for app, name in executor.loader.disk_migrations
        if app == APP and name.endswith("_documents")
    ]
    return [(APP, names[0])]


class DocumentsMigrationTest(TransactionTestCase):
    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def rows(self, apps):
        Game = apps.get_model(APP, "Game")
        Table = apps.get_model(APP, "Table")
        TableObject = apps.get_model(APP, "TableObject")
        return (
            list(Game.objects.order_by("pk").values()),
            list(Table.objects.order_by("pk").values()),
            list(TableObject.objects.order_by("pk").values()),
        )

    def test_existing_rows_stay(self):
        executor = MigrationExecutor(connection)
        after = documents_migration(executor)
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        game = apps.get_model(APP, "Game").objects.create(
            key="sixth", name="Sixth", system="phasesix"
        )
        table = apps.get_model(APP, "Table").objects.create(
            game=game, name="Crypt", settings={"ext": {"phasesix": {"round": 2}}}
        )
        TableObject = apps.get_model(APP, "TableObject")
        TableObject.objects.create(table=table, kind="token", data={"name": "Rook"})
        TableObject.objects.create(
            table=table, kind="phasesix:clock", data={"segments": 4}
        )
        before = self.rows(apps)

        executor = MigrationExecutor(connection)
        executor.migrate(after)
        apps = executor.loader.project_state(after).apps
        self.assertEqual(self.rows(apps), before)
        self.assertFalse(apps.get_model(APP, "Document").objects.exists())

        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        self.assertEqual(self.rows(apps), before)
