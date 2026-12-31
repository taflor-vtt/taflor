"""The bundled plugins (SPEC §2.3, §3.1, §7.16): Taflor's base plugins in
``taflor_server/plugins/<id>/`` and the host's own, in the directories the
setting ``TABLE_HOST_PLUGIN_DIRS`` lists (``host_plugin_dirs``).

Both are bundled plugins under the same rules: trusted, checked alike, their
ids stored as ``<plugin>:<name>``, served and bundled alike and on for every
table. A host plugin can't take the id of one of Taflor's, nor two host
plugins one id.

Each folder holds a plugin with its manifest ``table-plugin.json``. They are
read once, when this module is imported, so a broken manifest, a missing
host directory or an id taken twice stops the server from starting:

- every manifest is checked (``manifests.check_manifest``), its ``id`` must
  be its folder's name, an ``entry`` must exist, a ``protocol`` list must
  name this server's version, an object kind's ``dataSchema`` must be a JSON
  Schema file of the plugin;
- they are ordered as §7.4 orders a game's plugins: ``requires`` and
  ``loadAfter`` first, then the kind (``system``, ``client``, ``skin``,
  ``content``), then the id. A missing requirement, a ``conflicts`` entry
  that is bundled too, a cycle or a name two plugins contribute to one
  registry is an error.

Until the game locks of M2 (SPEC §10.6) every bundled plugin is on for every
game (decision D2): ``lock()`` is the lock ``state.plugins`` sends. The
versions in ``requires`` are not compared: the bundled plugins ship in one
release, and the install pipeline (M2) checks the ranges of installed ones.

The files are served as static files under ``table/plugins/<id>/…``
(decision D1) by ``BundledPluginsFinder``, which a host lists in
``STATICFILES_FINDERS``; their URLs carry ``?v=<asset version>``, a hash
over the plugin's served files (``asset_version``).
"""

import base64
import contextlib
import contextvars
import fnmatch
import functools
import hashlib
import heapq
import json
import posixpath
import re
import time
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles.finders import BaseFinder
from django.core import checks
from django.core.exceptions import ImproperlyConfigured, SuspiciousFileOperation
from django.core.files.storage import FileSystemStorage
from django.templatetags.static import static
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from taflor_server import manifests, protocol

#: Where Taflor's bundled plugins live.
PLUGINS_DIR = Path(__file__).resolve().parent / "plugins"

#: The setting that lists the host's plugin directories (``host_plugin_dirs``).
HOST_PLUGIN_DIRS = "TABLE_HOST_PLUGIN_DIRS"

#: Their static path: ``table/plugins/<id>/<path>``.
STATIC_PREFIX = "table/plugins/"

#: Tie-break of the load order after ``requires`` and ``loadAfter`` (§7.4).
KIND_ORDER = ("system", "client", "skin", "content")

#: Folders in a plugin that are not served (the plugin's own tests).
UNSERVED = ("tests",)

#: A plugin's pre-built bundle (``scripts/bundle``, design S5 "Bundle
#: format"): ``_bundle/bundle.json`` and the files it lists.
BUNDLE_DIR = "_bundle"
BUNDLE_FORMAT = 1

#: ``TAFLOR_PLUGIN_BUNDLES``: ``"auto"`` (the default) runs fresh bundles
#: without DEBUG, ``"on"`` with DEBUG too, ``"off"`` always the sources.
BUNDLE_MODES = ("auto", "on", "off")

#: The files of a plugin the import map lists: ES modules and JSON modules.
MODULE_SUFFIXES = (".js", ".mjs", ".json")

#: Hex digits of a plugin's asset version (as ``importmap.HASH_LENGTH``).
ASSET_VERSION_LENGTH = 12

#: The manifest fields the client's loader reads, sent with each lock entry in
#: the page config (``page-config/v1.json`` ``pluginEntry``).
PAGE_MANIFEST_FIELDS = (
    "kind",
    "requires",
    "contributes",
    "performance",
    "styles",
    "labels",
    "sheets",
    "messages",
    "permissions",
)

FINDER = "taflor_server.bundled.BundledPluginsFinder"

#: With DEBUG, a file changed less than this before the assets were computed
#: is "racy" (as in git's index): a same-size edit in the same tick of the
#: file system's clock (a few ms on Linux, up to 2 s on FAT, HFS+ and some VM
#: shares) would leave its stamp as it was, so such a snapshot isn't reused.
RACY_NS = 2_000_000_000

#: The files looked at during one render (``render_snapshot``), by what read
#: them (a ``Bundle``, an ``importmap.ModuleSet``).
_render = contextvars.ContextVar("taflor_render_snapshot", default=None)


@contextlib.contextmanager
def render_snapshot():
    """With DEBUG, everything rendered inside (a table page: its config, import
    map and preloads) looks at the plugin and core files once, not once per
    call. Without DEBUG nothing changes: the assets are computed once per
    process anyway."""
    token = _render.set({})
    try:
        yield
    finally:
        _render.reset(token)


def per_render(key, compute):
    """``compute()``, once for ``key`` inside a ``render_snapshot()``; outside
    one on every call."""
    memo = _render.get()
    if memo is None:
        return compute()
    if key not in memo:
        memo[key] = compute()
    return memo[key]


