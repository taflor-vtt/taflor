"""Game plugin locks (SPEC §7.4, §10.5, §10.6): which plugins a game's tables
load, at which versions, in which order.

A game stores only what differs from the default, in
``Game.settings["plugins"]``: ``{"off": [bundled ids], "pins": {installed
id: version}}``. A missing key is the empty value. The lock is resolved from
the bundled plugins and that value whenever it is read, so every game follows
one rule, old or new, standalone or a host's, without a data migration:

- a bundled plugin is on unless the game lists it in ``off`` (a ``required``
  one stays on even then), at the package's version. A plugin a release adds
  is on everywhere, one it removes drops out, a stale id in ``off`` is
  ignored and left out at the next write;
- an installed plugin is on at the version the game pins. Installing a new
  version changes no game (§10.6); a pin moves only through ``pin``
  (update, rollback) or ``update_all_games``.

``resolve(game)`` reads the lock. A game that stores nothing gets the
bundled lock as it always did, without a query (``bundled.lock()``). An
installed plugin that no longer fits is dropped at read time, with the
plugins that require it, and the page and the state still load: a missing
record, a tier the policy no longer allows, an ``api`` or ``protocol`` range
this server misses, a ``requires`` range a bumped or removed bundled plugin
broke, a conflict, a cycle, or files that fail ``staging.verify``. The pins
aren't written, so a fix brings the plugin back. ``Lock.drops`` says what
was dropped and why (the games screen, M2-11), and each drop is logged once
per process (the dashboard's plugin errors, M2-7). A version the official
index switched off as malware (``PluginRecord.switched_off``, §10.12) is
dropped the same way, with its pin kept. Safe mode
(``security.safe_mode`` or ``TABLE_SAFE_MODE``) drops every installed plugin
from every lock it serves, without writing anything (§10.11).

The writes (``enable``, ``disable``, ``pin``, ``disable_everywhere``,
``update_all_games``) check the change first (§7.4 step 1) and refuse it with
``LockRefused`` when it would drop a plugin that wasn't dropped before. They
write under ``select_for_update`` on the game's row and change only the
``plugins`` key of ``Game.settings``, so a concurrent change of another key
(``manual_rolls``) survives. They check no actor and write no audit row:
``installs.services`` does that around them. The policy's ``allow_tiers``
applies to installed plugins only, never to bundled ones, which a host ships
in its image (PhaseSix's code plugins among them).

Installed files are immutable, so what the page needs of an installed
version (its entry's integrity, its import map part, its preloads) is read
once per process (``installed_assets``), with ``staging.verify`` at that
time. ``taflor plugin verify`` checks the files again on demand.
"""

import contextlib
import contextvars
import functools
import hashlib
import heapq
import json
import logging
import os
import posixpath
import threading
import time
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import taflor_protocol
from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.db.models import Q
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext as _

from taflor_server import bundled, manifests, plugin_kinds, plugin_messages, protocol
from taflor_server.installs import semver, sources, staging, validate
from taflor_server.installs.policy import policy
from taflor_server.installs.storage import plugins_root, plugins_storage
from taflor_server.models import Game, PluginRecord

logger = logging.getLogger(__name__)

#: The key of ``Game.settings`` a lock is stored under, and its two parts.
SETTINGS_KEY = "plugins"
OFF = "off"
PINS = "pins"

#: Lock entries of installed plugins name their scope (§10.5); bundled ones don't.
SCOPE_INSTANCE = "instance"
SCOPE_GAME = "game"

#: Why a change is refused or a plugin dropped (``LockRefused.code``, ``Drop.code``).
CYCLE = "cycle"
MISSING = "missing"
CONFLICT = "conflict"
RANGE = "range"
TIER = "tier"
REQUIRED = "required"
UNKNOWN = "unknown"
NEEDED = "needed"
FILES = "files"
SAFE_MODE = "safe-mode"
BLOCKED = "blocked"


class LockRefused(Exception):
    """A lock change that doesn't resolve (§7.4 step 1). ``code`` says which
    rule refused it (``CYCLE``, ``MISSING``, ``CONFLICT``, ``RANGE``,
    ``TIER``, ``REQUIRED``, ``UNKNOWN``, ``NEEDED``, ``FILES``), ``message``
    is for the GM or admin."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Drop:
    """A plugin left out of a lock: its id and version, why (``code``) and a
    text for people."""

    plugin_id: str
    version: str
    code: str
    message: str


@dataclass(frozen=True)
class Member:
    """A plugin of a resolved lock."""

    id: str
    version: str
    kind: str
    manifest: dict
    #: None for a bundled plugin, else ``SCOPE_INSTANCE`` or ``SCOPE_GAME``.
    scope: str | None = None
    tier: str | None = None
    #: An installed plugin's archive or tree sha256 (``PluginRecord.sha256``).
    sha256: str = ""
    #: An installed plugin's folder on disk and the URL of it, ending in "/".
    folder: Path | None = None
    base: str | None = None
    #: A dev link (``taflor plugin link``): its folder is the linked one.
    dev: bool = False

    @property
    def bundled(self):
        return self.scope is None

    @property
    def asset_version(self):
        """An installed plugin's ``?v``: the start of its sha256 (twelve hex
        digits, as a bundled plugin's asset version)."""
        digest = (
            self.sha256
            or hashlib.sha256(f"{self.id}@{self.version}".encode()).hexdigest()
        )
        return digest[: bundled.ASSET_VERSION_LENGTH]


