"""The install policy: the ``[plugins]`` and ``[security]`` keys of SPEC §10.10.

One setting holds it, ``TABLE_PLUGINS``, in ``taflor.toml``'s shape: a dict with the tables
``plugins`` and ``security``, or the dotted path of a callable without arguments that returns
one. A preconfigured host sets the dict. The standalone settings name a callable, which reads
env, ``taflor.toml`` and the database (M2-4), so ``policy()`` calls it on every use, never at
import.

Keys left out keep the package default, ``DEFAULTS``. It allows bundled plugins only: a host
that configures nothing (PhaseSix after its upgrade) installs nothing, and never a module (T3)
plugin (RK-4). The standalone settings opt into ``STANDALONE_DEFAULTS``, §10.10's defaults for
standalone, and the ``hosted`` preset keeps ``HOSTED_DEFAULTS``.

An unknown table or key and a value of the wrong type raise ``ImproperlyConfigured``: at
start through the system check ``taflor_server.E003`` for a dict, on use for a callable's
result.
"""

import re
from dataclasses import dataclass, field

from django.conf import settings
from django.core import checks
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string

#: The trust tiers (§10.4) by their policy word: T0 content, T1 skin, T2 iframe, T3 module.
TIER_CONTENT = "content"
TIER_SKIN = "skin"
TIER_IFRAME = "iframe"
TIER_MODULE = "module"
TIERS = (TIER_CONTENT, TIER_SKIN, TIER_IFRAME, TIER_MODULE)
#: What a game's GM may install into their game at most (§10.5).
GM_TIERS = (TIER_CONTENT, TIER_SKIN)

#: The sources (§10.1) by their policy word, as ``PluginRecord.source["type"]`` names them.
#: The dev link isn't one: it is for DEBUG only and never part of a policy.
SOURCES = ("bundled", "folder", "zip", "github", "manifest_url", "catalog")

#: The registry's signed index (§10.12), the one catalogue of the defaults.
OFFICIAL_CATALOG = "https://taflor.org/registry/index.json"

#: §10.10's defaults for standalone. ``catalogs`` lists the official registry, which the
#: operator can remove (§10.12).
STANDALONE_DEFAULTS = {
    "plugins": {
        "sources": list(SOURCES),
        "catalogs": [OFFICIAL_CATALOG],
        "allow_tiers": list(TIERS),
        "gm_may_install": [TIER_CONTENT],
        "max_archive_mb": 50,
        # What each game's own installs may take together (§10.5).
        "game_quota_mb": 100,
        "preinstalled": [],
        "required": [],
        "locked": [],
        "plugin_csp": "allow",
        "frames_origin": "",
        "github_token": "",
    },
    "security": {"safe_mode": False},
}

#: The ``hosted`` preset's defaults (§10.10): catalogue installs only, no module plugins and no
#: plugin CSP origins.
HOSTED_DEFAULTS = {
    "plugins": {
        **STANDALONE_DEFAULTS["plugins"],
        "sources": ["bundled", "catalog"],
        "allow_tiers": [TIER_CONTENT, TIER_SKIN, TIER_IFRAME],
        "plugin_csp": "deny",
    },
    "security": {**STANDALONE_DEFAULTS["security"]},
}

#: The package default, for a host that configures nothing: bundled plugins only, so nothing
#: can be installed, GMs included, and never a module plugin (RK-4).
DEFAULTS = {
    "plugins": {
        **STANDALONE_DEFAULTS["plugins"],
        "sources": ["bundled"],
        "allow_tiers": [TIER_CONTENT, TIER_SKIN, TIER_IFRAME],
        "gm_may_install": [],
    },
    "security": {**STANDALONE_DEFAULTS["security"]},
}

PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
# "id@range" (§10.10 ``preinstalled``): the range is checked where it is resolved.
PREINSTALLED_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}@\S+$")
ORIGIN_RE = re.compile(r"^https://[^/?#\s]+$")
URL_RE = re.compile(r"^https://\S+$")


def _texts(choices=None, pattern=None, what="texts"):
    def check(name, value):
        if not isinstance(value, (list, tuple)) or not all(
            isinstance(item, str) for item in value
        ):
            return f"{name} must be a list of texts."
        for item in value:
            if choices is not None and item not in choices:
                return f"{name} takes {', '.join(choices)}, not {item!r}."
            if pattern is not None and not pattern.match(item):
                return f"{name} takes {what}, not {item!r}."
        return None

    return check


def _text(choices=None, pattern=None, what="a text"):
    def check(name, value):
        if not isinstance(value, str):
            return f"{name} must be a text."
        if choices is not None and value not in choices:
            return f"{name} is {' or '.join(choices)}, not {value!r}."
        if pattern is not None and value and not pattern.match(value):
            return f"{name} must be {what}, not {value!r}."
        return None

    return check


