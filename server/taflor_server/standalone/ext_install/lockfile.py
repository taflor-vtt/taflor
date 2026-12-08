"""The server extensions a standalone instance installs (SPEC §9.5), as files in
``<TABLE_DATA_DIR>/extensions/`` (§2.3):

- ``extensions.lock``: what is installed, as JSON. One entry per extension, keyed by its Django
  app (the module ``INSTALLED_APPS`` names), with its source, what the source resolved to (the
  exact version, or the git commit), its wheel or pinned requirement with a sha256 hash, and
  ``status``: ``installed``, or ``incompatible`` with the reason in ``detail``. ``origin`` is
  ``ui`` for what ``taflor extension install`` (or, later, the management UI) put there,
  ``operator`` for an extension that ``[extensions.sources]`` of ``taflor.toml`` names.
  ``packages`` holds the extensions' dependencies, pinned with their hashes, and ``built_for``
  the Python and Taflor versions they were resolved for.
- ``wheels/``: the wheels built from git and path sources.
- ``venv/``: the virtual environment the extensions and their dependencies are installed in.
  ``venv/taflor.json`` records the Python and Taflor versions and the lock it was built for.
- ``safe-mode``: present while ``taflor safe-mode on`` is set, so the settings can see it
  without the database.

The settings call ``settings_apps`` before Django starts, so this module imports nothing of
Django. It adds the venv's site-packages after every other entry of ``sys.path``: the core's
packages come first and can't be shadowed by an extension's.

The UI and ``taflor extension`` write the lock (SPEC §2.1), never ``taflor.toml``.
"""

import hashlib
import json
import os
import sys
import tomllib
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

LOCK_FORMAT = 1
#: Set for the commands that must run whatever an extension does (``taflor safe-mode``,
#: ``doctor``, ``extension list`` and ``extension sync``) and for the tests: no extension goes
#: into ``INSTALLED_APPS`` and the venv stays off ``sys.path``. An extension that raises while
#: Django imports it, or in its ``ready()``, stops every other command (``cli``).
SKIP_ENV = "TAFLOR_EXTENSIONS_SKIP"
TRUE = {"1", "true", "yes", "on"}
FALSE = {"0", "false", "no", "off"}

ORIGIN_UI = "ui"
ORIGIN_OPERATOR = "operator"
INSTALLED = "installed"
INCOMPATIBLE = "incompatible"


def extensions_dir(data_dir):
    return Path(data_dir) / "extensions"


def lock_path(data_dir):
    return extensions_dir(data_dir) / "extensions.lock"


def wheels_dir(data_dir):
    return extensions_dir(data_dir) / "wheels"


def venv_dir(data_dir):
    return extensions_dir(data_dir) / "venv"


def safe_mode_marker(data_dir):
    return extensions_dir(data_dir) / "safe-mode"


def empty_lock():
    return {"format": LOCK_FORMAT, "extensions": {}, "packages": []}


def read_lock(data_dir):
    """The lock, or an empty one when there is none. A lock that can't be read is treated as
    empty, with a message on stderr: the instance starts without its extensions."""
    path = lock_path(data_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return empty_lock()
    except (OSError, ValueError) as error:
        sys.stderr.write(f"taflor: {path} can't be read, no extensions load: {error}\n")
        return empty_lock()
    if not isinstance(data, dict) or not isinstance(data.get("extensions"), dict):
        sys.stderr.write(
            f"taflor: {path} isn't an extensions lock, no extensions load\n"
        )
        return empty_lock()
    data.setdefault("packages", [])
    return data


def write_lock(data_dir, lock):
    """Write the lock atomically (a new file, then a rename)."""
    path = lock_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".lock.new")
    new.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(new, path)


def content_hash(lock):
    """The sha256 of what the venv is built from: the entries' pins and the packages, not their
    statuses."""
    pins = {
        app: [entry.get("requirement"), entry.get("wheel"), entry.get("sha256")]
        for app, entry in sorted(lock.get("extensions", {}).items())
        if entry.get("status") != INCOMPATIBLE
    }
    data = json.dumps(
        {"pins": pins, "packages": sorted(lock.get("packages", []))}, sort_keys=True
    )
    return hashlib.sha256(data.encode()).hexdigest()


def built_for():
    """The versions a venv is built for: this Python's and the core's."""
    return {"python": python_version(), "core": core_version()}


def core_version():
    from taflor_server import __version__

    return __version__


def venv_fits(data_dir, lock):
    """Whether the venv was built for this Python, this Taflor and ``lock``."""
    marker = read_marker(venv_dir(data_dir)) or {}
    return (
        marker.get("python") == python_version()
        and marker.get("core") == core_version()
        and marker.get("lock") == content_hash(lock)
    )


def site_packages(venv):
    """The site-packages folder of the venv ``venv`` for this Python."""
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    return Path(venv) / "lib" / version / "site-packages"


def python_version():
    return ".".join(map(str, sys.version_info[:3]))