# ---------------------------------------------------------------- stored value


def stored(game):
    """The stored part of ``game``'s lock, normalised: ``{"off": [ids],
    "pins": {id: version}}``; the empty value when nothing is stored or what
    is stored has the wrong shape."""
    value = (
        (game.settings or {}).get(SETTINGS_KEY)
        if isinstance(game.settings, dict)
        else None
    )
    if not isinstance(value, dict):
        value = {}
    off = value.get(OFF)
    pins = value.get(PINS)
    return {
        OFF: [item for item in off if isinstance(item, str)]
        if isinstance(off, list)
        else [],
        PINS: (
            {
                key: item
                for key, item in pins.items()
                if isinstance(key, str) and isinstance(item, str)
            }
            if isinstance(pins, dict)
            else {}
        ),
    }


def _is_empty(value):
    return not value[OFF] and not value[PINS]


# ---------------------------------------------------------------- reading


class Lock:
    """A game's resolved lock. ``members`` in load order, ``drops`` what was
    left out. A game that stores nothing has ``members`` None: the bundled
    lock exactly as before game locks."""

    def __init__(self, members=None, drops=(), game_pk=None):
        #: The game it was resolved for (``using_game``).
        self.game_pk = game_pk
        self.members = None if members is None else tuple(members)
        self.drops = tuple(drops)
        self._ids = {}
        self._data = {}
        self._kinds = None
        self._messages = None

    @property
    def is_default(self):
        return self.members is None

    def ids(self):
        """The ids in load order."""
        if self.members is None:
            return bundled.plugin_ids()
        return tuple(member.id for member in self.members)

    def entries(self):
        """``state.plugins`` (§6.4): ``[{id, version, url, integrity,
        settings}]``, an installed plugin's with its ``scope`` and ``base``."""
        if self.members is None:
            return bundled.lock()
        by_id = {entry["id"]: entry for entry in bundled.lock()}
        return [
            by_id[member.id] if member.bundled else _installed_entry(member)
            for member in self.members
        ]

    def page_entries(self):
        """The page config's ``plugins``: the entries with the asset version
        and the manifest fields the client's loader reads."""
        if self.members is None:
            return bundled.page_entries()
        by_id = {entry["id"]: entry for entry in bundled.page_entries()}
        return [
            by_id[member.id]
            if member.bundled
            else {
                **_installed_entry(member),
                # Installed files never change: their hash is their asset version.
                "asset_version": member.asset_version,
                "manifest": {
                    field: member.manifest[field]
                    for field in bundled.PAGE_MANIFEST_FIELDS
                    if field in member.manifest
                },
            }
            for member in self.members
        ]

    def registry_ids(self, registry):
        """The names a table of the game may give in ``registry`` (§7.11
        ``<id>:<name>``): every bundled plugin's, also one the game switched
        off (its tables may still name it, the client falls back), then the
        installed plugins' of the lock in load order."""
        if self.members is None:
            return bundled.ids(registry)
        found = self._ids.get(registry)
        if found is None:
            found = (
                *bundled.ids(registry),
                *(
                    f"{member.id}:{name}"
                    for member in self.members
                    if not member.bundled
                    for name in declared_names(member.manifest, registry)
                ),
            )
            self._ids[registry] = found
        return found

    def registry_data(self, registry):
        """``{name: (plugin id, def)}`` of the data files for ``registry``,
        as ``bundled.data``: the bundled plugins', then the installed ones'."""
        if self.members is None:
            return bundled.data(registry)
        found = self._data.get(registry)
        if found is None:
            found = dict(bundled.data(registry))
            for member in self.members:
                if not member.bundled:
                    defs = member_files(member).defs.get(registry, {})
                    found.update(
                        (f"{member.id}:{name}", (member.id, definition))
                        for name, definition in defs.items()
                    )
            self._data[registry] = found
        return found

    def kinds(self):
        """``{kind: KindSpec}`` of the plugin object kinds a table of the
        game takes (§7.7): those of the bundled plugins the game has on and
        of its installed plugins, the base kinds left out
        (``plugin_kinds``)."""
        if self.members is None:
            return plugin_kinds.bundled_kinds()
        if self._kinds is None:
            every_bundled = plugin_kinds.bundled_kinds()
            found = {}
            for member in self.members:
                if member.bundled:
                    found.update(
                        (kind, spec)
                        for kind, spec in every_bundled.items()
                        if spec.plugin == member.id
                    )
                else:
                    found.update(member_files(member).kinds)
            self._kinds = found
        return self._kinds

    def messages(self):
        """``{type: MessageSpec}`` of the namespaced messages the game's plugins declare
        (§6.6): those of the bundled plugins the game has on and of its installed plugins
        (``plugin_messages``)."""
        if self.members is None:
            return plugin_messages.bundled_messages()
        if self._messages is None:
            every_bundled = plugin_messages.bundled_messages()
            found = {}
            for member in self.members:
                if member.bundled:
                    found.update(
                        (name, spec)
                        for name, spec in every_bundled.items()
                        if spec.owner == member.id
                    )
                else:
                    found.update(member_files(member).messages)
            self._messages = found
        return self._messages

    @cached_property
    def installed(self):
        """The installed members, with their ``installed_assets``."""
        return tuple(
            (member, installed_assets(member))
            for member in self.members or ()
            if not member.bundled
        )


