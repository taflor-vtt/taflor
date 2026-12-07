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
per process (the dashboard's plugin errors, M2-7). Safe mode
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

import hashlib
import heapq
import json
import logging
import os
import posixpath
import threading
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import taflor_protocol
from django.db import transaction
from django.db.models import Q
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext as _

from taflor_server import bundled, protocol
from taflor_server.installs import semver, staging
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

    def __init__(self, members=None, drops=()):
        self.members = None if members is None else tuple(members)
        self.drops = tuple(drops)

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

    @cached_property
    def installed(self):
        """The installed members, with their ``installed_assets``."""
        return tuple(
            (member, installed_assets(member.id, member.folder, member.base))
            for member in self.members or ()
            if not member.bundled
        )


def _installed_entry(member):
    assets = installed_assets(member.id, member.folder, member.base)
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
        return Lock()
    pol = policy()
    lock = _resolve(game, value, pol, safe=safe_mode(pol))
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
        if problem is None:
            assets = installed_assets(member.id, member.folder, member.base)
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
            return (
                MISSING,
                _("%(plugin)s needs the server extension %(id)s.")
                % {"plugin": member.id, "id": need["id"]},
            )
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


def _order(members):
    """``(members in §7.4 order, [])``, or ``(None, cycle ids)``."""
    before = {plugin_id: set() for plugin_id in members}
    for member in members.values():
        for need in member.manifest.get("requires", ()):
            if need["id"] in members:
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


# ---------------------------------------------------------------- installed files


@dataclass(frozen=True)
class InstalledAssets:
    """What a table page needs of an installed version, read once per
    process: ``problems`` from ``staging.verify``, the entry's integrity,
    its part of the import map (``imports``, ``integrity``), the modules
    its entry loads (``preloads``, ``[(url, integrity)]``, the entry left
    out), its data files' URLs and whether its entry graph imports
    ``@taflor/api``."""

    problems: tuple
    entry_integrity: str | None
    imports: dict
    integrity: dict
    preloads: tuple
    data: tuple
    imports_api: bool


_assets = {}
_assets_lock = threading.Lock()


def installed_assets(plugin_id, folder, base):
    """``InstalledAssets`` of the installed plugin in ``folder``, served
    under ``base``; read once per process."""
    key = (plugin_id, str(folder), base)
    found = _assets.get(key)
    if found is None:
        found = _read_assets(plugin_id, Path(folder), base)
        with _assets_lock:
            _assets[key] = found
    return found


def forget_installed_assets():
    """Read every installed plugin's files again (tests, and after a remove)."""
    with _assets_lock:
        _assets.clear()


def _read_assets(plugin_id, folder, base):
    problems = tuple(staging.verify(folder))
    if problems:
        return InstalledAssets(problems, None, {}, {}, (), (), False)
    record = json.loads((folder / staging.INSTALL_FILE).read_text(encoding="utf-8"))
    manifest = json.loads((folder / "table-plugin.json").read_text(encoding="utf-8"))
    frames = manifest.get("frames")
    frames = f"{posixpath.normpath(frames.strip('/'))}/" if frames else None
    modules = {}
    for relative in record["files"]:
        if frames and relative.startswith(frames):
            continue
        if relative.endswith(bundled.MODULE_SUFFIXES):
            modules[relative] = (folder / relative).read_bytes()
    imports, integrity = {}, {}
    for relative, content in sorted(modules.items()):
        url = f"{base}{relative}"
        imports[f"@plugin/{plugin_id}/{relative}"] = url
        integrity[url] = bundled.integrity_of_bytes(content)
    entry = manifest.get("entry")
    entry_integrity, preloads, imports_api = None, (), False
    if entry:
        entry = posixpath.normpath(entry)
        content = modules.get(entry)
        if content is None:
            return InstalledAssets(
                (f"{entry}: the entry is missing",), None, {}, {}, (), (), False
            )
        entry_integrity = bundled.integrity_of_bytes(content)
        scripts = {
            path: data
            for path, data in modules.items()
            if path.endswith(bundled.SCRIPT_SUFFIXES)
        }
        graph = bundled.module_graph(scripts, entry)
        preloads = tuple(
            (f"{base}{path}", integrity[f"{base}{path}"]) for path in graph[1:]
        )
        imports_api = any(
            bundled.API_SPECIFIER
            in bundled.static_imports(scripts[path].decode("utf-8", "replace"))
            for path in graph
            if path in scripts
        )
    data = tuple(
        f"{base}{posixpath.normpath(contribution['data'])}"
        for registry, contribution in manifest.get("contributes", {}).items()
        if registry != "objectKinds"
        and isinstance(contribution, dict)
        and isinstance(contribution.get("data"), str)
    )
    return InstalledAssets(
        (), entry_integrity, imports, integrity, preloads, data, imports_api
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
