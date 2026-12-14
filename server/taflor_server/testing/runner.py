"""The test runner of Taflor (``TEST_RUNNER``).

Run the tests with ``uv run python manage.py test`` in ``server/``.
"""

import contextlib
import copy
import json
import os
import shutil
import tempfile
import time
import unittest
import uuid
from pathlib import Path

import django
from django.conf import settings
from django.db import connections
from django.test import TestCase, override_settings
from django.test.runner import (
    DiscoverRunner,
    ParallelTestSuite,
    RemoteTestResult,
    RemoteTestRunner,
)
from django.utils import translation
from django.utils.log import configure_logging

from taflor_server.testing.databases import (
    TestDatabases,
    cache_dir,
    one_run_per_database,
    patch_transaction_test_case,
)

# Also in the parallel workers, which import this module for process_setup.
patch_transaction_test_case()

# Without --parallel; Django's default is one process. CHECK_JOBS is the share of the CPUs that
# claude-herdr gives a check run; two runs at once must not each start a process per CPU.
DEFAULT_PARALLEL = min(12, int(os.environ.get("CHECK_JOBS") or os.cpu_count() or 1))
# Guesses for test classes the durations file does not know yet.
SECONDS_PER_TEST = 0.3
SECONDS_PER_TRANSACTION_TEST = 1.0

_durations_log = None

#: The host of the official registry (SPEC §10.12). An instance without a trusted registry key
#: reads its index unsigned, and the standalone policy lists it, so a test that opens the
#: dashboard or the catalogue browser would read taflor.org. ``offline_registry`` keeps it out.
REGISTRY_HOST = "taflor.org"


def offline_registry():
    """Make ``installs.fetch`` find no address for ``REGISTRY_HOST`` in this process: the
    official index then fails as an unknown host, as on an instance without a network. Tests
    that read an index give it themselves (``mock.patch`` or ``tests.fakeweb``)."""
    from taflor_server.installs import fetch

    resolve = fetch.resolve

    def offline(host, port):
        if host == REGISTRY_HOST:
            raise OSError(f"the tests don't read {REGISTRY_HOST}")
        return resolve(host, port)

    fetch.resolve = offline


def quiet_logging():
    """``LOGGING`` without the 4xx warnings the tests provoke; server errors still show."""
    config = copy.deepcopy(settings.LOGGING)
    if "django.request" in config.get("loggers", {}):
        config["loggers"]["django.request"]["level"] = "ERROR"
    return config


def process_model_settings():
    """The cache and the channel layer of this process's tests: in memory, or with
    ``REDIS_URL`` the multi-process model's Redis (SPEC §2.2, the CI's process-model job),
    under keys of this process alone. The workers' test databases hand out the same primary
    keys, so with shared keys one worker's tests would get the groups and cached objects of
    another's tables."""
    if not getattr(settings, "REDIS_URL", ""):
        return {
            "CACHES": {
                "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
            },
        }
    prefix = f"taflor-test-{uuid.uuid4().hex[:12]}"
    layer = settings.CHANNEL_LAYERS["default"]
    return {
        "CACHES": {
            "default": {
                **settings.CACHES["default"],
                "BACKEND": "taflor_server.testing.cache.ProcessRedisCache",
                "KEY_PREFIX": prefix,
            }
        },
        "CHANNEL_LAYERS": {
            "default": {**layer, "CONFIG": {**layer["CONFIG"], "prefix": prefix}}
        },
    }


def isolation_settings(media_root):
    return override_settings(
        MEDIA_ROOT=media_root,
        **process_model_settings(),
        # Hashing passwords with the default PBKDF2 slows every create_user().
        PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
        LOGGING=quiet_logging(),
    )


def class_label(subsuite):
    test = next(iter(subsuite))
    return f"{type(test).__module__}.{type(test).__qualname__}"


def durations_path():
    return cache_dir() / "test-durations.json"


class DefaultLanguageResultMixin:
    """Every test starts, and every test class sets up, in the default language
    (``LANGUAGE_CODE``), as in a fresh process.

    The active language is per thread, and a request of the test client leaves the language it
    chose active (``LocaleMiddleware`` activates it and nothing deactivates it): a request with
    ``Accept-Language: de`` would make the next test in the same worker run in German. Which
    test comes next depends on how the classes are spread over the workers, so a test that reads
    translated text in the default language would fail now and then in the full suite only.
    """

    def startTest(self, test):
        translation.deactivate()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        # The next class's setUpClass/setUpTestData runs before its first startTest.
        translation.deactivate()


class DefaultLanguageRemoteTestResult(DefaultLanguageResultMixin, RemoteTestResult):
    pass


class TimedRemoteTestRunner(RemoteTestRunner):
    """Note how long each test class took, for the next run's order."""

    resultclass = DefaultLanguageRemoteTestResult

    def run(self, test):
        # Running a suite empties it.
        label = class_label(test)
        started = time.monotonic()
        result = super().run(test)
        if _durations_log:
            line = f"{label}\t{time.monotonic() - started:.3f}\n"
            with open(_durations_log, "a") as log:
                log.write(line)
        return result