def _installed_entry(member):
    assets = installed_assets(member)
    entry = member.manifest.get("entry")
    return {
        "id": member.id,
        "version": member.version,
        "url": f"{member.base}{posixpath.normpath(entry)}" if entry else None,
        "integrity": assets.entry_integrity,
        "settings": {},
        "scope": member.scope,
        "base": member.base,
    }


def resolve(game):
    """``game``'s lock as its tables load it now (``Lock``). Without a stored
    value no query is made."""
    value = stored(game)
    if _is_empty(value):
        # The defaults need no ``_settle``: the bundled plugins fit together, and none may
        # require a server extension (``bundled.load`` refuses both at start).
        return Lock(game_pk=getattr(game, "pk", None))
    pol = policy()
    lock = _resolve(game, value, pol, safe=safe_mode(pol))
    lock.game_pk = getattr(game, "pk", None)
    for drop in lock.drops:
        _log_drop(game, drop)
    return lock


def safe_mode(pol=None):
    """Whether instance safe mode is on (§10.11): the policy's
    ``security.safe_mode`` or ``TABLE_SAFE_MODE`` in the environment."""
    if os.environ.get("TABLE_SAFE_MODE", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    ):
        return True
    return bool((pol or policy()).safe_mode)


def _resolve(game, value, pol, *, safe):
    drops = []
    off = set(value[OFF]) - set(pol.required)
    members = {
        plugin.id: Member(plugin.id, plugin.version, plugin.kind, plugin.manifest)
        for plugin in bundled.plugins()
        if plugin.id not in off
    }
    for member in _installed_members(game, value[PINS], pol, safe, drops):
        if member.id in members or member.id in bundled.plugin_ids():
            drops.append(
                _drop(
                    member,
                    CONFLICT,
                    _("%(id)s is the id of a bundled plugin.") % {"id": member.id},
                )
            )
            continue
        members[member.id] = member
    return Lock(_settle(members, drops), drops)


def _installed_members(game, pins, pol, safe, drops):
    """The pinned plugins as ``Member``s, after the checks that need no other
    plugin; the others go into ``drops``."""
    if not pins:
        return []
    if safe:
        drops.extend(
            Drop(plugin_id, version, SAFE_MODE, _("Safe mode is on."))
            for plugin_id, version in sorted(pins.items())
        )
        return []
    records = {}
    for record in PluginRecord.objects.filter(
        Q(game=None) | Q(game=game.pk), plugin_id__in=list(pins), bundled=False
    ).order_by("game_id"):
        if record.version != pins[record.plugin_id]:
            continue
        # A game's own install of an id@version wins over the instance's.
        if record.plugin_id not in records or record.game_id is not None:
            records[record.plugin_id] = record
    found = []
    for plugin_id, version in sorted(pins.items()):
        record = records.get(plugin_id)
        if record is None:
            drops.append(
                Drop(
                    plugin_id,
                    version,
                    UNKNOWN,
                    _("%(id)s %(version)s is not installed.")
                    % {"id": plugin_id, "version": version},
                )
            )
            continue
        member = _member(record, game)
        problem = _own_problem(member, pol)
        if problem is None and record.switched_off:
            # The official index blocks it as malware (§10.12, installs.catalogues): the pin
            # stays, so the admin's undo brings it back.
            problem = (
                BLOCKED,
                _(
                    "%(plugin)s was switched off because the official index blocks it as "
                    "malware: %(reason)s"
                )
                % {
                    "plugin": member.id,
                    "reason": record.switched_off.get("reason", ""),
                },
            )
        if problem is None:
            assets = member_files(member)
            if assets.problems:
                problem = (
                    FILES,
                    _(
                        "The files of %(plugin)s changed since they were installed: %(problem)s"
                    )
                    % {"plugin": member.id, "problem": assets.problems[0]},
                )
        if problem:
            drops.append(_drop(member, *problem))
        else:
            found.append(member)
    return found


def plugin_base(plugin_id, version, game_key=None):
    """The URL of an installed version's folder, ending in "/": the
    ``/plugins/`` routes (M2-6) under the host's table prefix. Before those
    routes exist, the plugin storage's URL."""
    kwargs = {"plugin_id": plugin_id, "version": version, "path": ""}
    name = "table:plugin_file"
    if game_key is not None:
        kwargs["game"] = game_key
        name = "table:plugin_game_file"
    try:
        return reverse(name, kwargs=kwargs)
    except NoReverseMatch:
        path = f"{plugin_id}/{version}/"
        if game_key is not None:
            path = f"{staging.GAMES_DIR}/{game_key}/{path}"
        return plugins_storage().url(path)


def _member(record, game):
    game_key = game.key if record.game_id is not None else None
    source = record.source if isinstance(record.source, dict) else {}
    if source.get("dev"):
        # A dev link isn't copied: its record names the linked folder.
        return Member(
            id=record.plugin_id,
            version=record.version,
            kind=record.kind,
            manifest=record.manifest,
            scope=SCOPE_GAME if game_key else SCOPE_INSTANCE,
            tier=record.tier,
            sha256=record.sha256,
            folder=Path(source.get("path") or ""),
            base=plugin_base(record.plugin_id, record.version, game_key),
            dev=True,
        )
    return Member(
        id=record.plugin_id,
        version=record.version,
        kind=record.kind,
        manifest=record.manifest,
        scope=SCOPE_GAME if game_key else SCOPE_INSTANCE,
        tier=record.tier,
        sha256=record.sha256,
        folder=staging.target_of(
            plugins_root(), record.plugin_id, record.version, game_key
        ),
        base=plugin_base(record.plugin_id, record.version, game_key),
    )