def file_stamp(path, status):
    """What tells a changed file apart with DEBUG: its path, modification and
    change times, inode (a file replaced by a rename) and size."""
    return (
        str(path),
        status.st_mtime_ns,
        status.st_ctime_ns,
        status.st_ino,
        status.st_size,
    )


#: The files whose times lie ahead of the server's clock (``is_racy``):
#: ``{path: (file_stamp, when it was first seen with it)}``.
_ahead = {}

#: When ``_ahead`` has this many entries, ``_prune_ahead`` runs.
_prune_at = 64


def _prune_ahead():
    """Drop the entries of files that are gone (deleted or renamed while still
    ahead: they are never seen again). It runs when ``_ahead`` has doubled
    since the last time, so a scan adding many entries stats each about once."""
    global _prune_at
    for path in _ahead.copy():
        if not Path(path).exists():
            _ahead.pop(path, None)
    _prune_at = max(64, 2 * len(_ahead))


def is_racy(path, status, since):
    """Whether the file changed within ``RACY_NS`` before ``since`` (ns):
    another edit in the same clock tick would keep its stamp.

    A file whose times lie ahead of ``since`` (from an archive made where the
    clock is ahead, ``touch -d`` or a share with the host's clock) is racy for
    ``RACY_NS`` after it was first seen with its stamp. By then the clock that
    stamped it has moved on as far, so another edit would change the stamp.
    Without that, every render with DEBUG would compute again until the
    server's clock caught up."""
    changed = max(status.st_mtime_ns, status.st_ctime_ns)
    if changed <= since:
        _ahead.pop(str(path), None)
        return changed > since - RACY_NS
    stamp = file_stamp(path, status)
    seen = _ahead.get(str(path))
    if seen is None or seen[0] != stamp:
        if seen is None and len(_ahead) >= _prune_at:
            _prune_ahead()
        seen = _ahead[str(path)] = (stamp, since)
    return since - seen[1] < RACY_NS


class BundledPluginError(ImproperlyConfigured):
    """The bundled plugins are broken; the message has one line per error."""


@dataclass(frozen=True)
class Plugin:
    id: str
    version: str
    kind: str
    folder: Path
    manifest: dict
    #: The entry module's subresource integrity, None without an entry.
    integrity: str | None

    @property
    def entry(self):
        return self.manifest.get("entry")

    def persisted_id(self, name):
        """The id the entry ``name`` (a short name) is stored under (§7.11):
        ``<id>:<name>``, for every plugin. Bare names are the core's."""
        return f"{self.id}:{name}"

    def contributions(self, registry):
        """The short names the plugin declares for ``registry`` (§7.3
        ``contributes``: ``[name]`` or ``{names, data}``)."""
        contribution = self.manifest.get("contributes", {}).get(registry)
        if isinstance(contribution, dict):
            return tuple(contribution.get("names", ()))
        return tuple(contribution or ())

    def data_file(self, registry):
        """The path of ``registry``'s data file (``{names, data}``), or None."""
        contribution = self.manifest.get("contributes", {}).get(registry)
        path = contribution.get("data") if isinstance(contribution, dict) else None
        return self.folder / path if path else None

    def data(self, registry):
        """The defs of ``registry``'s data file, ``{name: def}`` in the file's
        order; ``{}`` without one. Read once (``_read`` checked it)."""
        path = self.data_file(registry)
        return _data_of(path) if path else {}


