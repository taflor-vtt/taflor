"""The server extensions of this process (SPEC §9): the installed Django apps whose
``AppConfig`` carries a ``table_extension`` descriptor (§9.2).

``load()`` reads and checks every descriptor once, at startup (``TableConfig.ready``):

- the descriptor's fields (``manifests.check_extension_descriptor``, the JSON Schema
  ``extension/v1.json``), its id unique among the extensions and the bundled plugins (one
  namespace, §3.6): otherwise the extension is ``failed``
- ``api``, a PEP 440 range, against ``API_VERSION`` (the server API's version, exported by
  ``api``), and ``protocol`` against ``PROTOCOL_VERSION``: otherwise it is ``incompatible``

An extension that isn't ``active`` is not activated: its URLs aren't mounted and the tables
don't list it. Django has imported the app and run its ``ready`` all the same, since it is in
``INSTALLED_APPS``. The process keeps running, and the dashboard says why (§11.1). The
``urls`` of an active extension are mounted at ``x/<id>/`` of the core's URLs
(``url_patterns``). A URL module that fails to import makes the extension ``failed`` too.

What an active extension registers in the registries of §9.3 is ``registry``'s. ``enabled(lock)``
gives ``state.extensions`` (§6.4): the active extensions a game's tables have,
``{id: version}``. One whose descriptor names a ``plugin`` is enabled exactly when that plugin
is in the game's lock. One without is enabled for every game (§6.6).
"""

import logging
import re
from dataclasses import dataclass, field

from django.core.signals import setting_changed
from django.dispatch import receiver

#: The version of the server API (``taflor_server.api``, SPEC §9.4), semver. Extensions name
#: the versions they work with as a PEP 440 range in their descriptor's ``api`` (§9.2). It is
#: not the client plugin API's ``API_VERSION`` of ``@taflor/protocol``.
API_VERSION = "1.2.0"

#: ``Extension.status``, as ``ExtensionRecord.status`` names them (§10.2).
ACTIVE = "active"
INCOMPATIBLE = "incompatible"
FAILED = "failed"

#: The mount point of an extension's ``urls`` under the core's URLs (§9.2).
URL_PREFIX = "x/"

logger = logging.getLogger(__name__)


@dataclass
class Extension:
    """One server extension of this process."""

    #: The descriptor's ``id``, or the app's label when the descriptor has none.
    id: str
    #: The descriptor's ``version`` ("" without one).
    version: str
    #: The Django app's label and name.
    app_label: str
    app_name: str
    descriptor: dict
    status: str = ACTIVE
    #: Why it isn't active, one line per problem.
    reasons: list = field(default_factory=list)

    @property
    def active(self):
        return self.status == ACTIVE

    @property
    def plugin(self):
        """The plugin it belongs to, or None for an instance-wide extension."""
        return self.descriptor.get("plugin")

    def fail(self, status, reason):
        """Not active, for ``reason``. ``failed`` wins over ``incompatible``."""
        if self.status != FAILED:
            self.status = status
        self.reasons.append(reason)

    def as_dict(self):
        return {
            "id": self.id,
            "version": self.version,
            "app": self.app_name,
            "plugin": self.plugin,
            "status": self.status,
            "reasons": list(self.reasons),
        }


# -- PEP 440 ranges -----------------------------------------------------------------------------

_CLAUSE = re.compile(r"^(~=|==|!=|<=|>=|<|>)\s*(\d+(?:\.\d+)*)(\.\*)?$")


def _release(text):
    return tuple(int(part) for part in text.split("."))


def _padded(a, b):
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)), b + (0,) * (width - len(b))


def _matches(version, op, target, wildcard):
    if wildcard:
        if op not in ("==", "!="):
            raise ValueError
        prefix = version[: len(target)] + (0,) * max(0, len(target) - len(version))
        return (prefix == target) == (op == "==")
    if op == "~=":
        if len(target) < 2:
            raise ValueError
        low, here = _padded(target, version)
        prefix = target[:-1]
        return here >= low and version[: len(prefix)] == prefix
    here, there = _padded(version, target)
    return {
        "==": here == there,
        "!=": here != there,
        "<=": here <= there,
        ">=": here >= there,
        "<": here < there,
        ">": here > there,
    }[op]


def satisfies(version, spec):
    """Whether the release ``version`` ("1.0.0") lies in the PEP 440 range ``spec``
    (">=1.0,<2"): comma-separated clauses with ``~= == != <= >= < >`` and release numbers,
    ``==``/``!=`` also with ``.*``. ``ValueError`` for a range outside that subset (pre-releases,
    local versions, ``===``)."""
    release = _release(version)
    clauses = [clause.strip() for clause in spec.split(",")]
    if not clauses or not all(clauses):
        raise ValueError(spec)
    result = True
    for clause in clauses:
        found = _CLAUSE.fullmatch(clause)
        if found is None:
            raise ValueError(spec)
        op, target, wildcard = found.groups()
        try:
            ok = _matches(release, op, _release(target), bool(wildcard))
        except ValueError:
            raise ValueError(spec) from None
        result = result and ok
    return result


# -- reading and checking -----------------------------------------------------------------------


