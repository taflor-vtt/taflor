"""Staging and committing a checked plugin (SPEC §10.2): the "stage" and
"commit" steps of fetch → validate → stage → review → commit, and
``verify`` for ``taflor plugin verify``.

Everything lives below the plugin storage's root (``installs.storage``
``plugins_root()``, passed in as ``root``), so a commit is a rename on one
file system:

- ``stage`` writes a ``validate.Checked`` plugin into a new folder of
  ``<root>/.staging/``, file by file (never ``extractall``), adds
  ``.install.json`` and makes the files and folders read-only. The staged
  folder itself stays writable, because Linux needs that to move a folder
  to another parent.
- ``commit`` renames the staged folder to ``<root>/<id>/<version>/``, or
  ``<root>/g/<game>/<id>/<version>/`` for a game-scoped install (§10.5),
  once the review accepted it, and makes it read-only too. A version that
  is there already is refused: installed versions are immutable.
- ``discard`` removes a staged folder the review turned down, and ``sweep``
  what is left there from installs that never finished.
- ``verify`` hashes an installed plugin's files again and compares them
  with its ``.install.json``, ``verify_copies`` the gzip copies.
- ``uninstall`` removes the folder, and with it the gzip copies of its files
  that serving keeps in ``<root>/.compressed/`` (``compressed_of``).

``.install.json`` records the plugin, its tier and source, the archive's
sha256 and whether it was verified, every file's sha256, who installed it
and when. A dotfile is never a file of a plugin (``validate``), so it can't
come from the archive.

The caller serialises installs of one ``id@version`` (M2-8 holds a database
lock), so the check before the rename has no race to lose.
"""

import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from django.utils import timezone

STAGING_DIR = ".staging"
COMPRESSED_DIR = ".compressed"
GAMES_DIR = "g"
INSTALL_FILE = ".install.json"
INSTALL_FORMAT = 1

#: A game's key as a folder name (``Game.key``: a slug).
_GAME_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_READ_ONLY_FILE = 0o444
_READ_ONLY_DIR = 0o555
_OPEN_DIR = 0o755


class StagingError(Exception):
    """The plugin can't be staged, committed or verified."""


@dataclass(frozen=True)
class Staged:
    """A plugin written into ``<root>/.staging/``, waiting for the review."""

    path: Path
    checked: object  # validate.Checked
    record: dict