class Bundle:
    """Plugins in load order."""

    def __init__(self, plugins=()):
        self.plugins = tuple(plugins)
        self.by_id = {plugin.id: plugin for plugin in self.plugins}
        #: ``(stamp, bundles on, assets)``, one attribute so that concurrent
        #: renders can't pair one's assets with the other's stamp. The stamp
        #: (DEBUG) is the files' ``file_stamp``s the assets were computed
        #: from, None when they are not to be reused (racy, or without DEBUG).
        self._state = None
        self._derived = {}

    def lock(self, assets=None):
        """``[{id, version, url, integrity, settings}]`` (§6.4): ``url`` is
        the static URL of the module the plugin runs (its bundle's entry when
        it has a fresh one and bundles are on, ``bundles_on``, else its entry)
        with ``?v=<asset version>``, null for a plugin without an entry;
        ``integrity`` is that module's. No plugin has settings yet (D19).
        ``assets`` reuses one ``_assets()`` result."""
        assets = assets or self._assets()
        return [
            {
                "id": plugin.id,
                "version": plugin.version,
                "url": (
                    f"{static(f'{STATIC_PREFIX}{plugin.id}/{assets["runs"][plugin.id]}')}"
                    f"?v={assets['versions'][plugin.id]}"
                    if plugin.entry
                    else None
                ),
                "integrity": assets["entries"].get(plugin.id, plugin.integrity),
                "settings": {},
            }
            for plugin in self.plugins
        ]

    def page_entries(self):
        """The lock with the plugin's asset version (the ``?v`` of its files)
        and the manifest fields the client's loader needs
        (``PAGE_MANIFEST_FIELDS``): the page config's ``plugins``."""
        assets = self._assets()
        versions = assets["versions"]
        return [
            {
                **entry,
                "asset_version": versions[plugin.id],
                "manifest": {
                    field: plugin.manifest[field]
                    for field in PAGE_MANIFEST_FIELDS
                    if field in plugin.manifest
                },
            }
            for plugin, entry in zip(self.plugins, self.lock(assets), strict=True)
        ]

    def import_map(self):
        """The plugins' part of the page's import map (§10.8). ``imports``
        maps every module of a plugin (``MODULE_SUFFIXES``), by its
        ``@plugin/<id>/<path>`` name and by its static URL (what a relative
        import resolves to), to its URL with ``?v=<asset version>``. There is
        no ``@plugin/<id>/`` prefix entry: it could only lead to unversioned
        URLs, so a specifier that names no module of the plugin fails to
        resolve. ``integrity`` has every module's hash under its URL.

        A plugin that runs its bundle has only the bundle's modules in the
        map, by their static URLs, and its entry's name
        ``@plugin/<id>/<entry>`` leads to the bundle's entry: another plugin
        imports it through that name and gets the module the loader runs.
        Source maps are served, but no modules."""
        return self._assets()["import_map"]

    def page_preloads(self):
        """What a table page preloads, from one ``_assets()`` result:
        ``modules`` ``{plugin id: [(url, integrity)]}``, the modules a
        plugin's entry imports, directly or not, by static imports inside its
        folder (``module_graph``), in the order found, the entry left out, with
        the ``?v`` URLs the import map resolves them to, so a
        ``modulepreload`` of each fetches what the browser asks for anyway
        (§10.8); ``data`` ``{plugin id: [url]}``, its data files
        (``contributes.<registry>.data``) with ``?v``, which the client's
        loader fetches before any plugin code runs; ``imports_api``, whether
        a module of a plugin's entry graph imports ``@taflor/api``."""
        assets = self._assets()
        return {
            "modules": assets["preloads"],
            "data": assets["data"],
            "imports_api": assets["imports_api"],
        }

    def bundles(self):
        """``{plugin id: (bundle, why not)}`` of the plugins with an entry,
        from one ``_assets()`` result: ``bundle`` is the fresh ``PluginBundle``
        the plugin runs, or None, and then ``why not`` says why it runs its
        sources (``bundle_of``; ``"bundles are off"`` with ``bundles_on()``
        false)."""
        return self._assets()["bundles"]

    def _assets(self):
        """The asset versions, the import map, the module graphs and the data
        files, computed once per process. With DEBUG again whenever a file of
        a plugin was added, removed or changed (``file_stamp``; the bundles'
        files are files of the plugins), so an edit gets new URLs at once
        without reading and hashing every file on each call; once per
        ``render_snapshot()``. Also again when ``bundles_on()`` changes (tests
        override the settings)."""
        if settings.DEBUG:
            return per_render(self, self._debug_assets)
        state = self._state
        on = bundles_on()
        if state is None or state[1] != on:
            state = self._state = (None, on, self._compute_assets(on))
        return state[2]

    def _debug_assets(self):
        stamp, racy = self._files_stamp()
        on = bundles_on()
        state = self._state
        if state is not None and state[0] is not None and state[:2] == (stamp, on):
            return state[2]
        assets = self._compute_assets(on)
        self._state = (None if racy else stamp, on, assets)
        return assets

    def _files_stamp(self):
        """The ``file_stamp`` of every file and folder of the plugins, and
        whether one of them is racy (``is_racy``)."""
        stamp, racy, now = [], False, time.time_ns()
        for plugin in self.plugins:
            for file in sorted(plugin.folder.rglob("*")):
                with contextlib.suppress(OSError):
                    status = file.stat()
                    stamp.append(file_stamp(file, status))
                    racy = is_racy(file, status, now) or racy
        return tuple(stamp), racy

    def _compute_assets(self, on=False):
        versions, imports, integrity, preloads, data, entries = {}, {}, {}, {}, {}, {}
        runs, bundles = {}, {}
        imports_api = False
        for plugin in self.plugins:
            folder = f"{STATIC_PREFIX}{plugin.id}/"
            served = []
            for file in sorted(plugin.folder.rglob("*")):
                relative = file.relative_to(plugin.folder).as_posix()
                found = served_file(f"{folder}{relative}", self)
                if found is not None:
                    served.append((relative, found.read_bytes()))
            version = asset_version(served)
            versions[plugin.id] = version
            bundle = None
            if plugin.entry:
                bundle, why_not = bundle_of(plugin) if on else (None, BUNDLES_OFF)
                bundles[plugin.id] = (bundle, why_not)
            if bundle is not None:
                # Only the bundle's modules: the sources would be second
                # instances of what the bundle holds.
                run = f"{BUNDLE_DIR}/{bundle.entry}"
                listed = {f"{BUNDLE_DIR}/{name}" for name in bundle.files}
                modules_of = [
                    (relative, content)
                    for relative, content in served
                    if relative in listed and relative.endswith(SCRIPT_SUFFIXES)
                ]
            else:
                run = plugin.entry
                modules_of = [
                    (relative, content)
                    for relative, content in served
                    if relative.split("/", 1)[0] != BUNDLE_DIR
                    and relative.endswith(MODULE_SUFFIXES)
                ]
            runs[plugin.id] = run
            data[plugin.id] = tuple(
                f"{static(f'{folder}{contribution["data"]}')}?v={version}"
                for registry, contribution in plugin.manifest.get(
                    "contributes", {}
                ).items()
                if registry != "objectKinds"
                and isinstance(contribution, dict)
                and isinstance(contribution.get("data"), str)
            )
            for relative, content in modules_of:
                url = static(f"{folder}{relative}")
                versioned = f"{url}?v={version}"
                if bundle is None:
                    imports[f"@plugin/{plugin.id}/{relative}"] = versioned
                elif relative == run:
                    imports[f"@plugin/{plugin.id}/{plugin.entry}"] = versioned
                imports[url] = versioned
                integrity[versioned] = integrity_of_bytes(content)
            if plugin.entry:
                entries[plugin.id] = next(
                    (
                        integrity_of_bytes(content)
                        for relative, content in served
                        if relative == run
                    ),
                    plugin.integrity,
                )
                modules = {
                    relative: content
                    for relative, content in modules_of
                    if relative.endswith(SCRIPT_SUFFIXES)
                }
                graph = module_graph(modules, run)
                preloads[plugin.id] = tuple(
                    (url, integrity[url])
                    for relative in graph[1:]
                    for url in [f"{static(f'{folder}{relative}')}?v={version}"]
                )
                imports_api = imports_api or any(
                    API_SPECIFIER
                    in static_imports(modules[relative].decode("utf-8", "replace"))
                    for relative in graph
                    if relative in modules
                )
        return {
            "versions": versions,
            "import_map": {"imports": imports, "integrity": integrity},
            "preloads": preloads,
            "data": data,
            "entries": entries,
            "runs": runs,
            "bundles": bundles,
            "imports_api": imports_api,
        }

    def plugin_ids(self):
        return tuple(self.by_id)

    def derived(self, key, compute):
        """What ``compute()`` derives from these plugins, computed once: they
        don't change after discovery. ``key`` names it (e.g. the path styles)."""
        if key not in self._derived:
            self._derived[key] = compute()
        return self._derived[key]

    def ids(self, registry):
        """The persisted ids of what the plugins contribute to ``registry``
        (§7.11: ``<id>:<name>``), in load order."""
        return tuple(
            plugin.persisted_id(name)
            for plugin in self.plugins
            for name in plugin.contributions(registry)
        )

    def data(self, registry):
        """The defs the plugins' data files give ``registry``, ``{name: def}``
        in load order, with the plugin that brings each as ``(plugin, def)``."""
        return {
            plugin.persisted_id(name): (plugin.id, definition)
            for plugin in self.plugins
            for name, definition in plugin.data(registry).items()
        }

    def kinds(self):
        """``{kind: KindSpec}`` of the object kinds the plugins contribute,
        by their ids on the wire (``<id>:<name>``, §7.7), each with the
        ``plugin`` that brings it."""
        return {
            plugin.persisted_id(name): {"plugin": plugin.id, **spec}
            for plugin in self.plugins
            for name, spec in plugin.manifest.get("contributes", {})
            .get("objectKinds", {})
            .items()
        }