def check(app_config, taken=()):
    """The ``Extension`` of ``app_config`` with its status, or None for an app without
    ``table_extension``. ``taken``: the ids that are already used (bundled plugins and the
    extensions checked before it)."""
    from taflor_server import manifests, protocol

    descriptor = getattr(app_config, "table_extension", None)
    if descriptor is None:
        return None
    if not isinstance(descriptor, dict):
        extension = Extension(
            id=app_config.label,
            version="",
            app_label=app_config.label,
            app_name=app_config.name,
            descriptor={},
        )
        extension.fail(FAILED, "table_extension isn't a dict")
        return extension
    extension = Extension(
        id=descriptor.get("id") if isinstance(descriptor.get("id"), str) else "",
        version=descriptor.get("version")
        if isinstance(descriptor.get("version"), str)
        else "",
        app_label=app_config.label,
        app_name=app_config.name,
        descriptor=descriptor,
    )
    errors = manifests.check_extension_descriptor(descriptor)
    for error in errors:
        extension.fail(FAILED, error)
    if not extension.id:
        extension.id = app_config.label
    if errors:
        return extension
    if extension.id in taken:
        extension.fail(
            FAILED,
            f"the id {extension.id!r} is taken by a bundled plugin or another extension",
        )
    try:
        fits = satisfies(API_VERSION, descriptor["api"])
    except ValueError:
        extension.fail(
            FAILED, f"api {descriptor['api']!r} is no PEP 440 range Taflor reads"
        )
    else:
        if not fits:
            extension.fail(
                INCOMPATIBLE,
                f"needs the server API {descriptor['api']}, this server has {API_VERSION}",
            )
    if protocol.PROTOCOL_VERSION not in descriptor["protocol"]:
        extension.fail(
            INCOMPATIBLE,
            f"works with the table protocol {descriptor['protocol']}, this server speaks "
            f"{protocol.PROTOCOL_VERSION}",
        )
    return extension


_extensions = None
#: ``{extension id: [reason]}``: the failures after the check (``fail_later``), which a new
#: ``load()`` keeps.
_later_failures = {}


def load(app_configs=None):
    """Check every extension of ``app_configs`` (default: Django's apps) and keep the result.
    Returns the extensions in ``INSTALLED_APPS`` order. Logs each one that isn't active."""
    global _extensions
    from django.apps import apps

    from taflor_server import bundled

    taken = set(bundled.plugin_ids())
    found = []
    for app_config in apps.get_app_configs() if app_configs is None else app_configs:
        try:
            extension = check(app_config, taken)
        # An app's descriptor is third-party code too (a property may raise), and one broken
        # extension must not stop the start.
        except Exception as error:  # noqa: BLE001
            logger.exception(
                "The server extension of %s can't be checked", app_config.name
            )
            extension = Extension(
                id=app_config.label,
                version="",
                app_label=app_config.label,
                app_name=app_config.name,
                descriptor={},
            )
            extension.fail(FAILED, f"its descriptor can't be checked: {error!r}")
        if extension is None:
            continue
        for reason in _later_failures.get(extension.id, ()):
            extension.fail(FAILED, reason)
        taken.add(extension.id)
        found.append(extension)
        if not extension.active:
            logger.warning(
                "The server extension %s (%s) is %s: %s",
                extension.id,
                extension.app_name,
                extension.status,
                "; ".join(extension.reasons),
            )
    _extensions = found
    return found


def fail_later(extension, reason):
    """``extension`` fails after its check passed: a registry refused what it registered, or
    its URLs can't be mounted. The failure outlives a new ``load()``, since its entries are
    gone (``registry.drop``)."""
    extension.fail(FAILED, reason)
    _later_failures.setdefault(extension.id, []).append(reason)


def all_extensions():
    """Every extension of this process with its status, in ``INSTALLED_APPS`` order."""
    if _extensions is None:
        load()
    return list(_extensions)


def active():
    """The active extensions."""
    return [extension for extension in all_extensions() if extension.active]


def get(extension_id):
    """The active extension ``extension_id``, or None."""
    return next((ext for ext in active() if ext.id == extension_id), None)


def _enabled(lock):
    from taflor_server import bundled

    plugins = set(bundled.plugin_ids() if lock is None else lock.ids())
    return [ext for ext in active() if ext.plugin is None or ext.plugin in plugins]


def enabled(lock):
    """``state.extensions`` (§6.4) for a game with the plugin lock ``lock``: ``{id: version}``
    of the active extensions its tables have."""
    return {extension.id: extension.version for extension in _enabled(lock)}


def enabled_for_table(table):
    """``enabled_ids`` for ``table``'s game: with the current lock when it is that game's
    (a socket's, set per message), else with the game's lock, resolved here."""
    from taflor_server import locks

    lock = locks.current()
    if lock is None or lock.game_pk != table.game_id:
        lock = locks.resolve(table.game)
    return enabled_ids(lock)


def enabled_ids(lock):
    """The ids of the active extensions a game with the plugin lock ``lock`` has, as a set.
    ``lock`` None stands for the bundled plugins, as ``locks.current()`` without a game."""
    return frozenset(extension.id for extension in _enabled(lock))


def url_patterns():
    """The URL patterns of the active extensions' ``urls``, each at ``x/<id>/``. An extension
    whose module fails to import, or has no ``urlpatterns`` Django can read, is marked
    ``failed`` and left out, since Django's URL check would otherwise stop ``migrate`` and the
    start."""
    from django.urls import include, path

    patterns = []
    for extension in active():
        module = extension.descriptor.get("urls")
        if not module:
            continue
        try:
            mounted = path(f"{URL_PREFIX}{extension.id}/", include(module))
            # Reading them raises ImproperlyConfigured when the module has no patterns,
            # such as a package named instead of its urls module.
            list(mounted.url_patterns)
        # Any error of a third party's module, so the others still load.
        except Exception as error:  # noqa: BLE001
            fail_later(extension, f"its urls {module!r} can't be mounted: {error!r}")
            logger.exception(
                "The server extension %s's urls can't be mounted", extension.id
            )
            from taflor_server import registry

            registry.drop(extension.id)
            continue
        patterns.append(mounted)
    return patterns


@receiver(setting_changed)
def _forget(*, setting, **kwargs):
    global _extensions
    if setting == "INSTALLED_APPS":
        _extensions = None