def _whole_number(name, value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return f"{name} must be a whole number of 1 or more."
    return None


def _flag(name, value):
    if not isinstance(value, bool):
        return f"{name} must be true or false."
    return None


#: Every key by table, with its check: an error text or None.
KEYS = {
    "plugins": {
        "sources": _texts(choices=SOURCES),
        "catalogs": _texts(pattern=URL_RE, what="https URLs"),
        "allow_tiers": _texts(choices=TIERS),
        "gm_may_install": _texts(choices=GM_TIERS),
        "max_archive_mb": _whole_number,
        "game_quota_mb": _whole_number,
        "preinstalled": _texts(pattern=PREINSTALLED_RE, what='"id@range" texts'),
        "required": _texts(pattern=PLUGIN_ID_RE, what="plugin ids"),
        "locked": _texts(pattern=PLUGIN_ID_RE, what="plugin ids"),
        "plugin_csp": _text(choices=("allow", "deny")),
        "frames_origin": _text(
            pattern=ORIGIN_RE,
            what='an https origin such as "https://frames.example.net"',
        ),
        "github_token": _text(),
    },
    "security": {"safe_mode": _flag},
}


@dataclass(frozen=True)
class Policy:
    """The checked policy. Lists are tuples. ``github_token`` stays out of ``repr``."""

    sources: tuple
    catalogs: tuple
    allow_tiers: tuple
    gm_may_install: tuple
    max_archive_mb: int
    game_quota_mb: int
    preinstalled: tuple
    required: tuple
    locked: tuple
    plugin_csp: str
    frames_origin: str
    github_token: str = field(repr=False)
    safe_mode: bool

    def allows_source(self, source_type):
        return source_type in self.sources

    def allows_tier(self, tier):
        return tier in self.allow_tiers


def problems(value):
    """What is wrong with a ``TABLE_PLUGINS`` dict: one text per problem, empty when it is
    right."""
    if not isinstance(value, dict):
        return ["TABLE_PLUGINS must be a dict or the dotted path of a callable."]
    found = []
    for table, keys in value.items():
        if table not in KEYS:
            found.append(
                f"TABLE_PLUGINS has no table {table!r}: it takes plugins and security."
            )
            continue
        if not isinstance(keys, dict):
            found.append(f"TABLE_PLUGINS[{table!r}] must be a dict.")
            continue
        for key, item in keys.items():
            check = KEYS[table].get(key)
            if check is None:
                found.append(f"TABLE_PLUGINS[{table!r}] has no key {key!r}.")
                continue
            problem = check(f"{table}.{key}", item)
            if problem:
                found.append(problem)
    return found


def _configured():
    value = getattr(settings, "TABLE_PLUGINS", None)
    if value is None:
        return {}
    if isinstance(value, str):
        try:
            found = import_string(value)
        except ImportError as error:
            raise ImproperlyConfigured(
                f"TABLE_PLUGINS doesn't import: {error}"
            ) from error
        return found()
    return value


def policy():
    """The install policy now: ``TABLE_PLUGINS`` over ``DEFAULTS``. ``ImproperlyConfigured``
    for an unknown table or key and a wrong type."""
    configured = _configured()
    found = problems(configured)
    if found:
        raise ImproperlyConfigured(" ".join(found))
    values = {}
    for table, defaults in DEFAULTS.items():
        for key, default in defaults.items():
            value = configured.get(table, {}).get(key, default)
            values[key] = tuple(value) if isinstance(value, (list, tuple)) else value
    return Policy(**values)


def standalone_policy():
    """§10.10's standalone defaults, what the standalone settings name until the operator file
    (``taflor.toml``) backs them."""
    return STANDALONE_DEFAULTS


def is_instance_admin(user):
    """Whether ``user`` has the instance role ``admin`` (§4.3): a Django superuser, or the
    permission ``table.manage_instance``. Inactive and anonymous users never have it."""
    if user is None or not user.is_authenticated or not user.is_active:
        return False
    return user.is_superuser or user.has_perm("table.manage_instance")


@checks.register()
def check_policy(app_configs=None, **kwargs):
    """``taflor_server.E003``: a ``TABLE_PLUGINS`` dict with an unknown key or a wrong type, or
    a dotted path that doesn't import. A callable isn't called here: it may read the database,
    which isn't there for every command."""
    value = getattr(settings, "TABLE_PLUGINS", None)
    if value is None:
        return []
    if isinstance(value, str):
        try:
            found = import_string(value)
        except ImportError as error:
            return [
                checks.Error(
                    f"TABLE_PLUGINS doesn't import: {error}", id="taflor_server.E003"
                )
            ]
        if not callable(found):
            return [
                checks.Error(
                    f"TABLE_PLUGINS names {value}, which is no callable.",
                    id="taflor_server.E003",
                )
            ]
        return []
    return [
        checks.Error(problem, id="taflor_server.E003") for problem in problems(value)
    ]