def _own_problem(member, pol):
    """Why an installed plugin can't be in any lock now: its tier or its
    ranges. ``(code, message)`` or None."""
    if member.dev and not (settings.DEBUG and member.folder.is_absolute()):
        return (
            FILES,
            _("%(plugin)s is a dev link, which works only with DEBUG on.")
            % {"plugin": member.id},
        )
    if not pol.allows_tier(member.tier):
        return (
            TIER,
            _("%(plugin)s is a %(tier)s plugin, which this instance doesn't allow.")
            % {"plugin": member.id, "tier": member.tier},
        )
    api = member.manifest.get("api")
    if api is not None and not _satisfies(taflor_protocol.API_VERSION, api):
        return (
            RANGE,
            _(
                "%(plugin)s needs the plugin API %(range)s, and this server has %(version)s."
            )
            % {
                "plugin": member.id,
                "range": api,
                "version": taflor_protocol.API_VERSION,
            },
        )
    versions = member.manifest.get("protocol")
    if versions is not None and protocol.PROTOCOL_VERSION not in versions:
        return (
            RANGE,
            _(
                "%(plugin)s speaks the protocol versions %(versions)s, and this server speaks %(version)s."
            )
            % {
                "plugin": member.id,
                "versions": ", ".join(map(str, versions)),
                "version": protocol.PROTOCOL_VERSION,
            },
        )
    return None


def _satisfies(version, range_text):
    try:
        return semver.satisfies(version, range_text)
    except ValueError:
        return False


def _drop(member, code, message):
    return Drop(member.id, member.version, code, message)


def _settle(members, drops):
    """Drop what doesn't fit together, until everything left does, and
    order the rest (§7.4): ``requires`` and ``loadAfter`` first, then the
    kind, then the id."""
    while True:
        dropped = False
        for member in list(members.values()):
            problem = _fit_problem(member, members)
            if problem:
                del members[member.id]
                drops.append(_drop(member, *problem))
                dropped = True
        if dropped:
            continue
        order, cycle = _order(members)
        if not cycle:
            return order
        # The bundled plugins can't form a cycle among themselves (bundled
        # checks that at start), so every cycle has an installed plugin.
        installed = [plugin_id for plugin_id in cycle if not members[plugin_id].bundled]
        if not installed:
            raise RuntimeError(f"the bundled plugins form a cycle: {cycle}")
        for plugin_id in installed:
            drops.append(
                _drop(
                    members.pop(plugin_id),
                    CYCLE,
                    _("The requires and loadAfter of %(cycle)s form a cycle.")
                    % {"cycle": ", ".join(cycle)},
                )
            )


def _fit_problem(member, members):
    """Why ``member`` can't be with the other ``members``: a requirement that
    is missing or out of range, or a conflict. ``(code, message)`` or None."""
    for need in member.manifest.get("requires", ()):
        if need.get("type", "plugin") != "plugin":
            problem = _extension_problem(member, need, members)
            if problem:
                return problem
            continue
        other = members.get(need["id"])
        if other is None:
            return (
                MISSING,
                _("%(plugin)s needs %(id)s, which this game doesn't load.")
                % {"plugin": member.id, "id": need["id"]},
            )
        if not _satisfies(other.version, need["version"]):
            return (
                RANGE,
                _("%(plugin)s needs %(id)s %(range)s, and this game loads %(version)s.")
                % {
                    "plugin": member.id,
                    "id": need["id"],
                    "range": need["version"],
                    "version": other.version,
                },
            )
    if member.bundled:
        return None
    for conflict in member.manifest.get("conflicts", ()):
        other = members.get(conflict["id"])
        if other is not None and _satisfies(other.version, conflict["version"]):
            return (
                CONFLICT,
                _("%(plugin)s conflicts with %(id)s %(version)s.")
                % {"plugin": member.id, "id": other.id, "version": other.version},
            )
    for other in members.values():
        if other.id == member.id:
            continue
        for conflict in other.manifest.get("conflicts", ()):
            if conflict["id"] == member.id and _satisfies(
                member.version, conflict["version"]
            ):
                return (
                    CONFLICT,
                    _("%(id)s conflicts with %(plugin)s.")
                    % {"plugin": member.id, "id": other.id},
                )
    return None


def _extension_problem(member, need, members):
    """Why the server extension ``need`` (a ``requires`` entry) is missing for ``member``
    among ``members``, or None. It has to be active on this server, at a version in the
    range, and enabled for the game: one whose descriptor names a plugin only with that
    plugin (``member`` itself or another of ``members``), as ``extensions.enabled_ids``
    says (§9.2)."""
    from taflor_server import extensions

    extension = extensions.get(need["id"])
    if extension is None or (
        extension.plugin is not None
        and extension.plugin != member.id
        and extension.plugin not in members
    ):
        return (
            MISSING,
            _("%(plugin)s needs the server extension %(id)s.")
            % {"plugin": member.id, "id": need["id"]},
        )
    if not _satisfies(extension.version, need["version"]):
        return (
            RANGE,
            _(
                "%(plugin)s needs the server extension %(id)s %(range)s, and this server has %(version)s."
            )
            % {
                "plugin": member.id,
                "id": need["id"],
                "range": need["version"],
                "version": extension.version,
            },
        )
    return None


