"""Columns added to existing tables keep a database default, so code of an
older release still inserts rows: while a rolling deploy runs old and new
replicas side by side, and after a rollback to an older image (0012)."""

import uuid

from django.db import connection
from django.db.migrations import AddField
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase

from taflor_server.models import TableObject
from taflor_server.testing.fixtures import make_object, make_table

#: (table, column) of the columns added to an existing table, with the
#: release that added them. A new one goes here with its ``db_default`` (or
#: ``null=True``), see "Migrations" in server/README.md.
ADDED_COLUMNS = [
    ("table_game", "archived_at", "0.9.0"),
    ("table_tableobject", "unfit", "0.12.0"),
    ("table_game", "cover", "1.1.0"),
    ("table_game", "cover_art", "1.1.0"),
    ("table_game", "played_at", "1.1.0"),
]


def added_columns():
    """``{(table, column): migration}`` of every column an ``AddField`` adds to
    a table an earlier migration made, in the migrations a host runs: the
    server's own apps, without the test-only ones in ``taflor_server.testing``.
    A column a later migration removes again before any release had it (0018)
    is left out."""
    loader = MigrationLoader(None, ignore_no_migrations=True)
    final = loader.project_state()
    found = {}
    for key, migration in loader.disk_migrations.items():
        module = type(migration).__module__
        if not module.startswith("taflor_server.") or module.startswith(
            "taflor_server.testing."
        ):
            continue
        before = loader.project_state(key, at_end=False)
        app = key[0]
        for operation in migration.operations:
            if not isinstance(operation, AddField):
                continue
            # A field of a model the same migration creates belongs to its new table.
            state = before.models.get((app, operation.model_name_lower))
            field = operation.field.clone()
            if state is None or field.many_to_many:
                continue  # an M2M field is a table of its own, not a column
            kept = final.models.get((app, operation.model_name_lower))
            if kept is None or operation.name not in kept.fields:
                continue
            field.set_attributes_from_name(operation.name)
            table = state.options.get("db_table") or f"{app}_{state.name_lower}"
            found[table, field.column] = f"{app}.{key[1]}"
    return found


class OldInsertTests(TestCase):
    def test_added_columns_lists_every_column_the_migrations_add(self):
        listed = {(table, column) for table, column, _since in ADDED_COLUMNS}
        added = added_columns()
        self.assertIn(("table_tableobject", "unfit"), added)
        missing = {
            column: name for column, name in added.items() if column not in listed
        }
        self.assertEqual(
            missing, {}, "add these to ADDED_COLUMNS, with a db_default or null=True"
        )

    def test_added_columns_have_a_database_default(self):
        with connection.cursor() as cursor:
            for table, column, since in ADDED_COLUMNS:
                with self.subTest(column=f"{table}.{column}", since=since):
                    cursor.execute(
                        "SELECT is_nullable, column_default FROM information_schema.columns"
                        " WHERE table_name = %s AND column_name = %s",
                        [table, column],
                    )
                    nullable, default = cursor.fetchone()
                    self.assertTrue(nullable == "YES" or default is not None)

    def test_an_insert_without_unfit_makes_a_fit_object(self):
        """A copy of a row, inserted as code before 0.12 would: without
        ``unfit``."""
        obj = make_object(make_table().table, kind="note", name="Clue")
        columns = [
            field.column
            for field in TableObject._meta.concrete_fields
            if field.column not in ("id", "unfit")
        ]
        names = ", ".join(connection.ops.quote_name(column) for column in columns)
        new_id = uuid.uuid4()
        with connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO table_tableobject (id, {names})"  # noqa: S608
                f" SELECT %s, {names} FROM table_tableobject WHERE id = %s",
                [new_id, obj.pk],
            )
        copy = TableObject.objects.get(pk=new_id)
        self.assertEqual((copy.name, copy.unfit), ("Clue", False))
