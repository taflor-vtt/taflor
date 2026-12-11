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
- ``venv``: a link to the virtual environment the extensions and their dependencies are
  installed in, one of ``venvs/<id>/``. ``taflor.json`` there records the Python and Taflor
  versions and the lock it was built for. An install builds a new one in ``venvs/`` and points
  the link at it, so a running server keeps the one it started with (``use_venv``) until it
  restarts. A venv that no process uses any more is deleted (``prune_venvs``).
- ``safe-mode``: present while ``taflor safe-mode on`` is set, so the settings can see it
  without the database.
- ``blocked.json``: the wheels the signed registry index blocks as malware (SPEC §10.12),
  ``{sha256: {"id", "version", "reason", "at"}}``. ``ext_install.registry`` writes it when it
  accepts the index, under ``blocked_lock``. ``read_lock`` marks each lock entry with such a
  wheel ``blocked`` (any hash of its pinned line counts): it stays out of ``INSTALLED_APPS``
  and of the next venv, whatever its origin. A running server can't unload an extension, so
  it goes at the next start.

The settings call ``settings_apps`` before Django starts, so this module imports nothing of
Django. It adds the venv's site-packages after every other entry of ``sys.path``: the core's
packages come first and can't be shadowed by an extension's.

The UI and ``taflor extension`` write the lock (SPEC §2.1), never ``taflor.toml``.
"""

import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.machinery import PathFinder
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
#: The key ``read_lock`` adds to an entry whose wheel ``blocked.json`` lists, with that
#: listing's fields. Never written to the lock. Its presence blocks, even with no fields.
BLOCKED = "blocked"
PINNED_HASH = re.compile(r"--hash=sha256:([0-9A-Fa-f]{64})")


def extensions_dir(data_dir):
    return Path(data_dir) / "extensions"


def lock_path(data_dir):
    return extensions_dir(data_dir) / "extensions.lock"


def wheels_dir(data_dir):
    return extensions_dir(data_dir) / "wheels"


def venv_dir(data_dir):
    """The link to the current venv."""
    return extensions_dir(data_dir) / "venv"


def venvs_dir(data_dir):
    return extensions_dir(data_dir) / "venvs"


#: The file in each venv that a process using it holds a shared lock on.
IN_USE = ".in-use"
#: The venv this process uses (``use_venv``): its folder and the open file of its lock.
_used = None


def current_venv(data_dir):
    """The folder of the current venv (the link resolved), or None without one."""
    link = venv_dir(data_dir)
    if not link.exists():
        return None
    return Path(os.path.realpath(link))


def use_venv(data_dir, lock):
    """The site-packages of the current venv when it was built for this Python, this Taflor and
    ``lock``, else None. Holds a shared lock on it for the life of this process, so
    ``prune_venvs`` leaves it alone while a newer one takes its place."""
    global _used
    for _attempt in range(3):
        folder = current_venv(data_dir)
        if folder is None or not fits(folder, lock):
            return None
        if _used is not None and _used[0] == folder:
            return site_packages(folder)
        try:
            stream = open(folder / IN_USE, "a")  # noqa: SIM115 - held while the process lives
        except OSError:
            continue
        try:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            # prune_venvs is deleting it: the link points at a newer one by now.
            stream.close()
            continue
        if not (folder / "taflor.json").exists():
            stream.close()
            continue
        if _used is not None:
            _used[1].close()
        _used = (folder, stream)
        return site_packages(folder)
    return None


def release_venv():
    """Let go of the venv ``use_venv`` holds for this process, for a process that loads no
    more extension code: ``taflor serve``'s supervisor, so the venv it started with goes once
    hypercorn has moved on to a newer one."""
    global _used
    if _used is not None:
        _used[1].close()
        _used = None


def prune_venvs(data_dir):
    """Delete the venvs below ``venvs/`` that aren't current and that no process holds
    (``use_venv``). The names of those deleted."""
    current = current_venv(data_dir)
    folder = venvs_dir(data_dir)
    deleted = []
    if not folder.is_dir():
        return deleted
    for venv in folder.iterdir():
        if not venv.is_dir() or venv.is_symlink() or venv == current:
            continue
        try:
            stream = open(venv / IN_USE, "a")  # noqa: SIM115 - closed below
        except OSError:
            continue
        with stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                continue
            shutil.rmtree(venv, ignore_errors=True)
        deleted.append(venv.name)
    return deleted


def safe_mode_marker(data_dir):
    return extensions_dir(data_dir) / "safe-mode"


def blocked_path(data_dir):
    return extensions_dir(data_dir) / "blocked.json"


def read_blocked(data_dir):
    """``blocked.json``: ``{sha256: {"id", "version", "reason", "at"}}``, empty without one. One
    that can't be read blocks nothing, with a message on stderr."""
    path = blocked_path(data_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        sys.stderr.write(f"taflor: {path} can't be read: {error}\n")
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        sha256: fields
        for sha256, fields in data.items()
        if isinstance(sha256, str) and isinstance(fields, dict)
    }