BUNDLES_OFF = "bundles are off"


def bundles_on():
    """Whether plugins run their fresh bundles (``TAFLOR_PLUGIN_BUNDLES``):
    ``"auto"`` without DEBUG, ``"on"`` always, ``"off"`` never (the sources,
    for development and debugging). An unknown value counts as ``"auto"``
    (``check_plugin_bundles`` names it)."""
    mode = getattr(settings, "TAFLOR_PLUGIN_BUNDLES", "auto")
    if mode in ("on", "off"):
        return mode == "on"
    return not settings.DEBUG


@dataclass(frozen=True)
class PluginBundle:
    """A plugin's fresh bundle: its entry and files, relative to
    ``_bundle/`` (``bundle.json``)."""

    entry: str
    files: tuple
    bundler: str | None


def hidden(parts):
    """Whether a path in a plugin (its ``parts``) is a dotfile or lies in a
    dot folder. Such a file is no part of the plugin: the packages leave it
    out (setuptools' globs), and so does ``collectstatic``. So the server
    neither serves nor hashes it, and the bundler refuses to import it."""
    return any(part.startswith(".") for part in parts)


def source_files(folder):
    """``[(relative path, bytes)]`` of a plugin's sources, as a bundle's
    ``sources`` hashes them: every regular file below ``folder``, except the
    top-level ``tests/`` and ``_bundle/``, anything in a ``__pycache__`` and
    anything ``hidden``, sorted by the paths' UTF-8 bytes."""
    folder = Path(folder)
    files = []
    for file in folder.rglob("*"):
        if file.is_symlink() or not file.is_file():
            continue
        relative = file.relative_to(folder)
        parts = relative.parts
        if (
            parts[0] in (*UNSERVED, BUNDLE_DIR)
            or "__pycache__" in parts
            or hidden(parts)
        ):
            continue
        files.append((relative.as_posix(), file.read_bytes()))
    return sorted(files, key=lambda pair: pair[0].encode())


def sources_digest(files):
    """The full sha256 hex digest over ``[(relative path, bytes)]`` in their
    order, the scheme of ``asset_version``: a bundle's ``sources``."""
    digest = hashlib.sha256()
    for relative, content in files:
        name = relative.encode()
        digest.update(len(name).to_bytes(4, "big") + name)
        digest.update(len(content).to_bytes(8, "big") + content)
    return digest.hexdigest()


