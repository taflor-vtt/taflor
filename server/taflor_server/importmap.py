"""Cache-busting URLs and the import map of the table client's ES modules.

Static files are served under unhashed names and without Cache-Control, so a browser may keep a
file it has not seen change for a long time (heuristic freshness) and, after a deploy, combine
cached old modules with new ones: a module importing a name that its cached neighbour does not
export yet fails to load at all. Every module URL therefore gets ``?v=<content hash>``: the table
pages load ``main.js`` (or the sandbox's) with its version, and an import map rewrites the URLs
that the modules' relative imports resolve to (``…/table/js/Camera.js``) to their versioned form.
The keys are ``static()`` URLs, so they match the resolved import URLs for a relative
``STATIC_URL`` as well as for an absolute, cross-origin one.

A page has one import map, rendered before its first module script. The versions come from the
staticfiles finders, i.e. the source files that collectstatic copies, so they are available in
every web process without access to ``STATIC_ROOT``. Other assets of the page (the stylesheets,
the admin scripts) are versioned the same way with ``asset_url()``.
"""

import hashlib
import json
import os
import posixpath
import time

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.signals import setting_changed
from django.dispatch import receiver
from django.templatetags.static import static

HASH_LENGTH = 12

_module_sets = []
_asset_versions = {}


class ModuleSet:
    """The ES modules (``*.js``) below the static path ``prefix``, e.g. ``"table/js/"``,
    except those below one of the ``skipped`` prefixes."""

    def __init__(self, prefix, skipped=()):
        self.prefix = prefix
        self.skipped = tuple(skipped)
        self._versions = None
        #: Content hashes by ``bundled.file_stamp``: with DEBUG an unchanged
        #: file isn't read and hashed again on every render.
        self._hashes = {}
        _module_sets.append(self)

    def _find(self):
        """``{static path: content hash}`` of every module; the first finder wins, as in
        collectstatic."""
        versions, now = {}, time.time_ns()
        for finder in finders.get_finders():
            for path, storage in finder.list([]):
                path = path.replace("\\", "/")
                if (
                    not path.startswith(self.prefix)
                    or not path.endswith(".js")
                    or (self.skipped and path.startswith(self.skipped))
                    or path in versions
                ):
                    continue
                stamp, racy = _stamp(storage, path, now)
                digest = self._hashes.get(stamp) if stamp is not None else None
                if digest is None:
                    with storage.open(path) as file:
                        digest = hashlib.sha256(file.read()).hexdigest()[:HASH_LENGTH]
                    if stamp is not None and not racy:
                        self._hashes[stamp] = digest
                versions[path] = digest
        return versions

    def versions(self):
        """Content hashes of the modules, computed once per process (with DEBUG
        on every call, or once per ``bundled.render_snapshot()``, so edited
        modules get a new version without a restart)."""
        if settings.DEBUG:
            from taflor_server import bundled

            return bundled.per_render(self, self._find)
        if self._versions is None:
            self._versions = self._find()
        return self._versions

    def url(self, path, versions=None):
        """The versioned static URL of a module (unversioned if it is unknown).
        ``versions`` reuses one ``versions()`` result for several URLs of a render."""
        url = static(path)
        version = (versions if versions is not None else self.versions()).get(path)
        return f"{url}?v={version}" if version else url

    def imports(self, versions=None):
        """The import map entries: each module's static URL to its versioned URL."""
        versions = versions if versions is not None else self.versions()
        return {
            static(path): f"{static(path)}?v={version}"
            for path, version in sorted(versions.items())
        }

    def reset(self):
        self._versions = None
        self._hashes.clear()


def _stamp(storage, path, now):
    """The ``bundled.file_stamp`` of a file in a storage that has local paths
    (else None: its hash is never reused), and whether it is racy at ``now``
    (then its hash isn't kept)."""
    from taflor_server import bundled

    try:
        file = storage.path(path)
        status = os.stat(file)
    except (NotImplementedError, OSError):
        return None, True
    return bundled.file_stamp(file, status), bundled.is_racy(file, status, now)


