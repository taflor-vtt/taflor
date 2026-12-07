"""Ids of the path styles, markers and motions the table client draws.

The server's whitelist for ``data.style``, ``data.start``/``data.end`` and
``data.motion`` of a ``path`` object (``protocol.path_data``): the names the
bundled plugins contribute to the client's ``pathStyles``, ``pathMarkers``
and ``pathMotions`` registries (the ``paths`` plugin, SPEC §7.16 row 5, and
sea-pack's sea entries), and the core's fallbacks
(motions ``none`` and ``own``, marker ``none``); its client side is
``static/table/js/objects/pathStyles.js``, ``pathMotions.js`` and
``pathExtras.js``. ``tests/test_paths.py`` pins the lists.

Each list is derived once per bundle of plugins (``bundled.derived``): the
manifests don't change after discovery, and a test's ``bundled.using`` gets
its own. A game whose lock has installed plugins (``locks.using``) adds
theirs, computed per call. ``PATH_STYLES``, ``PATH_MARKERS`` and ``PATH_MOTIONS`` are read when
used (module ``__getattr__``), so they follow the bundled plugins.
"""

# The core's entries before the bundled plugins' ids, in the client's menu
# order.
CORE_PATH_STYLES = ()
CORE_PATH_MOTIONS = ("none", "own")
CORE_PATH_MARKERS = ("none",)


def _ids(registry, core):
    from taflor_server import bundled, locks

    def compute():
        names = [*core]
        names += (name for name in locks.ids(registry) if name not in names)
        return tuple(names)

    lock = locks.current()
    if lock is not None and not lock.is_default:
        # A game with installed plugins: their names too (``locks.ids``).
        return compute()
    return bundled.derived(("path_styles", registry), compute)


def path_styles():
    """The path styles: the bundled plugins'."""
    return _ids("pathStyles", CORE_PATH_STYLES)


def path_motions():
    """The motions: none and own, then the bundled plugins'."""
    return _ids("pathMotions", CORE_PATH_MOTIONS)


def path_markers():
    """The end markers: none, then the bundled plugins'."""
    return _ids("pathMarkers", CORE_PATH_MARKERS)


_LISTS = {
    "PATH_STYLES": path_styles,
    "PATH_MOTIONS": path_motions,
    "PATH_MARKERS": path_markers,
}


def __getattr__(name):
    if name in _LISTS:
        return _LISTS[name]()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