class TaflorParallelTestSuite(ParallelTestSuite):
    runner_class = TimedRemoteTestRunner

    def process_setup(media_root):
        """Isolate each worker process like the main process.

        Python 3.14 starts workers with forkserver, so they do not inherit the settings the
        runner overrode.

        Each worker gets its own MEDIA_ROOT below the runner's: the workers' test databases hand
        out the same primary keys, so tests that look at the files of ``table/<pk>/`` would
        otherwise see each other's.
        """
        global _durations_log
        # Runs before the worker's own django.setup(), which then is a no-op.
        django.setup()
        offline_registry()
        isolation_settings(tempfile.mkdtemp(dir=media_root)).enable()
        _durations_log = str(Path(media_root, "durations.tsv"))


class TaflorTestRunner(DiscoverRunner):
    """Isolate test runs from the developer's uploads and cache, and run them as fast as the
    machine allows.

    Uploads go to a throwaway MEDIA_ROOT, the cache is in-memory (with ``REDIS_URL`` Redis,
    under keys of each process: ``process_model_settings``), passwords use the fast MD5 hasher
    and expected 4xx responses are not logged.

    Test databases are clones of a migrated template and kept between runs
    (``taflor_server.testing.databases``), so ``--keepdb`` is always on. Runs on the same
    ``DATABASE_NAME`` wait for each other. Without ``--parallel`` the tests run in
    ``DEFAULT_PARALLEL`` processes (at most 12, one per CPU or ``CHECK_JOBS``), the slowest test
    classes first.
    """

    parallel_test_suite = TaflorParallelTestSuite

    def __init__(self, *args, parallel=0, **kwargs):
        if not parallel and not (kwargs.get("pdb") or kwargs.get("debug_mode")):
            parallel = DEFAULT_PARALLEL
        super().__init__(*args, parallel=parallel, **kwargs)
        self.keepdb = True
        self._exit = contextlib.ExitStack()

    def setup_test_environment(self, **kwargs):
        test_name = connections["default"].creation._get_test_db_name()
        self._exit.enter_context(one_run_per_database(test_name, self.log))
        super().setup_test_environment(**kwargs)
        offline_registry()
        self._media_root = tempfile.mkdtemp(prefix="taflor-test-media-")
        self._override = isolation_settings(self._media_root)
        self._override.enable()
        # django.setup() configured logging before the override.
        configure_logging(settings.LOGGING_CONFIG, settings.LOGGING)

    def get_resultclass(self):
        """The result class of a run in this process (without ``--parallel`` or with
        ``--parallel 1``), starting each test in the default language."""
        base = super().get_resultclass() or unittest.TextTestResult
        return type(base.__name__, (DefaultLanguageResultMixin, base), {})

    def setup_databases(self, **kwargs):
        # None when no test of the run uses a database.
        self._test_databases = None
        if "default" in kwargs.get("aliases", {"default"}):
            self._test_databases = TestDatabases(connections["default"], self.log)
            with self.time_keeper.timed("Preparing the test databases"):
                self._test_databases.prepare(self.parallel, self.verbosity)
        return super().setup_databases(**kwargs)

    def run_suite(self, suite, **kwargs):
        result = super().run_suite(suite, **kwargs)
        # An interrupted run may leave rows behind (a TransactionTestCase that did not get to
        # its flush): its databases are cloned again next time.
        self._suite_finished = not getattr(result, "shouldStop", False)
        return result

    def teardown_databases(self, old_config, **kwargs):
        super().teardown_databases(old_config, **kwargs)
        if self._test_databases and getattr(self, "_suite_finished", False):
            self._test_databases.finish(self.parallel)

    def build_suite(self, *args, **kwargs):
        suite = super().build_suite(*args, **kwargs)
        if isinstance(suite, ParallelTestSuite):
            suite.process_setup_args = (self._media_root,)
            if not (self.reverse or self.shuffle is not False):
                self._slowest_first(suite)
        return suite

    def _slowest_first(self, suite):
        """Start the slowest test classes first, so no worker ends alone with one."""
        try:
            known = json.loads(durations_path().read_text())
        except (OSError, ValueError):
            known = {}

        def expected(subsuite):
            label = class_label(subsuite)
            if label in known:
                return known[label]
            per_test = (
                SECONDS_PER_TEST
                if isinstance(next(iter(subsuite)), TestCase)
                else SECONDS_PER_TRANSACTION_TEST
            )
            return per_test * subsuite.countTestCases()

        suite.subsuites.sort(key=expected, reverse=True)

    def _save_durations(self):
        log = Path(self._media_root, "durations.tsv")
        if not log.exists():
            return
        path = durations_path()
        try:
            known = json.loads(path.read_text())
        except (OSError, ValueError):
            known = {}
        for line in log.read_text().splitlines():
            label, seconds = line.split("\t")
            known[label] = float(seconds)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Unique per process: runs on other DATABASE_NAMEs may save at the same time.
        partial = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        partial.write_text(json.dumps(known, indent=0, sort_keys=True))
        partial.replace(path)

    def teardown_test_environment(self, **kwargs):
        self._override.disable()
        self._save_durations()
        shutil.rmtree(self._media_root, ignore_errors=True)
        super().teardown_test_environment(**kwargs)
        self._exit.close()