def _bundle_name(name):
    """Whether ``name`` from ``bundle.json`` is a plain path inside ``_bundle/``."""
    return (
        isinstance(name, str)
        and name != ""
        and "\\" not in name
        and not name.startswith("/")
        and posixpath.normpath(name) == name
        and not name.startswith("../")
        and name != ".."
    )


def bundle_of(plugin):
    """``(PluginBundle, None)`` when the plugin (with an entry) has a fresh
    bundle, else ``(None, why not)``. A bundle is fresh when its
    ``bundle.json`` has ``format`` 1, names the plugin, hashes the current
    sources (``sources``, ``source_files``) and lists only files that exist,
    the entry, a ``.js`` or ``.mjs``, among them. The bundler's version
    doesn't count. The files must be ones ``served_file`` serves."""
    directory = plugin.folder / BUNDLE_DIR
    path = directory / "bundle.json"
    if not path.is_file():
        return None, "no bundle"
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None, "its bundle.json is not JSON"
    if not isinstance(meta, dict) or meta.get("format") != BUNDLE_FORMAT:
        return None, f"its bundle is not of format {BUNDLE_FORMAT}"
    if meta.get("plugin") != plugin.id:
        return None, f"its bundle is for {meta.get('plugin')!r}"
    files, entry = meta.get("files"), meta.get("entry")
    if (
        not isinstance(files, list)
        or not all(_bundle_name(name) for name in files)
        or entry not in files
        or not entry.endswith(SCRIPT_SUFFIXES)
    ):
        return None, "its bundle.json lists no entry module among its files"
    for name in files:
        # Served, as the page will ask for it: a _bundle/ linked from outside
        # the plugin's folder isn't.
        if plugin_file(plugin, f"{BUNDLE_DIR}/{name}") is None:
            return None, f"its bundle lacks {name}"
    if meta.get("sources") != sources_digest(source_files(plugin.folder)):
        return None, "its bundle is stale (the sources changed since)"
    bundler = meta.get("bundler")
    return PluginBundle(
        entry, tuple(files), bundler if isinstance(bundler, str) else None
    ), None


def discover(*directories):
    """The plugins in ``directories`` together, checked and ordered as one
    set; ``BundledPluginError`` with every error otherwise. A missing
    directory has none. An id may be taken once among all of them."""
    directories = [Path(directory) for directory in directories]
    plugins, errors, found_in = [], [], {}
    for directory in directories:
        if not directory.is_dir():
            continue
        for folder in sorted(directory.iterdir()):
            if not folder.is_dir() or folder.name.startswith(("_", ".")):
                continue
            plugin = _read(folder, errors)
            if plugin is None:
                continue
            if plugin.id in found_in:
                errors.append(
                    f"{plugin.id}: {found_in[plugin.id]} and {directory} both have "
                    "a plugin of this id"
                )
                continue
            found_in[plugin.id] = directory
            plugins.append(plugin)
    if not errors:
        plugins = _ordered(plugins, errors)
    if errors:
        where = ", ".join(str(directory) for directory in directories)
        raise BundledPluginError(f"bundled plugins in {where}:\n" + "\n".join(errors))
    return Bundle(plugins)


def host_plugin_dirs():
    """The host's plugin directories, ``TABLE_HOST_PLUGIN_DIRS`` (a list of
    paths), resolved; ``()`` without the setting or before settings are
    configured (a script that reads the plugins alone).
    ``BundledPluginError`` unless each is an existing directory."""
    if not settings.configured:
        return ()
    value = getattr(settings, HOST_PLUGIN_DIRS, ())
    if not isinstance(value, (list, tuple)) or not all(
        isinstance(item, (str, Path)) for item in value
    ):
        raise BundledPluginError(
            f"{HOST_PLUGIN_DIRS} is {value!r}: a list of directories was expected"
        )
    directories = tuple(Path(item).resolve() for item in value)
    missing = [str(directory) for directory in directories if not directory.is_dir()]
    if missing:
        raise BundledPluginError(
            f"{HOST_PLUGIN_DIRS} names what is no directory: {', '.join(missing)}"
        )
    return directories


def load():
    """Taflor's bundled plugins and the host's (``host_plugin_dirs``), as
    the server runs them."""
    return discover(PLUGINS_DIR, *host_plugin_dirs())