def _hash_asset(path):
    absolute = finders.find(path)
    if not absolute:
        return None
    with open(absolute, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()[:HASH_LENGTH]


def asset_url(path):
    """The versioned static URL of any static file, e.g. a stylesheet (unversioned if no finder
    knows it). Cached per process like the module versions."""
    if settings.DEBUG:
        version = _hash_asset(path)
    else:
        if path not in _asset_versions:
            _asset_versions[path] = _hash_asset(path)
        version = _asset_versions[path]
    url = static(path)
    return f"{url}?v={version}" if version else url


def reset_asset_versions():
    _asset_versions.clear()


@receiver(setting_changed)
def _reset_versions(*, setting, **kwargs):
    if setting.startswith("STATIC") or setting in ("INSTALLED_APPS", "DEBUG"):
        for module_set in _module_sets:
            module_set.reset()
        _asset_versions.clear()


# The dev harness modules are not collected in production.
MODULES = ModuleSet("table/js/", skipped=("table/js/dev/",))

module_versions = MODULES.versions
module_url = MODULES.url


#: The one core module a plugin may import, by this name (SPEC §7.1, §10.8).
API_SPECIFIER = "@taflor/api"
API_MODULE = "table/js/api/index.js"


def import_map(lock=None):
    """The page's import map: the core modules, ``@taflor/api``, the bundled
    plugins (``bundled.import_map``) and the installed plugins of ``lock`` (a
    game's ``locks.Lock``: their ``@plugin/<id>/<path>`` names), with an
    ``integrity`` section for the plugins' modules where there are any."""
    from taflor_server import bundled

    versions = MODULES.versions()
    plugins = bundled.import_map()
    imports = {
        **MODULES.imports(versions),
        API_SPECIFIER: MODULES.url(API_MODULE, versions),
        **plugins["imports"],
    }
    integrity = dict(plugins["integrity"])
    for _member, assets in lock.installed if lock is not None else ():
        imports.update(assets.imports)
        integrity.update(assets.integrity)
    result = {"imports": imports}
    if integrity:
        result["integrity"] = integrity
    return result


#: The table page's entry module: its static graph loads with the page.
MAIN_MODULE = "table/js/main.js"

_core_graphs = {}


def core_graph(start, versions=None):
    """The core modules ``start`` (a static path below ``table/js/``) loads by
    static imports, itself included: relative ones inside ``table/js/`` and
    ``@taflor/api``. Read from the sources once per process; with DEBUG once
    per state of the modules (their versions), so an edit counts at once.
    ``versions`` reuses one ``MODULES.versions()`` result."""
    from taflor_server import bundled

    known = versions if versions is not None else MODULES.versions()
    key = (start, tuple(sorted(known.items())) if settings.DEBUG else None)
    graph = _core_graphs.get(key)
    if graph is not None:
        return graph
    seen, queue = {start}, [start]
    while queue:
        current = queue.pop(0)
        absolute = finders.find(current)
        if not absolute:
            continue
        with open(absolute, encoding="utf-8", errors="replace") as file:
            specifiers = bundled.static_imports(file.read())
        for specifier in specifiers:
            if specifier == API_SPECIFIER:
                target = API_MODULE
            elif specifier.startswith(("./", "../")):
                target = posixpath.normpath(
                    posixpath.join(posixpath.dirname(current), specifier)
                )
            else:
                continue
            if target in known and target not in seen:
                seen.add(target)
                queue.append(target)
    if settings.DEBUG:
        # One state at a time: an edit replaces the graphs, it doesn't pile them
        # up. A concurrent render may prune the same ones.
        for old in [old for old in list(_core_graphs) if old[1] != key[1]]:
            _core_graphs.pop(old, None)
    graph = _core_graphs[key] = frozenset(seen)
    return graph


def plugin_core_preloads(imports_api=None):
    """The versioned URLs of the core modules the bundled plugins load through
    ``@taflor/api`` that the page's own graph (``main.js``) doesn't: without a
    ``modulepreload`` they would be found only once a plugin's module that
    imports ``@taflor/api`` has arrived. Empty when no plugin imports it
    (``imports_api``: that answer of a ``bundled.page_preloads()`` the caller
    has already)."""
    from taflor_server import bundled

    if imports_api is None:
        imports_api = bundled.page_preloads()["imports_api"]
    if not imports_api:
        return []
    versions = MODULES.versions()
    return [
        MODULES.url(path, versions)
        for path in sorted(
            core_graph(API_MODULE, versions) - core_graph(MAIN_MODULE, versions)
        )
    ]


@receiver(setting_changed)
def _reset_core_graphs(*, setting, **kwargs):
    _core_graphs.clear()


# The same escapes as Django's json_script, so the JSON cannot close the <script> element.
_JSON_SCRIPT_ESCAPES = {ord(">"): "\\u003E", ord("<"): "\\u003C", ord("&"): "\\u0026"}


def import_map_json(lock=None):
    """The import map (with ``lock``'s installed plugins) as JSON for a
    ``<script type="importmap">`` element."""
    return json.dumps(import_map(lock), sort_keys=True).translate(_JSON_SCRIPT_ESCAPES)