def _order(members):
    """``(members in §7.4 order, [])``, or ``(None, cycle ids)``."""
    before = {plugin_id: set() for plugin_id in members}
    for member in members.values():
        for need in member.manifest.get("requires", ()):
            # A server extension orders nothing, even one with a plugin's id.
            if need.get("type", "plugin") == "plugin" and need["id"] in members:
                before[member.id].add(need["id"])
        for other in member.manifest.get("loadAfter", ()):
            if other in members:
                before[member.id].add(other)

    def rank(plugin_id):
        kind = members[plugin_id].kind
        order = (
            bundled.KIND_ORDER.index(kind)
            if kind in bundled.KIND_ORDER
            else len(bundled.KIND_ORDER)
        )
        return (order, plugin_id)

    waiting = {plugin_id: set(needs) for plugin_id, needs in before.items()}
    ready = [rank(plugin_id) for plugin_id, needs in waiting.items() if not needs]
    heapq.heapify(ready)
    order = []
    while ready:
        _kind, plugin_id = heapq.heappop(ready)
        order.append(members[plugin_id])
        del waiting[plugin_id]
        for other, needs in waiting.items():
            if plugin_id in needs:
                needs.discard(plugin_id)
                if not needs:
                    heapq.heappush(ready, rank(other))
    if waiting:
        return None, _in_cycles(waiting)
    return order, []


def _in_cycles(waiting):
    """The ids of ``waiting`` (``{id: ids it still waits for}``) that lie on
    a cycle, not only after one."""

    def reaches_itself(start):
        seen, stack = set(), list(waiting[start])
        while stack:
            plugin_id = stack.pop()
            if plugin_id == start:
                return True
            if plugin_id not in seen and plugin_id in waiting:
                seen.add(plugin_id)
                stack.extend(waiting[plugin_id])
        return False

    return sorted(plugin_id for plugin_id in waiting if reaches_itself(plugin_id))


_logged = set()
_logged_lock = threading.Lock()


def _log_drop(game, drop):
    """Log a drop once per process: the dashboard's plugin errors (M2-7)."""
    key = (game.pk, drop.plugin_id, drop.version, drop.code)
    with _logged_lock:
        if key in _logged:
            return
        _logged.add(key)
    logger.warning(
        "game %s: plugin %s %s left out of the lock (%s): %s",
        game.key,
        drop.plugin_id,
        drop.version,
        drop.code,
        drop.message,
    )


# ---------------------------------------------------------------- registry names


def declared_names(manifest, registry):
    """The short names a manifest declares for ``registry`` (§7.3
    ``contributes``: ``[name]`` or ``{names, data}``), as
    ``bundled.Plugin.contributions``."""
    contribution = manifest.get("contributes", {}).get(registry)
    if isinstance(contribution, dict):
        return tuple(contribution.get("names", ()))
    return tuple(contribution) if isinstance(contribution, list) else ()


_current = contextvars.ContextVar("taflor_lock", default=None)


@contextlib.contextmanager
def using(lock):
    """Check the names of what follows against ``lock`` (a game's ``Lock``,
    or None for the bundled names): the socket of a table sets the lock it
    sent with the state around each message, so the server takes what the
    client loaded (``ids``, ``data``)."""
    token = _current.set(lock)
    try:
        yield lock
    finally:
        _current.reset(token)


def current():
    """The ``Lock`` set by ``using``, or None."""
    return _current.get()


@contextlib.contextmanager
def using_game(game):
    """``using`` the lock of ``game``: the current one if it is that game's
    (a socket's, set per message), else ``game``'s resolved once. For the
    HTTP views and the host API that create or change objects."""
    lock = _current.get()
    if lock is not None and lock.game_pk == game.pk:
        yield lock
        return
    with using(resolve(game)) as lock:
        yield lock


def for_table(function):
    """Run ``function(table, ...)`` with ``using_game(table.game)``. The
    current lock of the table's game is taken by ``game_id``, without
    reading the game. Otherwise the lock is resolved from the game, so a
    caller whose ``table`` doesn't have its game loaded
    (``select_related("game")``) pays one query more for it."""

    @functools.wraps(function)
    def wrapper(table, *args, **kwargs):
        lock = _current.get()
        if (
            lock is not None
            and lock.game_pk is not None
            and lock.game_pk == table.game_id
        ):
            return function(table, *args, **kwargs)
        with using_game(table.game):
            return function(table, *args, **kwargs)

    return wrapper


def kinds():
    """``{kind: KindSpec}`` of the plugin object kinds of the current game's
    lock (``Lock.kinds``), else the bundled plugins' (all of them, none
    installed)."""
    lock = _current.get()
    return plugin_kinds.bundled_kinds() if lock is None else lock.kinds()


def ids(registry):
    """The names a table may give in ``registry``: those of the current
    game's lock (``using``, ``Lock.registry_ids``), else the bundled
    plugins' (``bundled.ids``), which refuse installed plugins' names."""
    lock = _current.get()
    return bundled.ids(registry) if lock is None else lock.registry_ids(registry)


def data(registry):
    """The data files' defs for ``registry`` of the current game's lock,
    else the bundled plugins' (``bundled.data``)."""
    lock = _current.get()
    return bundled.data(registry) if lock is None else lock.registry_data(registry)


#: How long a process trusts its list of the instance's installed names
#: (``instance_has``) before it reads them again for a name it doesn't know.
INSTANCE_NAMES_SECONDS = 30
_instance_names = {}