@contextmanager
def blocked_lock(data_dir):
    """Hold ``blocked.lock`` for a read, change and write of ``blocked.json``: ``registry.block``
    and ``registry.forget`` run in different processes. Not the install pipeline's lock, so a
    block never waits for an install."""
    path = extensions_dir(data_dir) / "blocked.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def write_blocked(data_dir, blocked):
    """Write ``blocked.json`` atomically."""
    path = blocked_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".json.new")
    new.write_text(
        json.dumps(blocked, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(new, path)


def wheel_sha256(entry):
    """The sha256 of the entry's own wheel, for display: the built or downloaded one's, or the
    first of its pinned line. "" when it has none. A block matches ``wheel_hashes``."""
    if entry.get("sha256"):
        return entry["sha256"]
    marker = "--hash=sha256:"
    requirement = entry.get("requirement", "")
    if marker in requirement:
        return requirement.split(marker, 1)[1].split(" ", 1)[0][:64]
    return ""


def wheel_hashes(entry):
    """Every sha256 the entry's own wheel may have: the built or downloaded one's, and each
    hash of its pinned line. ``uv pip compile --generate-hashes`` writes one per wheel of the
    version, and ``--require-hashes`` installs any of them."""
    found = set()
    if entry.get("sha256"):
        found.add(entry["sha256"].lower())
    found.update(
        sha256.lower() for sha256 in PINNED_HASH.findall(entry.get("requirement", ""))
    )
    return found


def blocked_entry(entry, blocked):
    """The ``blocked.json`` fields of the entry's wheel, any of its hashes, or None."""
    return next(
        (
            blocked[sha256]
            for sha256 in sorted(wheel_hashes(entry))
            if sha256 in blocked
        ),
        None,
    )


def left_out(entry):
    """Whether a lock entry stays out of the venv and ``INSTALLED_APPS``: incompatible, or its
    wheel blocked."""
    return entry.get("status") == INCOMPATIBLE or BLOCKED in entry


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
    blocked = read_blocked(data_dir)
    if blocked:
        for entry in data["extensions"].values():
            if isinstance(entry, dict):
                fields = blocked_entry(entry, blocked)
                if fields is not None:
                    entry[BLOCKED] = fields
    return data


def write_lock(data_dir, lock):
    """Write the lock atomically (a new file, then a rename)."""
    path = lock_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".lock.new")
    lock = {
        **lock,
        "extensions": {
            app: {key: value for key, value in entry.items() if key != BLOCKED}
            for app, entry in lock["extensions"].items()
        },
    }
    new.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(new, path)


def content_hash(lock):
    """The sha256 of what the venv is built from: the entries' pins and the packages, not their
    statuses. A blocked entry counts as left out, so a block makes the venv unfit and the next
    ``taflor extension sync`` builds it without that wheel."""
    pins = {
        app: [entry.get("requirement"), entry.get("wheel"), entry.get("sha256")]
        for app, entry in sorted(lock.get("extensions", {}).items())
        if not left_out(entry)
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
    """Whether the current venv was built for this Python, this Taflor and ``lock``."""
    return fits(venv_dir(data_dir), lock)


def fits(venv, lock):
    """Whether the venv in the folder ``venv`` was built for this Python, this Taflor and
    ``lock``."""
    marker = read_marker(venv) or {}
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
    (§10.11). An incompatible entry of the lock stays out, and so does one whose wheel the
    registry blocks, whatever its origin. With ``SKIP_ENV`` set: none.

    Puts the venv's site-packages last on ``sys.path`` when the venv was built for this Python,
    this Taflor and this lock. An app that can't be found is left out with a message on stderr,
    so the instance still starts."""
    global LOADED
    environ = os.environ if environ is None else environ
    if environ.get(SKIP_ENV, "").strip().lower() in TRUE:
        return []
    apps, lock, safe = wanted(data_dir, config_path, environ)
    venv = venv_dir(data_dir)
    used = use_venv(data_dir, lock)
    if used is not None:
        add_to_path(used)
    elif lock["extensions"] and venv.exists():
        sys.stderr.write(
            f"taflor: {venv} was built for another Python, Taflor or extensions.lock, so it "
            "stays unused. `taflor extension sync` builds it again (the image does at start).\n"
        )
    found = []
    for app in dict.fromkeys(apps):
        if not importable(app):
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
    lock = read_lock(data_dir)
    apps = [app for app in enabled if BLOCKED not in lock["extensions"].get(app, {})]
    safe = safe_mode(data_dir, config_safe, environ)
    if not safe:
        for app, entry in lock["extensions"].items():
            if entry.get("origin") == ORIGIN_UI and not left_out(entry):
                apps.append(app)
    return list(dict.fromkeys(apps)), lock, safe


def importable(app, also=()):
    """Whether the top package of ``app`` is on ``sys.path``, or in the folders ``also``. Only
    looks, imports nothing."""
    top = app.split(".")[0]
    if top in sys.modules:
        return True
    return PathFinder.find_spec(top, [*sys.path, *map(str, also)]) is not None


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
