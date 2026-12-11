"""The instance's status in short, for an instance admin: what needs a look, from the
dashboard's health checks and the management banners (``banners``, such as "restart required").
The design system's icon bar counts it and the standalone cockpit lists it. A banner of blocked
installs (``Banner.count_items``) counts each of them (SPEC §10.12).

The health checks are kept in the cache for ``CHECKS_SECONDS``: a page shows the count without
running them each time. The dashboard runs them fresh.
"""

from dataclasses import dataclass, field

from django.core.cache import cache
from django.urls import NoReverseMatch, reverse

from taflor_server.host import get_host
from taflor_server.manage import banners, health
from taflor_server.manage.access import access_of

CHECKS_KEY = "taflor:manage:status-checks"
CHECKS_SECONDS = 60


@dataclass
class Item:
    """One thing that needs a look: ``level`` is ``fail``, ``warn`` or ``info``."""

    level: str
    title: str
    text: str = ""


@dataclass
class Status:
    items: list = field(default_factory=list)
    url: str = ""

    @property
    def count(self):
        """What needs the admin: everything but a note."""
        return sum(1 for item in self.items if item.level != "info")

    @property
    def level(self):
        levels = {item.level for item in self.items}
        return next(
            (level for level in ("fail", "warn", "info") if level in levels), "ok"
        )


def checks():
    """``[(name, status, detail)]`` of the health checks, from the cache when it has them."""
    found = cache.get(CHECKS_KEY)
    if found is None:
        found = [
            (check.name, check.status, check.detail)
            for check in health.run(get_host().health_checks())
        ]
        cache.set(CHECKS_KEY, found, CHECKS_SECONDS)
    return found


def for_request(request):
    """The ``Status`` for the request's user, or None unless they are an instance admin or
    where the host doesn't mount the management UI."""
    access = getattr(request, "manage", None) or access_of(request.user)
    if not access.is_admin:
        return None
    try:
        url = reverse("manage:dashboard")
    except NoReverseMatch:
        return None
    # The banner providers read the user's access from ``request.manage``, as on a screen.
    request.manage = access
    items = []
    for banner in banners.for_request(request):
        level = "info" if banner.level == "info" else "warn"
        if banner.count_items and banner.items:
            # One per blocked install, so the count is theirs (SPEC §10.12).
            items.extend(Item(level, banner.title, str(line)) for line in banner.items)
        else:
            items.append(Item(level, banner.title, banner.text))
    for name, status, detail in checks():
        if status != health.OK:
            items.append(
                Item(
                    "fail" if status == health.FAIL else "warn",
                    str(health.TITLES.get(name, name)),
                    detail,
                )
            )
    return Status(items=items, url=url)
