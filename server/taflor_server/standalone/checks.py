"""The standalone instance's checks: what ``/healthz`` answers (``health``), and what the setup
wizard and ``taflor doctor`` show with a hint each (SPEC §2.4, §2.6).

Each check returns a ``Check``: ``ok``, ``warn`` (works, but needs a look) or ``fail`` (the
instance can't work like this). ``detail`` and ``hint`` are for the operator and may name paths
and sizes, so ``/healthz`` sends only the names and states.
"""

import logging
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor

logger = logging.getLogger(__name__)

OK = "ok"
WARN = "warn"
FAIL = "fail"

#: Free space on the data volume below which uploads and backups fail: the instance is unhealthy.
MIN_FREE_BYTES = 256 * 1024**2
#: Free space below which the checks warn.
LOW_FREE_BYTES = 2 * 1024**3


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str
    hint: str = ""


def database():
    """PostgreSQL answers."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError as error:
        return Check(
            "database",
            FAIL,
            f"PostgreSQL does not answer: {error}".strip(),
            "Check DATABASE_HOST, DATABASE_NAME, DATABASE_USER and DATABASE_PASSWORD, and that "
            "the database server runs.",
        )
    major, minor = divmod(connection.pg_version, 10000)
    return Check("database", OK, f"PostgreSQL {major}.{minor}")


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
            "Run taflor migrate (the image runs it on every start).",
        )
    return Check("migrations", OK, "all applied")


def in_image():
    """Whether this runs in Taflor's container image, which sets ``TAFLOR_IMAGE``."""
    return os.environ.get("TAFLOR_IMAGE") == "1"


def make_data_dir():
    """Create the data directory (``TABLE_DATA_DIR``) if it doesn't exist yet, as ``taflor
    serve`` and ``taflor doctor`` do before they use it: readable for this user and its group
    only. A failure is left to ``data_dir``, which names it."""
    try:
        Path(settings.TABLE_DATA_DIR).mkdir(mode=0o750, parents=True, exist_ok=True)
    except OSError as error:
        logger.warning("Can't create the data directory: %s", error)


def _writable(path):
    """None if ``path`` is a directory this process can write to, else what is wrong."""
    path = Path(path)
    if not path.is_dir():
        return f"{path} is not a directory"
    try:
        with tempfile.NamedTemporaryFile(dir=path, prefix=".taflor-check-"):
            pass
    except OSError as error:
        return f"{path} is not writable: {error.strerror or error}"
    return None


def media_exposes_data():
    """Whether ``MEDIA_ROOT`` is the data directory or holds it. Everything below ``MEDIA_ROOT``
    is served to anyone with the URL (``standalone.media``), and the data directory keeps what
    must stay private: the setup token and the backups."""
    media = Path(settings.MEDIA_ROOT).resolve()
    data = Path(settings.TABLE_DATA_DIR).resolve()
    return data == media or media in data.parents


def data_dir():
    """The data directory (``TABLE_DATA_DIR``) and its uploads (``MEDIA_ROOT``) take files, and
    the uploads are a folder of their own inside it, not the data directory itself."""
    if media_exposes_data():
        return Check(
            "data_dir",
            FAIL,
            f"MEDIA_ROOT {settings.MEDIA_ROOT} holds the data directory "
            f"{settings.TABLE_DATA_DIR}, so the uploads would serve the setup token and backups",
            "Leave MEDIA_ROOT unset (it defaults to media/ in the data directory) or point it at "
            "a folder of its own.",
        )
    problems = [_writable(settings.TABLE_DATA_DIR)]
    # The uploads' directory is made by the first upload; until then the data directory counts.
    if Path(settings.MEDIA_ROOT).exists():
        problems.append(_writable(settings.MEDIA_ROOT))
    problems = [problem for problem in problems if problem]
    if problems:
        hint = (
            "Mount a volume at the data directory (/data in the image) that the user taflor "
            "(uid 10001) may write to."
            if in_image()
            else "Create the directory and give it to the user that runs Taflor, such as "
            "sudo install -d -m 750 -o taflor -g taflor /var/lib/taflor/data, and set "
            "TABLE_DATA_DIR to it."
        )
        return Check("data_dir", FAIL, "; ".join(problems), hint)
    return Check("data_dir", OK, str(settings.TABLE_DATA_DIR))


def disk():
    """Room on the data directory's volume."""
    # Before the directory exists, the volume it will be on.
    path = Path(settings.TABLE_DATA_DIR)
    while not path.exists() and path.parent != path:
        path = path.parent
    try:
        free = shutil.disk_usage(path).free
    except OSError as error:
        return Check(
            "disk", FAIL, f"can't read the free space: {error.strerror or error}"
        )
    detail = f"{free / 1024**3:.1f} GB free"
    hint = "Free space on the data volume, or move old backups away."
    if free < MIN_FREE_BYTES:
        return Check("disk", FAIL, detail, hint)
    if free < LOW_FREE_BYTES:
        return Check("disk", WARN, detail, hint)
    return Check("disk", OK, detail)


def redis():
    """With ``REDIS_URL``, the cache answers (the channel layer uses the same server)."""
    if not getattr(settings, "REDIS_URL", ""):
        return Check("redis", OK, "not used: one process, in-memory channel layer")
    key = "taflor:check"
    try:
        cache.set(key, "ok", 10)
        answered = cache.get(key) == "ok"
    except Exception as error:  # the client's own errors, which differ by version
        answered = False
        logger.warning("Redis check: %s", error)
    if not answered:
        return Check(
            "redis",
            FAIL,
            "Redis does not answer",
            "Check REDIS_URL and the Redis server.",
        )
    return Check("redis", OK, "answers")


#: What ``/healthz`` asks, on every call: cheap enough for a probe every few seconds.
HEALTH = (database, data_dir, disk, redis)
#: What the setup wizard and ``taflor doctor`` show.
ALL = (database, migrations, data_dir, disk, redis)


def run(checks=ALL):
    """The results of ``checks``, in order. A check that raises fails with the error."""
    results = []
    for check in checks:
        try:
            results.append(check())
        except Exception as error:
            logger.exception("check %s raised", check.__name__)
            results.append(Check(check.__name__, FAIL, f"the check raised {error!r}"))
    return results


def healthy(results):
    """Whether nothing in ``results`` failed (a warning is still healthy)."""
    return all(result.status != FAIL for result in results)
