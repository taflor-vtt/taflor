"""The recent plugin errors for the dashboard (SPEC §6.6, §11.1).

The table's socket takes ``plugin.error`` reports (an error a plugin's guard caught in the
browser) and hands each to ``record``. The store keeps the newest ``KEEP`` in the cache for
``KEEP_SECONDS``: with Redis every process shares it, without Redis there is one process anyway.
It is a diagnosis aid, not a log. The server log keeps every report the socket takes.
"""

import time

from django.core.cache import cache

KEY = "taflor:manage:plugin-errors"
#: The most reports the store keeps, and for how long.
KEEP = 50
KEEP_SECONDS = 7 * 24 * 60 * 60
#: How much of a report's message it keeps.
MAX_MESSAGE = 300


def record(table_id, report):
    """Keep ``report`` (a ``plugin.error`` message the socket checked against its schema) from
    the table ``table_id``, the newest first. Never raises: a broken cache loses the report."""
    count = report.get("count", 1)
    entry = {
        "at": time.time(),
        "table_id": table_id,
        "plugin": str(report.get("plugin", ""))[:100],
        "version": str(report.get("version", ""))[:50],
        "where": str(report.get("where", ""))[:100],
        "message": str(report.get("message", ""))[:MAX_MESSAGE],
        "count": count if isinstance(count, int) and count > 0 else 1,
    }
    try:
        entries = cache.get(KEY) or []
        cache.set(KEY, [entry, *entries][:KEEP], KEEP_SECONDS)
    except Exception:  # the cache's own errors differ; the log has the report anyway
        pass


def recent():
    """The kept reports, the newest first."""
    try:
        return list(cache.get(KEY) or [])
    except Exception:
        return []


def clear():
    cache.delete(KEY)