def read_marker(venv):
    try:
        return json.loads((Path(venv) / "taflor.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def operator_extensions(config_path):
    """``[extensions]`` and ``[security] safe_mode`` of ``taflor.toml`` and its preset, read
    without Django: ``(enabled, sources, safe_mode)``, with ``safe_mode`` None when the file
    doesn't set it. A file that doesn't parse gives nothing here: the operator file's own check
    stops the start with its line."""
    from_file = {}
    try:
        data = tomllib.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], {}, None
    preset = (data.get("setup") or {}).get("preset")
    if isinstance(preset, str) and preset.isidentifier():
        preset_path = (
            Path(__file__).resolve().parent.parent / "presets" / f"{preset}.toml"
        )
        try:
            from_file = tomllib.loads(preset_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            from_file = {}
    for section, table in data.items():
        if isinstance(table, dict):
            from_file.setdefault(section, {}).update(table)
    extensions = from_file.get("extensions") or {}
    enabled = extensions.get("enabled") or []
    sources = extensions.get("sources") or {}
    if not isinstance(enabled, list):
        enabled = []
    if not isinstance(sources, dict):
        sources = {}
    safe = (from_file.get("security") or {}).get("safe_mode")
    if not isinstance(safe, bool):
        safe = None
    return (
        [app for app in enabled if isinstance(app, str)],
        {app: source for app, source in sources.items() if isinstance(source, str)},
        safe,
    )


def safe_mode(data_dir, config_safe, environ):
    """Whether safe mode leaves the lock's extensions out (§10.11), in the order
    ``security.safe_mode`` counts: the environment, then ``taflor.toml`` (``config_safe``, None
    when it doesn't set it), then the database, which ``taflor safe-mode`` and the Security
    screen write and the marker file mirrors (``records.keep_safe_mode_marker``)."""
    for name in ("TAFLOR_SECURITY_SAFE_MODE", "TABLE_SAFE_MODE"):
        value = environ.get(name, "").strip().lower()
        if value in TRUE:
            return True
        if value in FALSE:
            return False
    if config_safe is not None:
        return config_safe
    return safe_mode_marker(data_dir).exists()


def settings_apps(data_dir, config_path, environ=None):
    """The apps of the server extensions for ``INSTALLED_APPS``: those ``[extensions] enabled``
    of ``taflor.toml`` names, then those of the lock the UI installed, unless safe mode is on
    (§10.11). An incompatible entry of the lock stays out. With ``SKIP_ENV`` set: none.

    Puts the venv's site-packages last on ``sys.path`` when the venv was built for this Python,
    this Taflor and this lock. An app that can't be found is left out with a message on stderr,
    so the instance still starts."""
    global LOADED
    environ = os.environ if environ is None else environ
    if environ.get(SKIP_ENV, "").strip().lower() in TRUE:
        return []
    apps, lock, safe = wanted(data_dir, config_path, environ)
    venv = venv_dir(data_dir)
    if venv_fits(data_dir, lock):
        add_to_path(site_packages(venv))
    elif lock["extensions"] and venv.exists():
        sys.stderr.write(
            f"taflor: {venv} was built for another Python, Taflor or extensions.lock, so it "
            "stays unused. `taflor extension sync` builds it again (the image does at start).\n"
        )
    found = []
    for app in dict.fromkeys(apps):
        if find_spec(app.split(".")[0]) is None:
            sys.stderr.write(
                f"taflor: the server extension {app} can't be imported and is left out. "
                "`taflor extension list` shows its state.\n"
            )
            continue
        found.append(app)
    LOADED = Loaded(found, lock, safe)
    return found


@dataclass(frozen=True)
class Loaded:
    """What this process loaded at its start: the extensions' ``apps``, the ``lock`` they came
    from, and whether ``safe`` mode left the lock's out. ``restart.pending_changes`` compares it
    with ``wanted`` now."""

    apps: list
    lock: dict
    safe: bool


#: The ``Loaded`` of this process, None when ``settings_apps`` didn't run or skipped.
LOADED = None


def wanted(data_dir, config_path, environ):
    """``(apps, lock, safe)``: the apps a start would load now, before the check that each can
    be imported, the lock read, and whether safe mode is on. No side effects."""
    enabled, _sources, config_safe = operator_extensions(config_path)
    apps = list(enabled)
    lock = read_lock(data_dir)
    safe = safe_mode(data_dir, config_safe, environ)
    if not safe:
        for app, entry in lock["extensions"].items():
            if entry.get("origin") == ORIGIN_UI and entry.get("status") != INCOMPATIBLE:
                apps.append(app)
    return list(dict.fromkeys(apps)), lock, safe


def add_to_path(folder):
    """``folder`` at the end of ``sys.path``, once. Without its ``.pth`` files: those run code
    at every start of every process (uv writes one into each venv), and the core needs none."""
    folder = str(folder)
    if folder not in sys.path and Path(folder).is_dir():
        sys.path.append(folder)


def write_safe_mode(data_dir, on):
    """Set or clear the safe-mode marker, which the settings read at the next start."""
    marker = safe_mode_marker(data_dir)
    if on:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("on\n", encoding="utf-8")
    else:
        marker.unlink(missing_ok=True)
