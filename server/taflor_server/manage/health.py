"""The dashboard's facts and the core's health checks (SPEC §11.1).

A check is a callable without arguments that returns a ``Check``: ``ok``, ``warn`` (works, but
needs a look) or ``fail``. The host decides which ones run (``DefaultHost.health_checks``): the
core offers the database, the migrations, the cache and the channel layer, the standalone host
its own (``standalone.checks``) and the channel layer.
"""

import logging
import uuid
from dataclasses import dataclass

import taflor_protocol
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.utils.translation import gettext_lazy as _

import taflor_server
from taflor_server import protocol

logger = logging.getLogger(__name__)

OK = "ok"
WARN = "warn"
FAIL = "fail"


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str
    hint: str = ""


def database():
    """The database answers."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError as error:
        return Check("database", FAIL, f"the database does not answer: {error}".strip())
    return Check("database", OK, connection.display_name)


def migrations():
    """Every migration is applied."""
    try:
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    except DatabaseError as error:
        return Check("migrations", FAIL, f"can't read the migrations: {error}".strip())
    if plan:
        return Check(
            "migrations",
            FAIL,
            f"{len(plan)} migrations are not applied",
            "Run the migrations (manage.py migrate, or taflor migrate).",
        )
    return Check("migrations", OK, "all applied")


def _backend(path):
    return path.rsplit(".", 1)[-1]


def cache_check():
    """The default cache keeps a value."""
    key = f"taflor:manage:check:{uuid.uuid4().hex}"
    try:
        cache.set(key, "ok", 10)
        answered = cache.get(key) == "ok"
        cache.delete(key)
    except Exception as error:  # the backends' own errors differ
        logger.warning("cache check: %s", error)
        answered = False
    backend = _backend(settings.CACHES["default"]["BACKEND"])
    if not answered:
        return Check(
            "cache", FAIL, f"{backend} does not answer", "Check the cache server."
        )
    return Check("cache", OK, backend)


def channel_layer():
    """The channel layer delivers a message, which the table's sockets need."""
    layer = get_channel_layer()
    if layer is None:
        return Check("channel_layer", FAIL, "no channel layer", "Set CHANNEL_LAYERS.")
    backend = type(layer).__name__
    try:
        channel = async_to_sync(layer.new_channel)()
        async_to_sync(layer.send)(channel, {"type": "taflor.check"})
        answered = async_to_sync(layer.receive)(channel) == {"type": "taflor.check"}
    except Exception as error:  # the layers' own errors differ
        logger.warning("channel layer check: %s", error)
        answered = False
    if not answered:
        return Check(
            "channel_layer",
            FAIL,
            f"{backend} delivers nothing",
            "Check the channel layer's server (Redis).",
        )
    return Check("channel_layer", OK, backend)


#: The core's checks, for a host that has none of its own.
CORE_CHECKS = (database, migrations, cache_check, channel_layer)


#: The checks' names as the dashboard shows them; a host's other checks show their own name.
TITLES = {
    "database": _("Database"),
    "migrations": _("Migrations"),
    "data_dir": _("Data directory"),
    "disk": _("Disk space"),
    "redis": _("Redis"),
    "cache": _("Cache"),
    "channel_layer": _("Channel layer"),
}
STATUS_LABELS = {OK: _("OK"), WARN: _("Needs a look"), FAIL: _("Fails")}
#: The fixed details of passing checks in words. The checks keep English details for the logs
#: and ``taflor check``; the pages show these. Other details (paths, versions) show as they are.
DETAILS = {
    "all applied": _("all applied"),
    "answers": _("answers"),
    "not used: one process, in-memory channel layer": _(
        "not used: one process, in-memory channel layer"
    ),
}


def detail_text(check):
    """``check``'s detail as the pages show it (``DETAILS``)."""
    return DETAILS.get(check.detail, check.detail)


def run(checks):
    """The results of ``checks``, in order. A check that raises fails with its error."""
    results = []
    for check in checks:
        try:
            results.append(check())
        except Exception as error:
            logger.exception("check %s raised", getattr(check, "__name__", check))
            results.append(
                Check(getattr(check, "__name__", "check"), FAIL, f"raised {error!r}")
            )
    return results


def versions():
    """Taflor's version, the plugin API's, the server API's and the socket protocol's."""
    from taflor_server import extensions

    return {
        "taflor": taflor_server.__version__,
        "api": taflor_protocol.API_VERSION,
        "server_api": extensions.API_VERSION,
        "protocol": protocol.PROTOCOL_VERSION,
    }


def process_model():
    """How the instance runs its sockets: in one process, or across processes through a
    shared channel layer."""
    backend = settings.CHANNEL_LAYERS.get("default", {}).get("BACKEND", "")
    shared = not backend.endswith("InMemoryChannelLayer")
    return {
        "channel_layer": _backend(backend) if backend else "",
        "cache": _backend(settings.CACHES["default"]["BACKEND"]),
        "shared": shared,
    }