def instance_has(registry, value):
    """Whether ``value`` is a name a user's preferences may give in
    ``registry`` (token frames, pings, cursors, trails): a bundled plugin's,
    or one of a plugin installed for the whole instance that its policy
    allows. Preferences go with the user to every game, so they are checked
    against the instance, not a game; a game that doesn't load the plugin
    shows the default. A bundled name costs no query; another one at most
    one per ``INSTANCE_NAMES_SECONDS`` and process."""
    if not isinstance(value, str):
        return False
    if value in bundled.ids(registry):
        return True
    plugin_id, colon, name = value.partition(":")
    if not colon or not name or plugin_id in bundled.plugin_ids():
        # A bare name is the core's, and a bundled plugin's id no installed
        # one can have: neither needs the database.
        return False
    known = _instance_names.get("names")
    now = time.monotonic()
    if known is None or (
        value not in known.get(registry, ())
        and now - _instance_names["at"] > INSTANCE_NAMES_SECONDS
    ):
        known = _read_instance_names()
        _instance_names.update(names=known, at=now)
    return value in known.get(registry, ())


def _read_instance_names():
    pol = policy()
    if safe_mode(pol):
        return {}
    names = {}
    for plugin_id, tier, manifest in PluginRecord.objects.filter(
        bundled=False, game=None
    ).values_list("plugin_id", "tier", "manifest"):
        if not pol.allows_tier(tier):
            continue
        for registry in manifest.get("contributes", {}):
            names.setdefault(registry, set()).update(
                f"{plugin_id}:{name}" for name in declared_names(manifest, registry)
            )
    return names


# ---------------------------------------------------------------- installed files


@dataclass(frozen=True)
class InstalledFiles:
    """What the server needs of an installed version's files, read once per
    process (``installed_files``): ``problems`` from ``staging.verify``, the
    entry (a path in the folder) and the integrity of each module
    (``modules``, ``{path: integrity}``, the frames left out), the modules
    the entry loads (``preloads``, paths, the entry left out), the data files
    (``data``, paths), whether the entry graph imports ``@taflor/api``, the
    declared names by registry (``names``, ``{registry: (name, ...)}``) and
    the data files' defs by registry (``defs``, ``{registry: {name: def}}``),
    the object kinds (``kinds``, ``{kind: KindSpec}``) and the namespaced
    messages (``messages``, ``{type: MessageSpec}``).
    Nothing in it depends on a request or the URL the files are served at."""

    problems: tuple
    entry: str | None = None
    modules: dict = field(default_factory=dict)
    preloads: tuple = ()
    data: tuple = ()
    imports_api: bool = False
    defs: dict = field(default_factory=dict)
    kinds: dict = field(default_factory=dict)
    messages: dict = field(default_factory=dict)

    @property
    def entry_integrity(self):
        return self.modules.get(self.entry) if self.entry else None


@dataclass(frozen=True)
class InstalledAssets:
    """``InstalledFiles`` served under a URL (``base``, ending in "/"): the
    entry's integrity, the import map part (``imports``, ``integrity``), the
    module preloads (``[(url, integrity)]``), the data files' URLs and
    whether the entry graph imports ``@taflor/api``."""

    problems: tuple
    entry_integrity: str | None
    imports: dict
    integrity: dict
    preloads: tuple
    data: tuple
    imports_api: bool


_files = {}
_files_lock = threading.Lock()


def installed_files(folder):
    """``InstalledFiles`` of the installed version in ``folder``.

    Read once per process: installed files are immutable (§10.2), so the
    first read is the only one, and ``warm`` does it at install and
    ``warm_installed`` at start, off the table page. The limit: after a
    remove, the other processes keep what they read until they restart
    (``forget_installed_assets`` clears only its own process). Should the
    same ``id@version`` come back with other bytes, those processes keep
    serving the old integrity, and the browsers refuse the new files (SRI):
    the plugin doesn't load, and no stale code runs. A reinstall of a
    removed version with other bytes is refused (``installs.services``).
    """
    key = str(folder)
    found = _files.get(key)
    if found is None:
        found = _read_files(Path(folder))
        with _files_lock:
            _files[key] = found
    return found


_dev_files = {}


def member_files(member):
    """``installed_files`` of an installed ``Member``. A dev link's files
    change: they are read again whenever one of them has a newer
    modification time (``sources.dev_version``)."""
    if not member.dev:
        return installed_files(member.folder)
    key = (str(member.folder), sources.dev_version(member.folder))
    found = _dev_files.get(key)
    if found is None:
        found = _read_dev_link(member.folder)
        with _files_lock:
            for old in [old for old in _dev_files if old[0] == key[0]]:
                del _dev_files[old]
            _dev_files[key] = found
    return found


def installed_assets(member):
    """``InstalledAssets`` of an installed ``Member``, served under its
    ``base``."""
    plugin_id, base = member.id, member.base
    files = member_files(member)
    integrity = {f"{base}{path}": value for path, value in files.modules.items()}
    return InstalledAssets(
        problems=files.problems,
        entry_integrity=files.entry_integrity,
        imports={
            f"@plugin/{plugin_id}/{path}": f"{base}{path}" for path in files.modules
        },
        integrity=integrity,
        preloads=tuple(
            (f"{base}{path}", files.modules[path]) for path in files.preloads
        ),
        data=tuple(f"{base}{path}" for path in files.data),
        imports_api=files.imports_api,
    )


def forget_installed_assets():
    """Read every installed plugin's files again, in this process (tests,
    and after a remove)."""
    with _files_lock:
        _files.clear()
        _dev_files.clear()
    _instance_names.clear()


