"""Columns added to existing tables keep a database default, so code of an
older release still inserts rows: while a rolling deploy runs old and new
replicas side by side, and after a rollback to an older image (0012)."""

import uuid

from django.db import connection
from django.test import TestCase

from taflor_server.models import TableObject
from taflor_server.testing.fixtures import make_object, make_table

#: (table, column) of the columns added to an existing table, with the
#: release that added them. A new one goes here with its ``db_default``.
ADDED_COLUMNS = [
    ("table_tableobject", "unfit", "0.12.0"),
]


class OldInsertTests(TestCase):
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