def _read(folder, errors):
    where = f"{folder.name}/{manifests.MANIFEST_FILE}"
    path = folder / manifests.MANIFEST_FILE
    if not path.is_file():
        errors.append(f"{folder.name}: no {manifests.MANIFEST_FILE}")
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        errors.append(f"{where}: not JSON ({error})")
        return None
    problems = [f"{folder.name}: {line}" for line in manifests.check_manifest(manifest)]
    if problems:
        errors.extend(problems)
        return None
    if manifest["id"] != folder.name:
        errors.append(f"{where}: id {manifest['id']!r} is not the folder's name")
    if manifest.get("types"):
        # Documents need a version a game pins and migrations along it: an installed
        # plugin's (§5.5). Bundled systems declare no types in 1.0.
        errors.append(f"{where}: types: a bundled plugin declares no document types")
    versions = manifest.get("protocol")
    if versions is not None and protocol.PROTOCOL_VERSION not in versions:
        errors.append(
            f"{where}: protocol {versions} lacks this server's "
            f"{protocol.PROTOCOL_VERSION}"
        )
    for registry, contribution in manifest.get("contributes", {}).items():
        path = contribution.get("data") if isinstance(contribution, dict) else None
        if path is not None:
            _check_data(folder, where, registry, contribution, path, errors)
    for kind, spec in manifest.get("contributes", {}).get("objectKinds", {}).items():
        _check_data_schema(folder, where, kind, spec["dataSchema"], errors)
    integrity = None
    entry = manifest.get("entry")
    if entry is not None:
        file = (folder / entry).resolve()
        if not file.is_relative_to(folder.resolve()) or not file.is_file():
            errors.append(f"{where}: entry {entry!r} is not a file of the plugin")
        else:
            integrity = integrity_of(file)
    return Plugin(
        manifest["id"],
        manifest["version"],
        manifest["kind"],
        folder,
        manifest,
        integrity,
    )