def warm(record):
    """Read the files of the installed version ``record`` (a
    ``PluginRecord``) into this process's cache, so no table page has to
    hash them; after an install. Its names count for ``instance_has`` at
    once in this process (the others read them within
    ``INSTANCE_NAMES_SECONDS``)."""
    _instance_names.clear()
    game_key = record.game.key if record.game_id is not None else None
    installed_files(
        staging.target_of(plugins_root(), record.plugin_id, record.version, game_key)
    )


def warm_installed():
    """``warm`` every installed version this instance allows; at start.
    Problems are left for the locks to report."""
    pol = policy()
    if safe_mode(pol):
        return
    for record in PluginRecord.objects.filter(bundled=False).select_related("game"):
        if pol.allows_tier(record.tier):
            try:
                warm(record)
            except OSError:
                logger.exception(
                    "Could not read the files of %s %s",
                    record.plugin_id,
                    record.version,
                )


def warm_in_background():
    """``warm_installed`` in a thread of its own, so a server process can
    start at once: call it from the ASGI module (the standalone's does). A
    database that isn't there yet (setup open, no migrations) leaves the
    cache to the first table page."""

    def run():
        try:
            warm_installed()
        except DatabaseError:
            logger.info("Installed plugins not warmed: the database isn't ready")
        except Exception:
            logger.exception("Installed plugins not warmed")
        finally:
            connection.close()

    threading.Thread(target=run, name="taflor-warm-plugins", daemon=True).start()


def _read_files(folder):
    problems = tuple(staging.verify(folder))
    if problems:
        return InstalledFiles(problems)
    record = json.loads((folder / staging.INSTALL_FILE).read_text(encoding="utf-8"))
    return _files_of(
        {relative: (folder / relative).read_bytes() for relative in record["files"]}
    )


def _read_dev_link(folder):
    """A dev link's files as they are now: no ``.install.json`` to verify
    against, and read on every load, since they change (DEBUG only)."""
    try:
        return _files_of(validate.read_folder(folder))
    except validate.InvalidPlugin as error:
        return InstalledFiles(tuple(error.errors) or ("the folder can't be read",))


def _files_of(contents):
    """``InstalledFiles`` of a plugin's ``{path: bytes}``."""
    manifest = json.loads(contents[manifests.MANIFEST_FILE])
    frames = validate.frames_prefix(manifest)
    sources = {
        path: content
        for path, content in sorted(contents.items())
        if path.endswith(bundled.MODULE_SUFFIXES)
        and not (frames and path.startswith(frames))
    }
    modules = {
        path: bundled.integrity_of_bytes(content) for path, content in sources.items()
    }
    entry = manifest.get("entry")
    preloads, imports_api = (), False
    if entry:
        entry = posixpath.normpath(entry)
        if entry not in sources:
            return InstalledFiles((f"{entry}: the entry is missing",))
        scripts = {
            path: data
            for path, data in sources.items()
            if path.endswith(bundled.SCRIPT_SUFFIXES)
        }
        graph = bundled.module_graph(scripts, entry)
        preloads = tuple(graph[1:])
        imports_api = any(
            bundled.API_SPECIFIER
            in bundled.static_imports(scripts[path].decode("utf-8", "replace"))
            for path in graph
            if path in scripts
        )
    defs, data = {}, []
    for registry, contribution in manifest.get("contributes", {}).items():
        if registry == "objectKinds" or not isinstance(contribution, dict):
            continue
        path = contribution.get("data")
        if isinstance(path, str):
            path = posixpath.normpath(path)
            data.append(path)
            content = json.loads(contents[path]) if path in contents else {}
            defs[registry] = content if isinstance(content, dict) else {}
    return InstalledFiles(
        (),
        entry=entry or None,
        modules=modules,
        preloads=preloads,
        data=tuple(data),
        imports_api=imports_api,
        defs=defs,
        kinds=plugin_kinds.from_manifest(manifest["id"], manifest, contents.get),
        messages=plugin_messages.from_manifest(manifest["id"], manifest, contents.get),
    )


# ---------------------------------------------------------------- read helpers for the services


def enabling_games(plugin_id, version=None, game=None):
    """The games whose stored lock pins the installed ``plugin_id`` (at
    ``version``, if given), as a queryset; ``game`` limits it to that one."""
    games = Game.objects.filter(
        **{f"settings__{SETTINGS_KEY}__{PINS}__has_key": plugin_id}
    )
    if version is not None:
        games = games.filter(
            **{f"settings__{SETTINGS_KEY}__{PINS}__{plugin_id}": version}
        )
    if game is not None:
        games = games.filter(pk=getattr(game, "pk", game))
    return games


def pinned_versions(plugin_id):
    """The versions of the installed ``plugin_id`` some game pins."""
    return {
        version
        for version in enabling_games(plugin_id).values_list(
            f"settings__{SETTINGS_KEY}__{PINS}__{plugin_id}", flat=True
        )
        if isinstance(version, str)
    }


# ---------------------------------------------------------------- writing


def enable(game, plugin_id, version=None):
    """Switch ``plugin_id`` on in ``game``: a bundled plugin by leaving
    ``off``, an installed one by pinning ``version`` or, without one, the
    newest installed version. Returns the game's new ``Lock``."""

    def change(value, pol):
        if plugin_id in bundled.plugin_ids():
            if version is not None and version != _bundled_version(plugin_id):
                raise LockRefused(
                    UNKNOWN,
                    _("%(id)s is bundled at %(version)s only.")
                    % {"id": plugin_id, "version": _bundled_version(plugin_id)},
                )
            value[OFF] = [item for item in value[OFF] if item != plugin_id]
            return value
        value[PINS][plugin_id] = version or _newest_installed(game, plugin_id)
        return value

    return _write(game, plugin_id, change)


