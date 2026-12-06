"""Tests of the test runner and its test databases (``taflor_server.testing``)."""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import psycopg
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connections
from django.test import SimpleTestCase, override_settings
from django.utils import translation
from psycopg import sql

import taflor_server
from taflor_server.testing import databases, runner

SERVER_DIR = Path(taflor_server.__file__).resolve().parent.parent
SAMPLE_SUITE = "taflor_server.testing.tests.sample_suite"
SMOKE_SETTINGS = "taflor_server.testing.tests.smoke_settings"


def fake_connection(test_name):
    return SimpleNamespace(
        creation=SimpleNamespace(_get_test_db_name=lambda: test_name)
    )


class TestDatabasesNamesTests(SimpleTestCase):
    def test_template_name_includes_the_test_database_name(self):
        test_databases = databases.TestDatabases(fake_connection("test_alpha"), print)
        self.assertEqual(
            test_databases.template,
            f"test_alpha_template_{databases.migrations_fingerprint()}",
        )

    def test_names_of_a_parallel_run(self):
        test_databases = databases.TestDatabases(fake_connection("test_alpha"), print)
        self.assertEqual(test_databases.names(1), ["test_alpha"])
        self.assertEqual(
            test_databases.names(3),
            ["test_alpha", "test_alpha_1", "test_alpha_2", "test_alpha_3"],
        )

    def test_too_long_name_is_refused(self):
        # PostgreSQL would cut the template's name off and merge templates of distinct names.
        with self.assertRaises(ImproperlyConfigured):
            databases.TestDatabases(fake_connection("test_" + "x" * 30), print)


class FingerprintTests(SimpleTestCase):
    def setUp(self):
        self.app_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.app_dir / "migrations").mkdir()
        self.migration = self.app_dir / "migrations" / "0001_initial.py"
        self.migration.write_text("operations = []\n")
        app_config = SimpleNamespace(label="sample", path=str(self.app_dir))
        self.enterContext(
            mock.patch.object(
                databases.apps, "get_app_configs", return_value=[app_config]
            )
        )

    def test_same_files_same_fingerprint(self):
        self.assertEqual(
            databases.migrations_fingerprint(), databases.migrations_fingerprint()
        )

    def test_changed_migration_changes_the_fingerprint(self):
        before = databases.migrations_fingerprint()
        self.migration.write_text("operations = [None]\n")
        self.assertNotEqual(databases.migrations_fingerprint(), before)

    def test_new_migration_changes_the_fingerprint(self):
        before = databases.migrations_fingerprint()
        (self.app_dir / "migrations" / "0002_more.py").write_text("")
        self.assertNotEqual(databases.migrations_fingerprint(), before)


class FirstTests(unittest.TestCase):
    def test_a(self):
        pass


class SecondTests(unittest.TestCase):
    def test_a(self):
        pass

    def test_b(self):
        pass


class DurationsTests(SimpleTestCase):
    def setUp(self):
        cache = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"XDG_CACHE_HOME": cache}))
        self.runner = runner.TaflorTestRunner(verbosity=0)

    def suite(self):
        loader = unittest.TestLoader()
        return SimpleNamespace(
            subsuites=[
                loader.loadTestsFromTestCase(FirstTests),
                loader.loadTestsFromTestCase(SecondTests),
            ]
        )

    def labels(self, suite):
        return [runner.class_label(subsuite) for subsuite in suite.subsuites]

    def test_durations_path_is_below_the_cache(self):
        self.assertEqual(
            runner.durations_path(),
            Path(os.environ["XDG_CACHE_HOME"], "taflor", "test-durations.json"),
        )

    def test_unknown_classes_by_their_number_of_tests(self):
        suite = self.suite()
        self.runner._slowest_first(suite)
        self.assertEqual(
            self.labels(suite),
            [f"{__name__}.SecondTests", f"{__name__}.FirstTests"],
        )

    def test_known_classes_by_their_last_duration(self):
        path = runner.durations_path()
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({f"{__name__}.FirstTests": 9.0}))
        suite = self.suite()
        self.runner._slowest_first(suite)
        self.assertEqual(
            self.labels(suite),
            [f"{__name__}.FirstTests", f"{__name__}.SecondTests"],
        )

    def test_save_merges_the_run_into_the_known_durations(self):
        path = runner.durations_path()
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"a.Old": 1.0, "a.Again": 2.0}))
        self.runner._media_root = self.enterContext(tempfile.TemporaryDirectory())
        Path(self.runner._media_root, "durations.tsv").write_text(
            "a.Again\t3.500\na.New\t0.250\n"
        )
        self.runner._save_durations()
        self.assertEqual(
            json.loads(path.read_text()),
            {"a.Old": 1.0, "a.Again": 3.5, "a.New": 0.25},
        )
        self.assertEqual(list(path.parent.glob("*.tmp")), [])