@functools.cache
def _data_of(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check_data(folder, where, registry, contribution, path, errors):
    """A data file of ``contributes`` (§7.3 ``{names, data}``) must be a JSON
    object in the plugin whose keys are the declared ``names``, if any."""
    file = (folder / path).resolve()
    if not file.is_relative_to(folder.resolve()) or not file.is_file():
        errors.append(f"{where}: {registry} data {path!r} is not a file of the plugin")
        return
    try:
        data = _data_of(file)
    except (UnicodeDecodeError, ValueError) as error:
        errors.append(f"{where}: {registry} data {path!r} is not JSON ({error})")
        return
    if not isinstance(data, dict):
        errors.append(f"{where}: {registry} data {path!r} is not an object")
        return
    names = contribution.get("names")
    if names is not None and set(data) - set(names):
        extra = sorted(set(data) - set(names))
        errors.append(f"{where}: {registry} data names {extra} it does not declare")


def _check_data_schema(folder, where, kind, path, errors):
    """An object kind's ``dataSchema`` (§7.7) must be a JSON Schema (draft
    2020-12) in the plugin."""
    file = (folder / path).resolve()
    if not file.is_relative_to(folder.resolve()) or not file.is_file():
        errors.append(
            f"{where}: dataSchema {path!r} of {kind} is not a file of the plugin"
        )
        return
    try:
        Draft202012Validator.check_schema(_data_of(file))
    except (UnicodeDecodeError, ValueError) as error:
        errors.append(f"{where}: dataSchema {path!r} of {kind} is not JSON ({error})")
    except SchemaError as error:
        errors.append(
            f"{where}: dataSchema {path!r} of {kind} is no JSON Schema ({error.message})"
        )


def _ordered(plugins, errors):
    """``plugins`` in §7.4 order; problems go into ``errors``."""
    by_id = {plugin.id: plugin for plugin in plugins}
    before = {plugin.id: set() for plugin in plugins}
    for plugin in plugins:
        for need in plugin.manifest.get("requires", ()):
            if need.get("type", "plugin") != "plugin":
                errors.append(
                    f"{plugin.id}: requires the server extension {need['id']!r}, "
                    "which a bundled plugin can't"
                )
            elif need["id"] not in by_id:
                errors.append(
                    f"{plugin.id}: requires {need['id']!r}, which is not bundled"
                )
            else:
                before[plugin.id].add(need["id"])
        for conflict in plugin.manifest.get("conflicts", ()):
            if conflict["id"] in by_id:
                errors.append(
                    f"{plugin.id}: conflicts with the bundled {conflict['id']!r}"
                )
        for other in plugin.manifest.get("loadAfter", ()):
            if other in by_id:
                before[plugin.id].add(other)
    if errors:
        return plugins

    def rank(plugin_id):
        return (KIND_ORDER.index(by_id[plugin_id].kind), plugin_id)

    waiting = {plugin_id: set(needs) for plugin_id, needs in before.items()}
    ready = [rank(plugin_id) for plugin_id, needs in waiting.items() if not needs]
    heapq.heapify(ready)
    order = []
    while ready:
        _kind, plugin_id = heapq.heappop(ready)
        order.append(by_id[plugin_id])
        del waiting[plugin_id]
        for other, needs in waiting.items():
            if plugin_id in needs:
                needs.discard(plugin_id)
                if not needs:
                    heapq.heappush(ready, rank(other))
    if waiting:
        errors.append("requires/loadAfter form a cycle: " + " → ".join(_cycle(waiting)))
    return order


def _cycle(waiting):
    """One cycle among the plugins left waiting, as a path back to its start."""
    path, seen = [], {}
    node = min(waiting)
    while node not in seen:
        seen[node] = len(path)
        path.append(node)
        node = min(need for need in waiting[node] if need in waiting)
    return [*path[seen[node] :], node]


def lock():
    """The bundled plugins' lock, ``state.plugins`` (§6.4, D2)."""
    return _bundle.lock()


def page_entries():
    """The page config's ``plugins``: the lock with manifest fields."""
    return _bundle.page_entries()


def import_map():
    """The bundled plugins' part of the import map (``Bundle.import_map``)."""
    return _bundle.import_map()


#: The core module a plugin imports by name (``importmap.API_SPECIFIER``).
API_SPECIFIER = "@taflor/api"

#: The modules a ``modulepreload`` can fetch (JSON modules can't be preloaded).
SCRIPT_SUFFIXES = (".js", ".mjs")

#: A static ``import … from "x"``, ``import "x"`` or ``export … from "x"`` at
#: the start of a line, over several lines; block comments are cut first.
#: Dynamic ``import("x")`` (and JSDoc's ``import("x").T``) is not one.
_STATIC_IMPORT = re.compile(
    r"""^[ \t]*(?:import|export)\s*(?:[^'";]*?\sfrom\s*)?["']([^"'\n]+)["']""",
    re.MULTILINE,
)
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


def static_imports(source):
    """The specifiers of a module's static imports and re-exports, in order."""
    return _STATIC_IMPORT.findall(_BLOCK_COMMENT.sub("", source))


def module_graph(modules, entry):
    """The modules ``entry`` loads by static imports, itself first, then
    breadth first: ``modules`` maps a plugin's module paths (relative to its
    folder) to their bytes. Only relative specifiers count, and only those
    that stay in the folder and name one of ``modules``: bare ones
    (``@taflor/api``) are the core's, and a ``../`` out of the folder is never
    preloaded from it."""
    order, queue = [entry], [entry]
    seen = {entry}
    while queue:
        current = queue.pop(0)
        source = modules.get(current)
        if source is None:
            continue
        for specifier in static_imports(source.decode("utf-8", "replace")):
            if not specifier.startswith(("./", "../")):
                continue
            target = posixpath.normpath(
                posixpath.join(posixpath.dirname(current), specifier)
            )
            if target.startswith("../") or target not in modules or target in seen:
                continue
            seen.add(target)
            order.append(target)
            queue.append(target)
    return order


def integrity_of(file):
    """The subresource integrity (sha384) of a file."""
    return integrity_of_bytes(Path(file).read_bytes())


def integrity_of_bytes(content):
    digest = hashlib.sha384(content).digest()
    return "sha384-" + base64.b64encode(digest).decode()


def asset_version(served):
    """The ``?v`` of a plugin's files: a hash over the names and contents of
    all its served files (``[(relative path, bytes)]``, sorted), so a changed
    file changes every URL of the plugin, version bump or not."""
    return sources_digest(served)[:ASSET_VERSION_LENGTH]


# Read once, at import, after everything ``discover`` calls is defined.
_bundle = load()


def page_preloads():
    """``Bundle.page_preloads`` of the bundled plugins."""
    return _bundle.page_preloads()


def plugin_ids():
    """The bundled plugins' ids, in load order."""
    return _bundle.plugin_ids()


def plugins():
    """The bundled plugins (``Plugin``), in load order; the host's (``host_plugin_dirs``) too."""
    return _bundle.plugins


def ids(registry):
    """The names the bundled plugins contribute to ``registry`` (§7.6), e.g.
    ``ids("tableEffects")``: the server's mirror of a client registry."""
    return _bundle.ids(registry)


def derived(key, compute):
    """``compute()`` once per bundle (``Bundle.derived``): a list the server
    derives from the bundled plugins, e.g. the path styles' whitelist. Under
    ``using`` the other bundle computes its own."""
    return _bundle.derived(key, compute)


def data(registry):
    """``{name: (plugin id, def)}`` of the bundled plugins' data files for
    ``registry``, in load order (e.g. the markers' groups, ``protocol``)."""
    return _bundle.data(registry)


def kinds():
    """The object kinds the bundled plugins contribute (§7.7)."""
    return _bundle.kinds()


def data_validator(kind):
    """A validator of the ``data`` of the bundled object kind ``kind``: its
    ``dataSchema`` (§7.7); KeyError for a kind no bundled plugin brings."""
    spec = kinds()[kind]
    folder = _bundle.by_id[spec["plugin"]].folder
    return Draft202012Validator(_data_of((folder / spec["dataSchema"]).resolve()))


@contextlib.contextmanager
def using(bundle):
    """Tests: ``bundle`` (from ``discover``) instead of the bundled plugins."""
    global _bundle
    previous, _bundle = _bundle, bundle
    try:
        yield bundle
    finally:
        _bundle = previous


# -- serving (D1) ---------------------------------------------------------------


def served_file(name, bundle=None):
    """The file the static name ``table/plugins/<id>/<path>`` stands for, or
    None. Only a file of a bundled plugin is served: the path is resolved
    (``..``, symbolic links) and must stay in the plugin's folder, out of
    its ``tests`` and not be ``hidden``. ``bundle`` defaults to the bundled plugins."""
    name = str(name).replace("\\", "/")
    if not name.startswith(STATIC_PREFIX):
        return None
    plugin_id, _, rest = name.removeprefix(STATIC_PREFIX).partition("/")
    plugin = (bundle or _bundle).by_id.get(plugin_id)
    if plugin is None or not rest:
        return None
    return plugin_file(plugin, rest)


def plugin_file(plugin, rest):
    """The file ``rest`` (a path inside the plugin) if ``served_file`` serves
    it, else None."""
    folder = plugin.folder.resolve()
    try:
        file = (folder / rest).resolve()
    except (OSError, RuntimeError):
        # A symbolic link loop.
        return None
    if not file.is_relative_to(folder) or not file.is_file():
        return None
    parts = file.relative_to(folder).parts
    if parts[0] in UNSERVED or "__pycache__" in parts or hidden(parts):
        return None
    return file


class _PluginStorage(FileSystemStorage):
    """The plugins' files under their static names, ``table/plugins/<id>/…``,
    resolved by ``served_file`` (collectstatic opens them through this)."""

    def path(self, name):
        file = served_file(name)
        if file is None:
            raise SuspiciousFileOperation(f"{name!r} is no served bundled plugin file")
        return str(file)


class BundledPluginsFinder(BaseFinder):
    """A staticfiles finder for the bundled plugins: ``table/plugins/<id>/<path>``
    is ``<path>`` in the plugin's folder, Taflor's or the host's, for the
    plugins ``discover`` accepted, as ``served_file`` allows."""

    def check(self, **kwargs):
        return []

    def find(self, path, find_all=False):
        found = served_file(path)
        found = str(found) if found else None
        if find_all:
            return [found] if found else []
        return found or []

    def list(self, ignore_patterns):
        storage = _PluginStorage(location=str(PLUGINS_DIR))
        for plugin in _bundle.plugins:
            # rglob doesn't descend into linked folders; served_file checks
            # where each linked file leads.
            for file in sorted(plugin.folder.rglob("*")):
                relative = file.relative_to(plugin.folder).as_posix()
                name = f"{STATIC_PREFIX}{plugin.id}/{relative}"
                if served_file(name) is None or any(
                    fnmatch.fnmatchcase(part, pattern)
                    for part in (relative, file.name)
                    for pattern in ignore_patterns or ()
                ):
                    continue
                yield name, storage


@checks.register(checks.Tags.staticfiles)
def check_plugin_bundles(app_configs=None, **kwargs):
    """Where bundles are on (a release without DEBUG), each bundled code
    plugin should run its bundle: one from its sources loads every module on
    its own (W001). A git install or a checkout has no bundles."""
    mode = getattr(settings, "TAFLOR_PLUGIN_BUNDLES", "auto")
    if mode not in BUNDLE_MODES:
        return [
            checks.Error(
                f"TAFLOR_PLUGIN_BUNDLES is {mode!r}.",
                hint=f"Use one of {', '.join(map(repr, BUNDLE_MODES))}.",
                id="taflor_server.E002",
            )
        ]
    if not bundles_on():
        return []
    sources = {}
    for plugin in _bundle.plugins:
        if plugin.entry:
            why_not = bundle_of(plugin)[1]
            if why_not:
                sources.setdefault(why_not, []).append(plugin.id)
    if not sources:
        return []
    return [
        checks.Warning(
            "Bundled table plugins run from their source modules, which makes "
            "the table page load slower. "
            + " ".join(f"{', '.join(ids)}: {why}." for why, ids in sources.items()),
            hint=(
                "A release of taflor-server ships the bundles. In a checkout or "
                "a git install, build them with `npm ci --ignore-scripts --prefix "
                "scripts/bundle` "
                "and `node scripts/bundle/bundle-plugins.mjs`, and a host's own "
                "plugins with `node scripts/bundle/bundle-plugins.mjs --plugins "
                "<directory>`, or set "
                'TAFLOR_PLUGIN_BUNDLES = "off" to run the sources on purpose.'
            ),
            id="taflor_server.W001",
        )
    ]


@checks.register(checks.Tags.staticfiles)
def check_finder(app_configs=None, **kwargs):
    """With bundled plugins, the host must list ``BundledPluginsFinder``."""
    finders = getattr(settings, "STATICFILES_FINDERS", ())
    if not _bundle.plugins or FINDER in finders:
        return []
    return [
        checks.Error(
            "The bundled table plugins are not served.",
            hint=f"Add {FINDER!r} to STATICFILES_FINDERS.",
            id="taflor_server.E001",
        )
    ]


@checks.register()
def check_marker_styles(app_configs=None, **kwargs):
    """``taflor_server.W002``: a bundled or host plugin declares marker styles
    whose group the server doesn't know, so it refuses markers of these styles
    (``protocol.marker_styles``)."""
    data = _bundle.data("markerStyles")
    warnings = []
    for plugin in _bundle.plugins:
        unknown = [
            name
            for name in map(plugin.persisted_id, plugin.contributions("markerStyles"))
            if protocol.marker_style_group(name, data.get(name, (None, None))[1])
            is None
        ]
        if unknown:
            warnings.append(
                checks.Warning(
                    f"The table plugin {plugin.id} declares marker styles without a "
                    f"known group: {', '.join(unknown)}. The server refuses markers "
                    "of these styles.",
                    hint=(
                        "Give the styles a data file in the plugin's manifest, "
                        '"markerStyles": {"names": [...], "data": "markers.json"}, '
                        'that names each one\'s "group": '
                        f"{' or '.join(map(repr, protocol.MARKER_GROUPS.values()))}. "
                        "The table registers them from that file, so take them out "
                        "of the plugin's code. The server can't read a group that only "
                        "the code names."
                    ),
                    id="taflor_server.W002",
                )
            )
    return warnings