def pin(game, plugin_id, version):
    """Move ``game``'s enabled ``plugin_id`` to its installed ``version``: an
    update or a rollback (§10.6). Returns the game's new ``Lock``."""

    def change(value, pol):
        if plugin_id not in value[PINS]:
            raise LockRefused(
                UNKNOWN, _("%(id)s is not enabled in this game.") % {"id": plugin_id}
            )
        value[PINS][plugin_id] = version
        return value

    return _write(game, plugin_id, change)


def disable(game, plugin_id):
    """Switch ``plugin_id`` off in ``game``. Refused for a ``required``
    plugin and while another plugin of the lock requires it. Returns the
    game's new ``Lock``."""

    def change(value, pol):
        if plugin_id in pol.required:
            raise LockRefused(
                REQUIRED, _("%(id)s is required on this instance.") % {"id": plugin_id}
            )
        if plugin_id in bundled.plugin_ids():
            if plugin_id not in value[OFF]:
                value[OFF] = [*value[OFF], plugin_id]
        else:
            value[PINS].pop(plugin_id, None)
        return value

    return _write(game, plugin_id, change, disabling=True)


def disable_everywhere(plugin_id):
    """Switch ``plugin_id`` off in every game that has it on, the step before
    an uninstall (§10.7). Returns ``(changed games, [(game, LockRefused)])``."""
    if plugin_id in bundled.plugin_ids():
        games = Game.objects.exclude(
            **{f"settings__{SETTINGS_KEY}__{OFF}__contains": [plugin_id]}
        )
    else:
        games = enabling_games(plugin_id)
    changed, refused = [], []
    for game in games.order_by("pk"):
        try:
            disable(game, plugin_id)
        except LockRefused as error:
            refused.append((game, error))
        else:
            changed.append(game)
    return changed, refused


def update_all_games(plugin_id, version):
    """The admin's "update all games": pin every game that enables
    ``plugin_id`` to ``version`` where its lock resolves with it. Returns
    ``(moved games, [(game, LockRefused)])``."""
    moved, left = [], []
    for game in enabling_games(plugin_id).order_by("pk"):
        try:
            pin(game, plugin_id, version)
        except LockRefused as error:
            left.append((game, error))
        else:
            moved.append(game)
    return moved, left


def _bundled_version(plugin_id):
    return next(
        plugin.version for plugin in bundled.plugins() if plugin.id == plugin_id
    )


def _newest_installed(game, plugin_id):
    versions = []
    for version in PluginRecord.objects.filter(
        Q(game=None) | Q(game=game.pk), plugin_id=plugin_id, bundled=False
    ).values_list("version", flat=True):
        try:
            versions.append((semver.Version.parse(version), version))
        except ValueError:
            continue
    if not versions:
        raise LockRefused(UNKNOWN, _("%(id)s is not installed.") % {"id": plugin_id})
    return max(versions)[1]


def _write(game, plugin_id, change, *, disabling=False):
    """Apply ``change(value, policy)`` to ``game``'s stored lock under a row
    lock, after checking it resolves, and write only ``settings["plugins"]``."""
    pol = policy()
    with transaction.atomic():
        row = Game.objects.select_for_update().get(pk=game.pk)
        before = stored(row)
        after = change(stored(row), pol)
        known = set(bundled.plugin_ids())
        after = {
            OFF: sorted({item for item in after[OFF] if item in known}),
            PINS: dict(sorted(after[PINS].items())),
        }
        old = _resolve(row, before, pol, safe=False)
        new = _resolve(row, after, pol, safe=False)
        _refuse_new_drops(plugin_id, old, new, disabling)
        # The game's system: never switched off, its extends checked, its documents
        # migrated to a new version, or the change refused (§5.5, §8.1).
        from taflor_server.documents import migrations

        migrations.check_lock_change(row, old, new, plugin_id, disabling=disabling)
        settings = dict(row.settings) if isinstance(row.settings, dict) else {}
        if _is_empty(after):
            settings.pop(SETTINGS_KEY, None)
        else:
            settings[SETTINGS_KEY] = after
        row.settings = settings
        row.save(update_fields=["settings", "modified_at"])
    game.settings = row.settings
    return resolve(game)


def _refuse_new_drops(plugin_id, old, new, disabling):
    before = {(drop.plugin_id, drop.version) for drop in old.drops}
    fresh = [
        drop
        for drop in new.drops
        if (drop.plugin_id, drop.version) not in before
        and drop.plugin_id != (plugin_id if disabling else None)
    ]
    if not fresh:
        return
    if disabling:
        raise LockRefused(
            NEEDED,
            _("Other plugins of this game need %(id)s: %(needing)s.")
            % {
                "needing": ", ".join(sorted({drop.plugin_id for drop in fresh})),
                "id": plugin_id,
            },
        )
    drop = next((drop for drop in fresh if drop.plugin_id == plugin_id), fresh[0])
    if drop.plugin_id == plugin_id:
        raise LockRefused(drop.code, drop.message)
    raise LockRefused(
        drop.code,
        _("This would leave out %(other)s. %(reason)s")
        % {"other": drop.plugin_id, "reason": drop.message},
    )
