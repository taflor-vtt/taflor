"""``manage.py taflor_adopt_tables`` (SPEC §14.3): a previous app's tables become Taflor's.

Each test changes ``django_migrations`` and the schema inside its own transaction, which
PostgreSQL rolls back with both. The test database has Taflor's schema at
``0001_taflor_initial``, as a previous app leaves it once it reaches that schema. Once a later
Taflor migration changes the schema, ``adoptable`` has to unapply it first.
"""

from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder
from django.test import TestCase, override_settings

from taflor_server.management.commands import taflor_adopt_tables as command

APP = "table"
INITIAL = "0001_taflor_initial"
PREVIOUS = [f"{n:04}_previous_{n}" for n in range(1, 39)]


def recorded():
    return {
        name
        for app, name in MigrationRecorder(connection).applied_migrations()
        if app == APP
    }


def record_only(names):
    """The app ``table`` has exactly ``names`` recorded."""
    recorder = MigrationRecorder(connection)
    recorder.migration_qs.filter(app=APP).delete()
    for name in names:
        recorder.record_applied(APP, name)


def adopt(**settings):
    out = StringIO()
    with override_settings(**{"TABLE_ADOPTED_MIGRATIONS": PREVIOUS, **settings}):
        call_command("taflor_adopt_tables", stdout=out)
    return out.getvalue()


def sql(statement):
    with connection.cursor() as cursor:
        cursor.execute(statement)


class AdoptTablesTests(TestCase):
    def adoptable(self):
        """A previous app's database: its 38 migrations recorded, none of Taflor's, and the
        schema of ``0001_taflor_initial``: the columns later migrations added are gone."""
        record_only(PREVIOUS)
        # 0006_game_archived_at
        sql("ALTER TABLE table_game DROP COLUMN archived_at")
        # 0011_object_unfit
        sql("ALTER TABLE table_tableobject DROP COLUMN unfit")
        # 0015_game_cover_played
        for column in ("cover", "cover_art", "played_at"):
            sql(f"ALTER TABLE table_game DROP COLUMN {column}")

    def assertRefused(self, *parts, **settings):
        with self.assertRaises(CommandError) as raised:
            adopt(**settings)
        for part in parts:
            self.assertIn(part, str(raised.exception))
        self.assertNotIn(INITIAL, recorded())
        return str(raised.exception)

    def test_it_records_the_initial_migration_and_migrate_goes_on_from_there(self):
        self.adoptable()
        self.assertIn(f"Recorded {APP}.{INITIAL} as applied", adopt())
        self.assertEqual(recorded(), {*PREVIOUS, INITIAL})
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        names = [migration.name for migration, _ in plan if migration.app_label == APP]
        later = sorted(
            name
            for app, name in executor.loader.disk_migrations
            if app == APP and name != INITIAL
        )
        self.assertIn("0002_sea_pack_ids", later)
        self.assertEqual(names, later)

    def test_a_second_run_does_nothing(self):
        self.adoptable()
        adopt()
        self.assertIn("already recorded", adopt())
        self.assertEqual(recorded(), {*PREVIOUS, INITIAL})

    def test_a_taflor_install_is_left_alone(self):
        # The test database itself: Taflor's own migrations, applied by migrate.
        before = recorded()
        self.assertIn(INITIAL, before)
        self.assertIn("already recorded", adopt())
        self.assertIn("already recorded", adopt(TABLE_ADOPTED_MIGRATIONS=[]))
        self.assertEqual(recorded(), before)

    def test_a_fresh_database_is_left_alone(self):
        record_only([])
        self.assertIn("nothing to adopt", adopt())
        self.assertIn("nothing to adopt", adopt(TABLE_ADOPTED_MIGRATIONS=[]))
        self.assertEqual(recorded(), set())
        with mock.patch.object(MigrationRecorder, "has_table", return_value=False):
            self.assertIn("No migrations are recorded yet", adopt())
        self.assertEqual(recorded(), set())

    def test_a_partial_set_is_refused_and_named(self):
        record_only(PREVIOUS[:34])
        message = self.assertRefused(", ".join(PREVIOUS[34:]))
        self.assertNotIn(PREVIOUS[33], message)

    def test_a_migration_neither_taflors_nor_listed_is_refused(self):
        record_only([*PREVIOUS, "0039_previous_fix"])
        self.assertRefused("0039_previous_fix")
        # Without the setting, the previous app's migrations are all unknown.
        self.adoptable()
        self.assertRefused(PREVIOUS[0], PREVIOUS[-1], TABLE_ADOPTED_MIGRATIONS=[])

    def test_a_setting_that_is_no_list_of_names_is_refused(self):
        self.adoptable()
        for value in ("0001_previous_1", [""], [("table", "0001_previous_1")]):
            with self.subTest(value=value):
                self.assertRefused(
                    "TABLE_ADOPTED_MIGRATIONS", TABLE_ADOPTED_MIGRATIONS=value
                )

    def test_the_schema_matches_its_initial_migration(self):
        self.adoptable()
        self.assertEqual(command.column_differences(connection), [])

    def test_column_differences_are_refused_and_named(self):
        self.adoptable()
        sql("ALTER TABLE table_tableobject ALTER COLUMN kind TYPE varchar(10)")
        sql("ALTER TABLE table_table ADD COLUMN campaign_id integer")
        sql("ALTER TABLE table_table ALTER COLUMN game_id DROP NOT NULL")
        sql("ALTER TABLE table_tableobject DROP COLUMN source")
        sql("ALTER TABLE table_savedview RENAME TO table_savedview_old")
        self.assertRefused(
            "table_tableobject.kind: character varying(10) NOT NULL, "
            f"{INITIAL} has character varying(80) NOT NULL",
            f"table_table.campaign_id: not in {INITIAL}",
            f"table_table.game_id: integer NULL, {INITIAL} has integer NOT NULL",
            "table_tableobject.source: missing",
            "table_savedview: no such table",
        )

    def test_a_type_alone_is_a_difference(self):
        self.adoptable()
        sql("ALTER TABLE table_tableobject ALTER COLUMN x TYPE real")
        self.assertRefused("table_tableobject.x: real NOT NULL")

    def test_the_many_to_many_table_is_compared_too(self):
        self.adoptable()
        sql("ALTER TABLE table_tableobject_controlled_by ADD COLUMN extra integer")
        self.assertRefused("table_tableobject_controlled_by.extra: not in")
