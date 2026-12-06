"""Test databases cloned from a migrated template.

Applying all migrations is slow, so the runner does it once per set of migration files: it
migrates a template database, empties it and clones every test database from it. A test database
is reused as long as it was cloned from the current template and the run that used it last ended
cleanly.

The template keeps the rows that ``post_migrate`` creates (content types and permissions) and
nothing else, so tests never see rows from data migrations. A ``TransactionTestCase`` flush
empties the same tables: afterwards a database is as clean as the template, and no
``post_migrate`` has to run again.

Every name derives from the test database's name (``test_<DATABASE_NAME>``): the template is
``test_<DATABASE_NAME>_template_<fingerprint>``. Checkouts that set their own ``DATABASE_NAME``
never touch each other's databases, and runs with the same name wait for each other.
"""

import contextlib
import fcntl
import hashlib
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.core.management.color import no_style
from django.db import connections
from django.test import TransactionTestCase
from psycopg import sql

# What post_migrate creates; a flush keeps it, so it never has to run again.
KEPT_TABLES = frozenset({"django_migrations", "django_content_type", "auth_permission"})
# Templates no run has used for this long are dropped.
TEMPLATE_MAX_AGE_DAYS = 7
# PostgreSQL cuts longer names off (NAMEDATALEN - 1), which would merge distinct names.
MAX_NAME_LENGTH = 63
BUILD_SUFFIX = "_build"
FINGERPRINT_RE = re.compile(r"[0-9a-f]{16}")

_flushed_tables = {}


def cache_dir():
    """``~/.cache/taflor`` (or below ``XDG_CACHE_HOME``)."""
    cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(cache) / "taflor"


