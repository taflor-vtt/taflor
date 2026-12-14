"""The rule for the queue (README.md, "The queue"): which changes of the submission service's
branch ``pending`` go into main without a maintainer.

The service pushes every acceptance to ``pending`` in the queue repository, never to main. The
promote workflow moves main forward to ``pending`` when ``check`` finds nothing: every changed
file is a listed plugin's ``plugins/<id>.toml``, its listing fields are unchanged, its listed
versions are unchanged, and it only adds versions of tier T0 to T2 whose download is a release
asset of the listing's source repository (``<source>/releases/download/``, as on Forgejo and
GitHub). Other URLs below a repository also serve files that people without write access put
there, such as issue attachments and the commits of pull requests. Anything else, a new listing, a T3 version, a server extension, a
changed owner or a changed old version, waits for the maintainer's merge.

``problems`` works on texts, ``check`` reads them from git. Both need only the standard library.
"""

import re
import subprocess
from urllib.parse import unquote

from . import entries

#: The tiers that go into main without a maintainer: T0 to T2.
AUTO_TIERS = ("content", "skin", "iframe")

PLUGIN_LISTING = re.compile(r"plugins/([a-z0-9][a-z0-9-]{1,31})\.toml")
REGULAR_FILE = "100644"
NO_FILE = "000000"


def problems(changes):
    """Why the changes may not go into main without a maintainer: one line each, empty when they
    may. ``changes`` holds ``(path, old, new)``: the file's text in main and in pending, None
    where it doesn't exist."""
    found = []
    for path, old, new in changes:
        found.extend(_change_problems(path, old, new))
    return found


def _change_problems(path, old, new):
    if path.startswith("extensions/"):
        return [f"{path}: a server extension, which the maintainer merges"]
    match = PLUGIN_LISTING.fullmatch(path)
    if not match:
        return [f"{path}: not a plugin listing"]
    if old is None:
        return [f"{path}: a new listing"]
    if new is None:
        return [f"{path}: removes the listing"]
    try:
        before, after = entries.loads(old), entries.loads(new)
    except ValueError as error:
        return [f"{path}: no TOML: {error}"]
    found = [f"{path}: {problem}" for problem in entries.problems(after, section="plugins", id=match[1])]
    if found:
        return found
    if entries.dump(after) != new:
        return [f"{path}: not in the registry's layout"]
    fields = sorted(key for key in (set(before) | set(after)) - {"versions"} if before.get(key) != after.get(key))
    if fields:
        return [f"{path}: changes the listing's {', '.join(fields)}"]
    if before.get("status") == "blocked":
        return [f"{path}: the listing is blocked"]
    old_versions = _by_number(before)
    new_versions = _by_number(after)
    for number, version in old_versions.items():
        if number not in new_versions:
            found.append(f"{path}: removes version {number}")
        elif new_versions[number] != version:
            found.append(f"{path}: changes version {number}")
    added = [version for number, version in new_versions.items() if number not in old_versions]
    if not added and not found:
        found.append(f"{path}: adds no version")
    for version in added:
        where = f"{path}: version {version['version']}"
        if version.get("tier") not in AUTO_TIERS:
            found.append(f"{where}: tier {version.get('tier')} (T3), which the maintainer reviews")
        if version.get("status", "stable") != "stable":
            found.append(f"{where}: added as {version['status']}")
        problem = release_asset_problem(version["download"], after["source"])
        if problem:
            found.append(f"{where}: {problem}")
    return found


#: A release tag or asset name, percent-decoded: plain ASCII, so no ``/``, ``\\``, ``%``, no
#: space or control character, and no look-alike of a dot.
RELEASE_SEGMENT = re.compile(r"[A-Za-z0-9._@+~-]+")


def release_asset_problem(download, source):
    """Why ``download`` is no release asset of the repository ``source``, or None when it is
    one: ``<source>/releases/download/<tag>/<file>``, exactly two segments after the prefix.
    Each segment, percent-decoded, is plain ASCII (``RELEASE_SEGMENT``) and neither ``.`` nor
    ``..``, so the path can't climb out of the release however the server resolves it. ``%40``
    in a tag such as ``sea%401.2.0`` is fine. No query and no fragment."""
    prefix = source.rstrip("/") + "/releases/download/"
    wrong = f"the download is no release asset of the source repository ({prefix}<tag>/<file>)"
    if not isinstance(download, str) or not download.startswith(prefix):
        return wrong
    if "?" in download or "#" in download:
        return f"{wrong}: no query or fragment"
    segments = download[len(prefix) :].split("/")
    if len(segments) != 2:
        return wrong
    for segment in segments:
        name = unquote(segment)
        if name in (".", "..") or not RELEASE_SEGMENT.fullmatch(name):
            return f"{wrong}: {segment!r} is no plain path segment"
    return None


def _by_number(data):
    versions = data.get("versions", [])
    if not isinstance(versions, list):
        return {}
    return {
        version.get("version"): version
        for version in versions
        if isinstance(version, dict) and isinstance(version.get("version"), str)
    }


# Reading the changes from git


def _git(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        check=check,
        timeout=120,
    )


def is_ancestor(repo, base, head):
    return _git(repo, "merge-base", "--is-ancestor", base, head, check=False).returncode == 0


def text_at(repo, ref, path):
    """The file ``path`` at ``ref`` as text, None where it doesn't exist or isn't UTF-8."""
    done = _git(repo, "show", f"{ref}:{path}", check=False)
    if done.returncode != 0:
        return None
    try:
        return done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def check(repo, base, head):
    """``(changed, problems)`` for moving ``base`` (main) to ``head`` (pending) in the git
    repository ``repo``: the changed paths, and why the move waits for the maintainer (empty
    when it may go ahead). ``head`` must contain ``base``, so main can fast-forward."""
    if not is_ancestor(repo, base, head):
        return [], ["pending doesn't contain main's newest commit, so main can't fast-forward to it"]
    raw = _git(repo, "diff", "--raw", "-z", "--no-renames", "--no-abbrev", base, head).stdout
    fields = raw.decode("utf-8", "surrogateescape").split("\0")
    changed, found, changes = [], [], []
    # ":<old mode> <new mode> <old sha> <new sha> <status>", then the path.
    for header, path in zip(fields[0::2], fields[1::2], strict=False):
        if not header.startswith(":"):
            continue
        old_mode, new_mode = header[1:].split()[:2]
        changed.append(path)
        if not PLUGIN_LISTING.fullmatch(path):
            # Refused by its path alone, whatever it holds.
            changes.append((path, None, None))
            continue
        if old_mode not in (REGULAR_FILE, NO_FILE) or new_mode not in (REGULAR_FILE, NO_FILE):
            found.append(f"{path}: not a regular file")
            continue
        old = text_at(repo, base, path) if old_mode != NO_FILE else None
        new = text_at(repo, head, path) if new_mode != NO_FILE else None
        if (old is None and old_mode != NO_FILE) or (new is None and new_mode != NO_FILE):
            found.append(f"{path}: not UTF-8 text")
            continue
        changes.append((path, old, new))
    found.extend(problems(changes))
    return changed, found
