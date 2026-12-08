"""The instance's time zone (``instance.time_zone``, set in the setup wizard, by env or in
``taflor.toml``), active for every request: times on the pages (an invite's end, the audit
log) are shown in it, in the format of the page's language. ``TIME_ZONE`` stays UTC, so the
database and the logs keep UTC.

The setting is read at most every ``CACHE_SECONDS`` per process, since it changes only in
the wizard (which calls ``forget``) or with a restart. An unknown zone falls back to UTC with
a warning in the log.
"""

import logging
import time
import zoneinfo

from django.conf import settings
from django.utils import timezone

from taflor_server.standalone.models import instance_setting

logger = logging.getLogger(__name__)

KEY = "instance.time_zone"
CACHE_SECONDS = 60

_cached = None
_cached_until = 0.0


def instance_time_zone():
    """The instance's time zone, a ``ZoneInfo``: ``instance.time_zone``, else ``TIME_ZONE``."""
    global _cached, _cached_until
    if _cached is not None and time.monotonic() < _cached_until:
        return _cached
    name = instance_setting(KEY) or settings.TIME_ZONE
    try:
        zone = zoneinfo.ZoneInfo(str(name))
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        logger.warning("the instance's time zone %r is unknown: UTC is used", name)
        zone = zoneinfo.ZoneInfo("UTC")
    _cached, _cached_until = zone, time.monotonic() + CACHE_SECONDS
    return zone


def forget():
    """Drop the cached zone, after the wizard stored another one."""
    global _cached, _cached_until
    _cached, _cached_until = None, 0.0


class TimeZoneMiddleware:
    """Activate the instance's time zone for the request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        timezone.activate(instance_time_zone())
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()