def migrations_fingerprint():
    """A hash of every installed app's migration files."""
    digest = hashlib.sha1()
    for app_config in sorted(apps.get_app_configs(), key=lambda c: c.label):
        for path in sorted(Path(app_config.path, "migrations").glob("**/*.py")):
            digest.update(str(path.relative_to(app_config.path)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def flush(connection):
    """Empty every table except those ``post_migrate`` fills."""
    if connection.alias not in _flushed_tables:
        _flushed_tables[connection.alias] = [
            table
            for table in connection.introspection.django_table_names(
                only_existing=True, include_views=False
            )
            if table not in KEPT_TABLES
        ]
    statements = connection.ops.sql_flush(
        no_style(), _flushed_tables[connection.alias], allow_cascade=False
    )
    connection.ops.execute_sql_flush(statements)


_django_fixture_teardown = TransactionTestCase._fixture_teardown


def _fixture_teardown(self):
    # available_apps and serialized_rollback need Django's own flush.
    if self.available_apps is not None or self.serialized_rollback:
        return _django_fixture_teardown(self)
    for alias in self._databases_names(include_mirrors=False):
        flush(connections[alias])


def patch_transaction_test_case():
    """Flush ``TransactionTestCase`` databases without re-running post_migrate.

    Django's flush empties the content types and permissions too and has every app recreate
    them, which takes about half a second per test.
    """
    TransactionTestCase._fixture_teardown = _fixture_teardown


@contextlib.contextmanager
def one_run_per_database(test_name, log):
    """Wait until no other test run on this machine uses the databases of ``test_name``."""
    directory = cache_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / f"{test_name}.lock", "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.seek(0)
            holder = lock.read().strip() or "another test run"
            log(f"Waiting for {holder} to finish...")
            started = time.monotonic()
            fcntl.flock(lock, fcntl.LOCK_EX)
            log(f"Waited {time.monotonic() - started:.0f}s for the other test run.")
        lock.seek(0)
        lock.truncate()
        lock.write(f"the test run of pid {os.getpid()} in {os.getcwd()}")
        lock.flush()
        yield


class TestDatabases:
    """The template and the test databases of one connection."""

    def __init__(self, connection, log):
        self.connection = connection
        self.log = log
        self.fingerprint = migrations_fingerprint()
        self.test_name = connection.creation._get_test_db_name()
        self.template_prefix = f"{self.test_name}_template_"
        self.template = self.template_prefix + self.fingerprint
        if len(self.template + BUILD_SUFFIX) > MAX_NAME_LENGTH:
            raise ImproperlyConfigured(
                f"The test database name {self.test_name!r} is too long for its template "
                f"{self.template + BUILD_SUFFIX!r} ({MAX_NAME_LENGTH} characters at most); "
                "choose a shorter DATABASE_NAME."
            )

    def names(self, parallel):
        clones = [f"{self.test_name}_{index}" for index in range(1, parallel + 1)]
        return [self.test_name] + (clones if parallel > 1 else [])

    def _admin(self):
        params = self.connection.get_connection_params()
        params["dbname"] = "postgres"
        params.pop("cursor_factory", None)
        params.pop("context", None)
        return psycopg.connect(**params, autocommit=True)

    @staticmethod
    def _comments(admin, names):
        rows = admin.execute(
            "SELECT datname, shobj_description(oid, 'pg_database') "
            "FROM pg_database WHERE datname = ANY(%s)",
            [list(names)],
        ).fetchall()
        return dict(rows)

    @staticmethod
    def _comment(admin, name, text):
        admin.execute(
            sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                sql.Identifier(name), sql.Literal(text)
            )
        )

    def _state(self, status):
        return f"{self.fingerprint} {status}"

    def prepare(self, parallel, verbosity):
        """Make sure the template and the run's databases exist and are clean."""
        with self._admin() as admin:
            if self.template not in self._comments(admin, [self.template]):
                self._build_template(admin, verbosity)
            self._comment(admin, self.template, self._today(admin))
            names = self.names(parallel)
            comments = self._comments(admin, names)
            stale = [n for n in names if comments.get(n) != self._state("clean")]
            if stale:
                self.log(
                    f"Cloning {len(stale)} test database(s) from {self.template}..."
                )
                with ThreadPoolExecutor(max_workers=len(stale)) as pool:
                    list(pool.map(lambda n: self._clone(n, n in comments), stale))
            for name in names:
                self._comment(admin, name, self._state("in use"))

    def finish(self, parallel):
        """Mark the run's databases clean: the next run may reuse them."""
        with self._admin() as admin:
            for name in self.names(parallel):
                self._comment(admin, name, self._state("clean"))

    def _clone(self, name, exists):
        with self._admin() as admin:
            if exists:
                admin.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                        sql.Identifier(name)
                    )
                )
            admin.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                    sql.Identifier(name), sql.Identifier(self.template)
                )
            )

    @staticmethod
    def _today(admin):
        return admin.execute("SELECT current_date::text").fetchone()[0]

    def _build_template(self, admin, verbosity):
        """Migrate a new database, empty it and rename it to the template."""
        build = self.template + BUILD_SUFFIX
        self.log(f"Migrating the test database template {self.template}...")
        settings_dict = self.connection.settings_dict
        name, test_settings = settings_dict["NAME"], dict(settings_dict["TEST"])
        settings_dict["TEST"]["NAME"] = build
        try:
            self.connection.creation.create_test_db(
                verbosity=max(verbosity - 1, 0),
                autoclobber=True,
                serialize=False,
                keepdb=False,
            )
            flush(self.connection)
            _flushed_tables.pop(self.connection.alias, None)
        finally:
            self.connection.close()
            from django.conf import settings

            settings_dict["NAME"] = name
            settings_dict["TEST"] = test_settings
            settings.DATABASES[self.connection.alias]["NAME"] = name
        admin.execute(
            sql.SQL("ALTER DATABASE {} RENAME TO {}").format(
                sql.Identifier(build), sql.Identifier(self.template)
            )
        )
        self._drop_unused_templates(admin)

    def _drop_unused_templates(self, admin):
        """Drop this test database's older templates that no run has used for a while."""
        rows = admin.execute(
            "SELECT datname, shobj_description(oid, 'pg_database') FROM pg_database "
            "WHERE left(datname, %s) = %s AND datname <> %s",
            [len(self.template_prefix), self.template_prefix, self.template],
        ).fetchall()
        today = self._today(admin)
        for name, last_used in rows:
            if not FINGERPRINT_RE.fullmatch(name[len(self.template_prefix) :]):
                # Another test database's template, e.g. of DATABASE_NAME "x_template_y".
                continue
            age = admin.execute(
                "SELECT %s::date - %s::date", [today, last_used or "1970-01-01"]
            ).fetchone()[0]
            if age > TEMPLATE_MAX_AGE_DAYS:
                self.log(f"Dropping the unused test database template {name}...")
                admin.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                        sql.Identifier(name)
                    )
                )
