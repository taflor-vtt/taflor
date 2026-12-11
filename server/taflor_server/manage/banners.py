"""The banners at the top of every management screen (SPEC §10.7, §11.1), such as "restart
required". The core shows what the providers give. Its own is ``registry``, the blocked plugins
(``manage.plugins.notices``). A host registers a provider from its ``AppConfig.ready``::

    from taflor_server.manage import banners

    banners.register("restart", restart.banner)

A provider takes the request (its ``manage`` is the user's ``manage.access.Access``) and returns
a ``Banner`` or None. One that raises is logged and left out: a banner never breaks a screen.
"""

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Banner:
    """``title`` and ``text`` say what it is, ``items`` lists the details (the pending changes).
    ``action`` and ``action_label``: a form that posts to that URL with one button, or none.
    ``hidden`` adds hidden fields to it, ``{name: value}``. ``level`` is ``warning`` or
    ``info``. ``count_items``: the icon bar's status counts each item, one blocked install
    each (SPEC §10.12), not the banner once."""

    title: str
    text: str = ""
    items: list = field(default_factory=list)
    action: str = ""
    action_label: str = ""
    hidden: dict = field(default_factory=dict)
    level: str = "warning"
    count_items: bool = False


_providers = {}


def register(key, provider):
    """Add ``provider``, or replace the one under ``key``."""
    _providers[key] = provider


def unregister(key):
    _providers.pop(key, None)


def for_request(request):
    """The banners for ``request``, in the order of their keys."""
    found = []
    for key in sorted(_providers):
        try:
            banner = _providers[key](request)
        except Exception:  # noqa: BLE001 - a banner never breaks a screen
            logger.exception("The management banner %s failed", key)
            continue
        if banner is not None:
            found.append(banner)
    return found