class IsolationTests(SimpleTestCase):
    def test_quiet_logging_hides_4xx_and_leaves_the_settings_alone(self):
        logging = {"version": 1, "loggers": {"django.request": {"level": "WARNING"}}}
        with override_settings(LOGGING=logging):
            config = runner.quiet_logging()
        self.assertEqual(config["loggers"]["django.request"]["level"], "ERROR")
        self.assertEqual(logging["loggers"]["django.request"]["level"], "WARNING")

    def test_runs_log_4xx_quietly(self):
        self.assertEqual(
            settings.LOGGING["loggers"]["django.request"]["level"], "ERROR"
        )

    def test_default_language_result(self):
        result_class = runner.TaflorTestRunner(verbosity=0).get_resultclass()
        result = result_class(stream=io.StringIO(), descriptions=False, verbosity=0)
        translation.activate("de")
        self.addCleanup(translation.deactivate)
        result.startTest(self)
        self.assertEqual(translation.get_language(), settings.LANGUAGE_CODE)
        translation.activate("de")
        result.stopTest(self)
        self.assertEqual(translation.get_language(), settings.LANGUAGE_CODE)


class RunnerRunsTests(SimpleTestCase):
    """Runs of ``sample_suite`` in child processes, on databases of their own."""

    def setUp(self):
        self.cache = self.enterContext(tempfile.TemporaryDirectory())
        self.names = []

    def database_name(self):
        name = f"trun{os.getpid()}x{len(self.names)}"
        self.names.append(name)
        self.addCleanup(self.drop_databases, name)
        return name

    def admin(self):
        params = connections["default"].get_connection_params()
        params["dbname"] = "postgres"
        params.pop("cursor_factory", None)
        params.pop("context", None)
        return psycopg.connect(**params, autocommit=True)

    def databases_of(self, name):
        pattern = re.compile(
            rf"test_{name}(_\d+|_template_[0-9a-f]{{16}}({databases.BUILD_SUFFIX})?)?"
        )
        with self.admin() as admin:
            rows = admin.execute("SELECT datname FROM pg_database").fetchall()
        return sorted(row[0] for row in rows if pattern.fullmatch(row[0]))

    def drop_databases(self, name):
        found = self.databases_of(name)
        with self.admin() as admin:
            for database in found:
                admin.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                        sql.Identifier(database)
                    )
                )

    def start(self, name):
        db = settings.DATABASES["default"]
        env = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": SMOKE_SETTINGS,
            "XDG_CACHE_HOME": self.cache,
            "DATABASE_NAME": name,
            "DATABASE_USER": str(db["USER"] or ""),
            "DATABASE_PASSWORD": str(db["PASSWORD"] or ""),
            "DATABASE_HOST": str(db["HOST"] or ""),
            "DATABASE_PORT": str(db["PORT"] or ""),
        }
        return subprocess.Popen(
            [sys.executable, "-m", "django", "test", SAMPLE_SUITE, "--parallel", "2"],
            cwd=SERVER_DIR,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def finish(self, process):
        output, _ = process.communicate(timeout=300)
        self.assertEqual(process.returncode, 0, output)
        return output

    def test_second_run_reuses_the_template_and_the_databases(self):
        name = self.database_name()
        first = self.finish(self.start(name))
        self.assertIn(
            f"Migrating the test database template test_{name}_template_", first
        )
        self.assertIn("Cloning 3 test database(s)", first)
        second = self.finish(self.start(name))
        self.assertNotIn("Migrating", second)
        self.assertNotIn("Cloning", second)
        fingerprint = re.search(r"_template_([0-9a-f]{16})", first).group(1)
        self.assertEqual(
            self.databases_of(name),
            sorted(
                [
                    f"test_{name}",
                    f"test_{name}_1",
                    f"test_{name}_2",
                    f"test_{name}_template_{fingerprint}",
                ]
            ),
        )
        self.assertTrue(Path(self.cache, "taflor", "test-durations.json").exists())

    def test_concurrent_runs_with_different_names(self):
        names = [self.database_name(), self.database_name()]
        processes = [self.start(name) for name in names]
        outputs = [self.finish(process) for process in processes]
        for name, output in zip(names, outputs, strict=True):
            self.assertIn(f"Migrating the test database template test_{name}_", output)
            self.assertNotIn("Waiting for", output)
