"""Adopt the tables of a previous app with the label ``table`` (SPEC §14.3).

A host that ran its own app with the label ``table`` and brought its schema to exactly
Taflor's ``0001_taflor_initial`` switches to ``taflor_server`` with this command, between
deploying Taflor and ``migrate``. It records ``table.0001_taflor_initial`` as applied, so that
``migrate`` goes on with Taflor's later migrations instead of creating the tables again.

The host lists its previous app's migrations in the setting ``TABLE_ADOPTED_MIGRATIONS``
(their names in the app ``table``, e.g. ``["0001_initial", "0002_…"]``). The command records
nothing unless:

- every one of them is recorded as applied, and no other migration of the app ``table`` is,
  apart from Taflor's own;
- every table of ``0001_taflor_initial`` exists with exactly its columns: the same names, types
  and nullability, no column missing and none left over.

Otherwise it fails and names what is missing or different. With ``0001_taflor_initial``
already recorded it says so and does nothing, and so it does on a database without migrations
of the app ``table`` (a fresh install).

A ``replaces`` list on ``0001_taflor_initial`` would do this without a command, but Django then
counts it as applied only where every replaced migration is recorded, and every database that
applied it without them (all Taflor installs) would run it again.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DEFAULT_DB_ALIAS, connections
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder

APP = "table"
INITIAL = "0001_taflor_initial"


def adopted_migrations():
    """The names of the previous app's migrations, from ``TABLE_ADOPTED_MIGRATIONS``."""
    names = getattr(settings, "TABLE_ADOPTED_MIGRATIONS", None) or []
    if isinstance(names, str) or not all(
        isinstance(name, str) and name for name in names
    ):
        raise CommandError(
            "TABLE_ADOPTED_MIGRATIONS must be a list of migration names, "
            f"not {names!r}."
        )
    return list(dict.fromkeys(names))


def _column_type(db_type):
    """A column type as PostgreSQL's ``format_type`` writes it."""
    if db_type.startswith("varchar("):
        return "character varying" + db_type[len("varchar") :]
    return db_type


def initial_columns(connection):
    """``{table: {column: (type, null)}}`` of ``0001_taflor_initial``."""
    loader = MigrationLoader(None, ignore_no_migrations=True)
    state = loader.project_state((APP, INITIAL), at_end=True)
    tables = {}
    for model in state.apps.get_models(include_auto_created=True):
        if model._meta.app_label == APP:
            tables[model._meta.db_table] = {
                field.column: (_column_type(field.db_type(connection)), field.null)
                for field in model._meta.local_fields
            }
    return tables


def live_columns(connection, tables):
    """``{table: {column: (type, null)}}`` of those of ``tables`` that exist."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod),
                   NOT a.attnotnull
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            WHERE c.relname = ANY(%s) AND c.relkind IN ('r', 'p')
              AND pg_table_is_visible(c.oid) AND a.attnum > 0 AND NOT a.attisdropped
            """,
            [list(tables)],
        )
        live = {}
        for table, column, type_, null in cursor.fetchall():
            live.setdefault(table, {})[column] = (type_, null)
    return live


def _null(null):
    return "NULL" if null else "NOT NULL"


def column_differences(connection):
    """What the database's tables lack or have beyond ``0001_taflor_initial``."""
    expected = initial_columns(connection)
    live = live_columns(connection, expected)
    differences = []
    for table, columns in sorted(expected.items()):
        if table not in live:
            differences.append(f"{table}: no such table")
            continue
        found = live[table]
        for column in sorted(columns.keys() | found.keys()):
            name = f"{table}.{column}"
            if column not in found:
                differences.append(f"{name}: missing")
            elif column not in columns:
                differences.append(f"{name}: not in {INITIAL}")
            elif found[column] != columns[column]:
                (type_, null), (want_type, want_null) = found[column], columns[column]
                differences.append(
                    f"{name}: {type_} {_null(null)}, "
                    f"{INITIAL} has {want_type} {_null(want_null)}"
                )
    return differences


class Command(BaseCommand):
    help = (
        "Record table.0001_taflor_initial as applied on a database whose tables a previous "
        "app with the label 'table' brought to that schema (TABLE_ADOPTED_MIGRATIONS). Run it "
        "before migrate."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--database",
            default=DEFAULT_DB_ALIAS,
            help='The database to adopt the tables in. Default: "default".',
        )

    def handle(self, *args, database, **options):
        connection = connections[database]
        recorder = MigrationRecorder(connection)
        if not recorder.has_table():
            self.stdout.write("No migrations are recorded yet: nothing to adopt.")
            return
        recorded = {name for app, name in recorder.applied_migrations() if app == APP}
        if INITIAL in recorded:
            self.stdout.write(f"{APP}.{INITIAL} is already recorded: nothing to adopt.")
            return
        adopted = adopted_migrations()
        own = {
            name
            for app, name in MigrationLoader(
                None, ignore_no_migrations=True
            ).disk_migrations
            if app == APP
        }
        unknown = sorted(recorded - own - set(adopted))
        if unknown:
            raise CommandError(
                f"These migrations of the app '{APP}' are recorded, but neither Taflor's nor "
                f"in TABLE_ADOPTED_MIGRATIONS: {', '.join(unknown)}."
            )
        if not recorded & set(adopted):
            self.stdout.write(
                f"No migrations of a previous app '{APP}' are recorded: nothing to adopt."
            )
            return
        missing = [name for name in adopted if name not in recorded]
        if missing:
            raise CommandError(
                "These migrations of TABLE_ADOPTED_MIGRATIONS are not recorded as applied: "
                f"{', '.join(missing)}. Apply them with the previous app first."
            )
        differences = column_differences(connection)
        if differences:
            raise CommandError(
                f"The tables don't have the columns of {APP}.{INITIAL}:\n"
                + "\n".join(f"- {difference}" for difference in differences)
            )
        recorder.record_applied(APP, INITIAL)
        self.stdout.write(
            self.style.SUCCESS(
                f"Recorded {APP}.{INITIAL} as applied. Run migrate next."
            )
        )
