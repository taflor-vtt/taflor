"""Settings of the test runs: the standalone settings with what tests need.

``manage.py test`` uses them unless ``DJANGO_SETTINGS_MODULE`` or ``--settings`` names others.
"""

import atexit
import importlib.util
import os
import shutil
import tempfile
from pathlib import Path

# The standalone settings refuse to start without a SECRET_KEY unless DEBUG; tests run without
# DEBUG, as production does.
os.environ.setdefault("SECRET_KEY", "taflor-tests-only")
# The extensions an instance in this checkout installed stay out of the tests.
os.environ.setdefault("TAFLOR_EXTENSIONS_SKIP", "1")

from taflor_server.standalone.settings import *

DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]

# A data directory of the test run's own, so nothing a test writes there (the safe-mode marker
# of the server extensions, ext_install.lockfile) lands in the checkout's .data.
TABLE_DATA_DIR = Path(tempfile.mkdtemp(prefix="taflor-tests-data-"))
atexit.register(shutil.rmtree, TABLE_DATA_DIR, ignore_errors=True)

# Tests run against ``FakeHost`` (SPEC §13.3): seats, capabilities and token
# sources in memory, filled by ``testing.fixtures.make_table``.
TABLE_HOST = "taflor_server.testing.fakehost.FakeHost"
# Without the standalone's host plugins, so the core's tests see the plugins a preconfigured host
# sees. The characters app's tests switch them on with ``override_settings``.
TABLE_HOST_PLUGIN_DIRS = []

# Tests run on an instance that is set up: the setup tests switch the wizard's middleware on
# with ``override_settings``.
SETUP_MIDDLEWARE = "taflor_server.standalone.setup.middleware.SetupMiddleware"
MIDDLEWARE = [entry for entry in MIDDLEWARE if entry != SETUP_MIDDLEWARE]  # noqa: F405

# The plugins run their source modules, whether or not the checkout has bundles; the bundle
# tests switch them on with fixtures.
TAFLOR_PLUGIN_BUNDLES = "off"

# The standalone's ASGI module warms the installed plugins in a thread at import (standalone.asgi).
# A test that imports it would query the database from there, outside its transaction.
TAFLOR_WARM_PLUGINS = False

# The stand-in host (SPEC §12.1): a game platform's models and ``StandInHost`` for the
# host-specific tests, which switch to it with ``override_settings(TABLE_HOST=...)``. Only
# the test settings install it, and only from the repository: the wheel and the sdist leave
# it out.
if importlib.util.find_spec("taflor_server.testing.standin") is not None:
    INSTALLED_APPS = [*INSTALLED_APPS, "taflor_server.testing.standin"]  # noqa: F405
# A server extension (SPEC §9) for the loader's tests, from the repository only too.
if importlib.util.find_spec("taflor_server.testing.extension") is not None:
    INSTALLED_APPS = [*INSTALLED_APPS, "taflor_server.testing.extension"]

# No test reads the official registry from taflor.org: without a trusted key the instance fetches
# nothing (installs.signing.NoTrustedKeys). The registry's tests trust their fixture keys with
# ``override_settings(TABLE_REGISTRY_KEYS=...)``, and ``None`` there means the shipped keys.
TABLE_REGISTRY_KEYS = []