def stage(root, checked, *, source, installed_by=None, now=None):
    """Write ``checked`` (a ``validate.Checked``) into a new folder of
    ``<root>/.staging/`` with its ``.install.json``; ``Staged``.

    ``source`` is the source's description for ``PluginRecord.source``
    (``{"type": "github", "repo": …}``), ``installed_by`` the user's name or
    None for the operator's CLI."""
    root = Path(root)
    staging = root / STAGING_DIR
    staging.mkdir(parents=True, exist_ok=True)
    path = Path(
        tempfile.mkdtemp(prefix=f"{checked.id}@{checked.version}-", dir=staging)
    )
    try:
        hashes = {}
        for relative, content in checked.files.items():
            target = path.joinpath(*relative.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            _write_new(target, content)
            hashes[relative] = hashlib.sha256(content).hexdigest()
        record = {
            "format": INSTALL_FORMAT,
            "id": checked.id,
            "version": checked.version,
            "kind": checked.kind,
            "tier": checked.tier,
            "source": source,
            "sha256": checked.sha256,
            "verified": checked.verified,
            "files": hashes,
            "installed_by": installed_by,
            "installed_at": (now or timezone.now()).isoformat(),
        }
        _write_new(
            path / INSTALL_FILE,
            json.dumps(record, indent=2, sort_keys=True).encode() + b"\n",
        )
        _read_only(path, keep_top=True)
    except BaseException:
        _remove(path)
        raise
    return Staged(path=path, checked=checked, record=record)


def target_of(root, plugin_id, version, game=None):
    """Where ``plugin_id@version`` is installed: ``<root>/<id>/<version>/``,
    or ``<root>/g/<game>/<id>/<version>/`` for a game's install."""
    root = Path(root)
    if game is None:
        return root / plugin_id / version
    if not isinstance(game, str) or not _GAME_KEY_RE.match(game):
        raise StagingError(f"{game!r} is no game key")
    return root / GAMES_DIR / game / plugin_id / version


def compressed_of(root, plugin_id, version, game=None):
    """Where the gzip copies of the files of ``plugin_id@version`` are kept
    (``installs.serve``): the install folder's path below ``<root>/.compressed/``. They can
    be deleted at any time and are made again."""
    return target_of(Path(root) / COMPRESSED_DIR, plugin_id, version, game)


def commit(root, staged, *, game=None):
    """Move ``staged`` to its install folder (``target_of``) and make it
    read-only; the folder. ``StagingError`` when that version is installed
    already, which leaves ``staged`` as it was."""
    # The services' Staged names its plugin itself: a review that spans requests keeps it
    # without validation's ``Checked``.
    if getattr(staged, "plugin_id", None):
        plugin_id, version = staged.plugin_id, staged.version
    else:
        plugin_id, version = staged.checked.id, staged.checked.version
    target = target_of(root, plugin_id, version, game)
    if target.exists():
        raise StagingError(f"{plugin_id}@{version} is installed already")
    target.parent.mkdir(parents=True, exist_ok=True)
    # On the same file system (both below ``root``) the rename is atomic.
    os.rename(staged.path, target)
    os.chmod(target, _READ_ONLY_DIR)
    return target


def discard(staged):
    """Remove a staged plugin the review turned down."""
    _remove(Path(staged.path))


def sweep(root, *, keep, before):
    """Remove the entries of ``<root>/.staging/`` last changed before ``before`` (an aware
    datetime) whose names aren't in ``keep``: staged plugins whose review or job is gone. The
    names removed, sorted.

    A CLI ``taflor plugin install`` holds its staged folder without a job, so ``keep`` doesn't
    name it. Left at its [y/N] prompt for longer than the cutoff (``jobs.KEEP_STAGED``, a day),
    it loses the folder to the sweep, and the answer then fails. Running the install again is
    the fix."""
    staging = Path(root) / STAGING_DIR
    if not staging.is_dir():
        return []
    limit = before.timestamp()
    removed = []
    for entry in sorted(staging.iterdir()):
        if entry.name in keep:
            continue
        try:
            if entry.lstat().st_mtime >= limit:
                continue
            if entry.is_dir() and not entry.is_symlink():
                _remove(entry)
            else:
                entry.unlink()
        except FileNotFoundError:
            # Another process committed or discarded it meanwhile.
            continue
        removed.append(entry.name)
    return removed


def uninstall(root, plugin_id, version, game=None):
    """Remove the installed folder of ``plugin_id@version`` (``target_of``), read-only
    folders included, and the copies of its files. Nothing happens when it isn't there."""
    _remove(target_of(root, plugin_id, version, game))
    # A request may be writing one right now.
    shutil.rmtree(compressed_of(root, plugin_id, version, game), ignore_errors=True)


def verify(folder):
    """Hash an installed plugin's files again (``taflor plugin verify``):
    the problems, one line each, or [] when every file is as installed."""
    folder = Path(folder)
    try:
        record = json.loads((folder / INSTALL_FILE).read_text(encoding="utf-8"))
        expected = record["files"]
        if not isinstance(expected, dict):
            raise TypeError
    except (OSError, ValueError, KeyError, TypeError):
        return [f"{INSTALL_FILE} is missing or unreadable"]
    problems = []
    found = set()
    for file in sorted(folder.rglob("*")):
        relative = file.relative_to(folder).as_posix()
        if relative == INSTALL_FILE or (file.is_dir() and not file.is_symlink()):
            continue
        found.add(relative)
        if relative not in expected:
            problems.append(f"{relative}: not installed with the plugin")
        elif file.is_symlink() or not file.is_file():
            problems.append(f"{relative}: no regular file any more")
        elif hashlib.sha256(file.read_bytes()).hexdigest() != expected[relative]:
            problems.append(f"{relative}: changed since it was installed")
    for relative in sorted(set(expected) - found):
        problems.append(f"{relative}: missing")
    return problems


def verify_copies(folder, copies):
    """Unpack the gzip copies of an installed plugin's files (``compressed_of``) and compare
    them with its ``.install.json``: the problems, one line each."""
    try:
        record = json.loads((folder / INSTALL_FILE).read_text(encoding="utf-8"))
        expected = dict(record["files"])
    except (OSError, ValueError, KeyError, TypeError):
        return []  # ``verify`` says so
    problems = []
    for copy in sorted(copies.rglob("*.gz")):
        relative = copy.relative_to(copies).as_posix().removesuffix(".gz")
        try:
            with gzip.open(copy) as content:
                found = hashlib.file_digest(content, "sha256").hexdigest()
        except FileNotFoundError:
            continue  # uninstalled meanwhile
        except (OSError, EOFError, zlib.error):
            found = None
        if found != expected.get(relative):
            problems.append(
                f"{relative}: its compressed copy is not the file "
                f"(delete {copy}, and it is made again)"
            )
    return problems


def _write_new(target, content):
    """Write a file that must not exist yet, without following a link."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(target, flags, 0o644)
    with os.fdopen(descriptor, "wb") as file:
        file.write(content)


def _read_only(path, keep_top=False):
    """Files 0444 and folders 0555 below ``path``, deepest first; ``path``
    itself too unless ``keep_top``."""
    for directory, folders, files in os.walk(path, topdown=False):
        for name in files:
            os.chmod(os.path.join(directory, name), _READ_ONLY_FILE)
        for name in folders:
            os.chmod(os.path.join(directory, name), _READ_ONLY_DIR)
    if not keep_top:
        os.chmod(path, _READ_ONLY_DIR)


def _remove(path):
    """Remove ``path`` with its read-only folders."""
    if not path.exists():
        return
    for directory, folders, _files in os.walk(path):
        os.chmod(directory, _OPEN_DIR)
        for name in folders:
            child = os.path.join(directory, name)
            if not os.path.islink(child):
                os.chmod(child, _OPEN_DIR)
    shutil.rmtree(path)


def is_read_only(path):
    """Whether nobody may write ``path`` (its mode has no write bit)."""
    return not (os.stat(path).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
