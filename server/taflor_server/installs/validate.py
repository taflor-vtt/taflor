"""Validation of a plugin to install (SPEC §10.2) and its computed tier
(§10.4): the "validate" step of fetch → validate → stage → review → commit.

A source (``installs.sources``) gives either an archive's bytes or a folder.
``read_zip`` and ``read_folder`` turn them into the plugin's files, a dict
of relative POSIX paths to bytes, after the archive limits and path rules:

- an archive of at most ``Limits.max_archive_bytes`` (``max_archive_mb``),
  at most 200 MB unpacked, 2,000 entries and a compression ratio of 100 per
  entry. Entries are read one by one, each up to the size it declares,
  never with ``extractall``;
- paths in NFC; absolute paths, ``..``, ``.``, empty parts, backslashes,
  drive letters, NUL and control characters are refused, so are symlinks,
  hardlinks, devices, encrypted entries, duplicates and paths that collide
  when case is folded (``Foo.svg`` next to ``foo.svg``);
- one top folder that holds everything is stripped (a GitHub source archive
  has ``<repo>-<tag>/``);
- dotfiles and dot folders (``.gitignore``, ``.github/``) are no part of the
  plugin, as for the bundled plugins (``bundled.hidden``): they count
  against the limits and path rules and are left out after that.

``check`` then checks the files and returns a ``Checked`` for the review,
or raises ``InvalidPlugin`` with every error, one line each:

- ``table-plugin.json`` at the root, valid (``manifests.check_manifest``),
  its ``id`` the folder's name where there is one, its ``api`` range taking
  this server's plugin API and its ``protocol`` list naming this server's
  protocol. The ranges of ``requires``, ``recommends`` and ``conflicts``
  must parse (``installs.semver``);
- every path the manifest names is a file of the plugin of the right type,
  and ``sheets`` need ``frames`` and point into it;
- the data files: a ``contributes`` data file is a JSON object of declared
  short names whose defs match their registry's schema
  (``manifests.check_content_data``, the protocol's
  ``content/v1/<registry>.json``, which the client's checks agree with),
  ``dataSchema``, ``settings`` and the ``messages`` schemas are JSON Schemas
  (draft 2020-12), a ``labels`` file is a flat object of texts, every other
  ``json`` file is JSON;
- a system's parts and a client plugin's ``plugin-state`` types (``system_problems``;
  the manifest's schema already keeps ``types`` other than ``plugin-state``, ``dice`` and
  ``extends`` to kind ``system``, and a client plugin's ``migrations`` to its
  ``plugin-state`` types): every type's schema is a JSON Schema within the document-schema limits
  (``documents.schemas.SCHEMA_LIMITS``, with ``x-taflor-limited`` allowed), its
  ``token`` pointers name places the schema declares, and ``migrations`` has exactly one
  entry, in order, for every schema version from 2 up to each type's ``schemaVersion``.
  The ``dice`` spec is checked by the manifest's schema;
- every SVG passes ``svg_problems``, a lint (the boundary is that plugin
  SVG is never inlined, §10.2);
- the tier is computed from the contents (``tier_of``), the files must be
  of the types that tier allows (``FILE_TYPES``), and a ``csp`` needs T2
  (``frame-src`` only) or T3;
- the hash: an archive's sha256, or a folder's tree hash
  (``bundled.sources_digest``). With an expected sha256 (a catalogue or
  manifest URL) it must match and the install is verified, without one it
  is unverified (trust on first use);
- immutability: the caller passes ``installed_sha256``, which answers the
  sha256 of the same ``id@version`` already installed in the namespace
  (the instance, or one game), or None. Other bytes are refused. A version
  with build metadata (``1.0.0+b``) is refused, since semver ignores the
  build part and two builds of one version would pass for one.

For a code plugin the review shows how many modules its entry's static
import graph loads (``bundled.module_graph``), with a warning above 10.

The error lines are for admins and plugin authors, in the active language
(gettext). What a library says inside them (the zip module, the JSON parser,
JSON Schema) stays in English. ``InvalidPlugin`` keeps the first
``MAX_ERRORS`` of them and counts the rest, and a registry data file over
``MAX_DATA_FILE_BYTES`` is refused before it is parsed.
"""

import hashlib
import io
import json
import math
import posixpath
import re
import stat
import unicodedata
import xml.etree.ElementTree as ElementTree
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

import taflor_protocol
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from taflor_server import bundled, manifests, plugin_kinds, protocol
from taflor_server.installs import semver

#: The trust tiers (§10.4) from T0 to T3, by the words of the ``allow_tiers``
#: setting (§10.10; ``installs.policy`` has the same words).
TIER_CONTENT = "content"
TIER_SKIN = "skin"
TIER_IFRAME = "iframe"
TIER_MODULE = "module"
TIERS = (TIER_CONTENT, TIER_SKIN, TIER_IFRAME, TIER_MODULE)

MB = 1024 * 1024

#: The file types (suffixes, lower case) each tier allows (§10.2), on top of
#: the tiers below. T2's ``html``, ``js`` and ``mjs`` only inside the
#: ``frames`` directory, T3's ``js``, ``mjs`` and ``map`` outside it.
FILE_TYPES = {
    TIER_CONTENT: frozenset(
        {
            "json",
            "svg",
            "png",
            "webp",
            "jpg",
            "avif",
            "woff2",
            "glb",
            "gltf",
            "bin",
            "ogg",
            "mp3",
            "webm",
            "md",
            "txt",
        }
    ),
    TIER_SKIN: frozenset({"css"}),
    TIER_IFRAME: frozenset({"html", "js", "mjs"}),
    TIER_MODULE: frozenset({"js", "mjs", "map"}),
}
#: Code the server would run: refused at once (that is a server extension, §9).
PYTHON_TYPES = frozenset({"py", "pyc", "pyo", "pyw", "pyz", "pyi", "pth"})
SCRIPT_TYPES = frozenset({"js", "mjs"})
#: More modules than this in an entry's static graph get a warning (§10.5).
MODULE_WARNING = 10

#: The error lines ``InvalidPlugin`` keeps: a file with thousands of bad defs
#: would bury the first reasons.
MAX_ERRORS = 50
#: The largest ``contributes`` data file, refused before it is parsed.
MAX_DATA_FILE_BYTES = 1 * MB

#: A short name (§7.3): a registry entry's or a data file's key.
SHORT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True)
class Limits:
    """The archive limits (§10.2); ``max_archive_bytes`` comes from the
    ``max_archive_mb`` setting (``Limits.of``)."""

    max_archive_bytes: int = 50 * MB
    max_unpacked_bytes: int = 200 * MB
    max_entries: int = 2000
    max_ratio: int = 100

    @classmethod
    def of(cls, max_archive_mb):
        """The default limits with ``max_archive_mb`` (§10.10)."""
        return cls(max_archive_bytes=int(max_archive_mb) * MB)


class InvalidPlugin(Exception):
    """The plugin can't be installed; ``errors`` has one line per reason, at most
    ``MAX_ERRORS`` and a last line that counts the others."""

    def __init__(self, errors):
        errors = list(errors)
        if len(errors) > MAX_ERRORS:
            more = len(errors) - MAX_ERRORS
            errors = errors[:MAX_ERRORS] + [
                ngettext("and %(count)s more", "and %(count)s more", more)
                % {"count": more}
            ]
        self.errors = errors
        super().__init__("\n".join(self.errors))


@dataclass(frozen=True)
class Checked:
    """A plugin that passed ``check``: what the review shows and staging
    writes. ``files`` is read-only."""

    manifest: dict
    tier: str
    files: MappingProxyType
    #: The archive's sha256, or the folder's tree hash.
    sha256: str
    #: Whether ``sha256`` matched a value the source gave (§10.2).
    verified: bool
    #: The entry's static module graph (paths), the entry first; () without one.
    modules: tuple = ()
    warnings: tuple = field(default=())

    @property
    def id(self):
        return self.manifest["id"]

    @property
    def version(self):
        return self.manifest["version"]

    @property
    def kind(self):
        return self.manifest["kind"]

    @property
    def size(self):
        """The unpacked size in bytes."""
        return sum(len(content) for content in self.files.values())


def sha256_of(data):
    """The hex sha256 of ``data``."""
    return hashlib.sha256(data).hexdigest()


def tree_sha256(files):
    """The hash of a folder's files (``bundled.sources_digest``): the
    version identity of a local folder (§10.1)."""
    return bundled.sources_digest(
        sorted(files.items(), key=lambda pair: pair[0].encode())
    )


# ---------------------------------------------------------------- reading


def read_zip(data, limits=Limits()):
    """The plugin's files in the zip archive ``data`` (bytes), after the
    archive limits and path rules; ``InvalidPlugin`` otherwise."""
    if len(data) > limits.max_archive_bytes:
        raise InvalidPlugin(
            [
                _("the archive has %(size)s, more than the %(limit)s allowed")
                % {"size": _size(len(data)), "limit": _size(limits.max_archive_bytes)}
            ]
        )
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = archive.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, EOFError) as error:
        raise InvalidPlugin(
            [_("the archive is no zip file (%(error)s)") % {"error": error}]
        ) from None
    if len(infos) > limits.max_entries:
        raise InvalidPlugin(
            [
                _("the archive has %(count)s entries, more than the %(limit)s allowed")
                % {"count": len(infos), "limit": limits.max_entries}
            ]
        )
    errors, entries = [], []
    declared = 0
    for info in infos:
        name = info.filename
        problem = _path_problem(name.rstrip("/") if info.is_dir() else name)
        problem = problem or _entry_problem(info, limits)
        if problem:
            errors.append(_line(_shown(name), problem))
            continue
        declared += info.file_size
        entries.append(info)
    if declared > limits.max_unpacked_bytes:
        errors.append(
            _("the archive unpacks to %(size)s, more than the %(limit)s allowed")
            % {"size": _size(declared), "limit": _size(limits.max_unpacked_bytes)}
        )
    if errors:
        raise InvalidPlugin(errors)
    files, directories, unpacked = {}, set(), 0
    for info in entries:
        path = _normal(info.filename.rstrip("/"))
        if info.is_dir():
            directories.add(path)
            continue
        content = _read_entry(archive, info, errors)
        if content is None:
            continue
        unpacked += len(content)
        if unpacked > limits.max_unpacked_bytes:
            raise InvalidPlugin(
                [
                    _("the archive unpacks to more than %(limit)s")
                    % {"limit": _size(limits.max_unpacked_bytes)}
                ]
            )
        files.setdefault(path, []).append(content)
    if errors:
        raise InvalidPlugin(errors)
    return _tree(files, directories)


def read_folder(folder, limits=Limits()):
    """The plugin's files in ``folder`` (a local folder source), after the
    same limits and path rules as an archive's entries; ``InvalidPlugin``
    otherwise. Symlinks, hardlinks and devices are refused, not followed."""
    folder = Path(folder)
    if folder.is_symlink() or not folder.is_dir():
        raise InvalidPlugin([_("%(folder)s is no folder") % {"folder": folder}])
    errors, files, directories = [], {}, set()
    count = total = 0
    pending = [(folder, "")]
    while pending:
        directory, prefix = pending.pop()
        try:
            children = sorted(Path(directory).iterdir())
        except OSError as error:
            errors.append(
                _("%(path)s: can't be read (%(error)s)")
                % {"path": prefix or ".", "error": error.strerror}
            )
            continue
        for child in children:
            count += 1
            if count > limits.max_entries:
                raise InvalidPlugin(
                    [
                        _("the folder has more than the %(limit)s entries allowed")
                        % {"limit": limits.max_entries}
                    ]
                )
            name = f"{prefix}{child.name}"
            problem = _path_problem(name)
            status = child.lstat()
            if problem is None:
                if stat.S_ISLNK(status.st_mode):
                    problem = _("a symlink")
                elif stat.S_ISDIR(status.st_mode):
                    directories.add(_normal(name))
                    pending.append((child, f"{name}/"))
                    continue
                elif not stat.S_ISREG(status.st_mode):
                    problem = _("a device or other special file")
                elif status.st_nlink > 1:
                    problem = _("a hardlink")
            if problem:
                errors.append(_line(_shown(name), problem))
                continue
            total += status.st_size
            if total > limits.max_unpacked_bytes:
                raise InvalidPlugin(
                    [
                        _("the folder holds more than %(limit)s")
                        % {"limit": _size(limits.max_unpacked_bytes)}
                    ]
                )
            files.setdefault(_normal(name), []).append(child.read_bytes())
    if errors:
        raise InvalidPlugin(errors)
    return _tree(files, directories)


def _path_problem(name):
    """Why the path ``name`` of an entry is refused, or None."""
    if not name:
        return _("an empty path")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        return _("a NUL or control character in the path")
    if any(0xD800 <= ord(char) <= 0xDFFF for char in name):
        return _("a path that is no UTF-8")
    if "\\" in name:
        return _("a backslash in the path")
    if name.startswith("/"):
        return _("an absolute path")
    if _DRIVE_RE.match(name):
        return _("a drive letter in the path")
    parts = name.split("/")
    if ".." in parts:
        return _("'..' in the path")
    if "." in parts or "" in parts:
        return _("an empty or '.' part in the path")
    return None


def _entry_problem(info, limits):
    """Why the zip entry ``info`` is refused, or None."""
    mode = info.external_attr >> 16
    kind = stat.S_IFMT(mode)
    if kind == stat.S_IFLNK:
        return _("a symlink")
    if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
        return _("a device or other special file")
    if info.flag_bits & 0x1:
        return _("an encrypted entry")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        return _("a compression other than stored or deflate")
    if info.is_dir():
        return None
    if info.file_size > limits.max_ratio * max(info.compress_size, 1):
        return _(
            "unpacks %(ratio)s times its packed size, more than the %(limit)s allowed"
        ) % {
            "ratio": f"{info.file_size / max(info.compress_size, 1):.0f}",
            "limit": limits.max_ratio,
        }
    return None


def _read_entry(archive, info, errors):
    """The bytes of a file entry, read up to its declared size: an entry
    that holds more is refused (its sizes lie)."""
    try:
        with archive.open(info) as entry:
            content = entry.read(info.file_size + 1)
    except (zipfile.BadZipFile, OSError, EOFError, ValueError) as error:
        errors.append(
            _("%(path)s: can't be unpacked (%(error)s)")
            % {"path": _shown(info.filename), "error": error}
        )
        return None
    if len(content) != info.file_size:
        errors.append(
            _("%(path)s: holds other than the size it declares")
            % {"path": _shown(info.filename)}
        )
        return None
    return content


def _normal(name):
    return unicodedata.normalize("NFC", name)


#: The rules of an archive's entries, for the other readers of untrusted zip files (the game
#: import, ``transfer.archive``): why a path or an entry is refused, or None.
path_problem = _path_problem
entry_problem = _entry_problem


def _tree(found, directories):
    """The plugin's files from ``{path: [contents]}``: duplicates and case
    collisions refused, one top folder stripped, dotfiles left out."""
    errors = []
    for path, contents in found.items():
        if len(contents) > 1:
            errors.append(
                _("%(path)s: in the archive %(count)s times")
                % {"path": _shown(path), "count": len(contents)}
            )
    paths = sorted(found)
    # Every folder a path implies, so Foo/a.svg and foo/b.svg collide too.
    directories = set(directories)
    for path in paths:
        parent = posixpath.dirname(path)
        while parent:
            directories.add(parent)
            parent = posixpath.dirname(parent)
    folded = {}
    for path in [*paths, *sorted(directories - set(paths))]:
        folded.setdefault(path.casefold(), set()).add(path)
    for names in folded.values():
        if len(names) > 1:
            errors.append(
                _("paths that differ only in case: %(paths)s")
                % {"paths": ", ".join(sorted(map(_shown, names)))}
            )
    for path in paths:
        parent = posixpath.dirname(path)
        while parent:
            if parent in found:
                errors.append(
                    _("%(path)s: both a file and a folder") % {"path": _shown(parent)}
                )
            parent = posixpath.dirname(parent)
    if errors:
        raise InvalidPlugin(sorted(set(errors)))
    files = {path: contents[0] for path, contents in found.items()}
    tops = {path.split("/", 1)[0] for path in files}
    if (
        len(tops) == 1
        and manifests.MANIFEST_FILE not in files
        and all("/" in path for path in files)
    ):
        (top,) = tops
        files = {path[len(top) + 1 :]: content for path, content in files.items()}
    return {
        path: files[path]
        for path in sorted(files, key=str.encode)
        if not bundled.hidden(path.split("/"))
    }


def _shown(name):
    """A path as an error line shows it: control characters escaped."""
    return repr(name)[1:-1] if not name.isprintable() else name


def _size(count):
    if count >= MB:
        return _("%(size)s MB") % {"size": f"{count / MB:.1f}"}
    return ngettext("%(count)s byte", "%(count)s bytes", count) % {"count": count}


def _line(where, problem):
    """One error line: where (a path, a field) and what is wrong there."""
    return _("%(where)s: %(problem)s") % {"where": where, "problem": problem}


def _field(field_name, file, problem):
    """One error line about a field of a file (``api in table-plugin.json: …``)."""
    return _("%(field)s in %(file)s: %(problem)s") % {
        "field": field_name,
        "file": file,
        "problem": problem,
    }


# ---------------------------------------------------------------- checking


def check(
    files,
    *,
    folder_name=None,
    archive_sha256=None,
    expected_sha256=None,
    installed_sha256=None,
    allow_tiers=None,
):
    """Check the plugin's ``files`` (from ``read_zip`` or ``read_folder``)
    and compute its tier; ``Checked``, or ``InvalidPlugin`` with every
    error.

    - ``folder_name``: the name the plugin's folder had, which its ``id``
      must equal (a local folder); None for an archive.
    - ``archive_sha256``: the archive's sha256; None for a folder, whose
      tree hash counts instead.
    - ``expected_sha256``: the sha256 a catalogue or manifest URL names.
    - ``installed_sha256(id, version)``: the sha256 of that ``id@version``
      installed in this namespace, or None.
    - ``allow_tiers``: the tiers the instance allows (§10.10), or None for
      no limit.
    """
    manifest = _manifest(files)
    errors = []
    plugin_id = manifest["id"]
    if folder_name is not None and folder_name != plugin_id:
        errors.append(
            _field(
                "id",
                manifests.MANIFEST_FILE,
                _("%(id)s is not the folder's name %(folder)s")
                % {"id": repr(plugin_id), "folder": repr(folder_name)},
            )
        )
    if "+" in manifest["version"]:
        # Builds of one version can't be told apart by requires or a pin, and
        # immutability would take 1.0.0+a next to 1.0.0+b.
        errors.append(
            _field(
                "version",
                manifests.MANIFEST_FILE,
                _(
                    "%(version)s has build metadata (+…), which installs refuse: give a "
                    "new build a new version"
                )
                % {"version": repr(manifest["version"])},
            )
        )
    errors += _version_problems(manifest)
    frames = frames_prefix(manifest)
    tier = tier_of(manifest, files)
    errors += _type_problems(files, tier, frames)
    errors += _path_problems(manifest, files, frames)
    errors += _csp_problems(manifest, tier)
    errors += _data_problems(manifest, files)
    errors += system_problems(manifest, files)
    for path, content in files.items():
        if _suffix(path) == "svg":
            errors += [_line(path, problem) for problem in svg_problems(content)]
    if allow_tiers is not None and tier not in allow_tiers:
        errors.append(
            _("this instance doesn't allow %(tier)s plugins (tier %(label)s)")
            % {"tier": tier, "label": _tier_label(tier)}
        )
    sha256 = archive_sha256 or tree_sha256(files)
    verified = False
    if expected_sha256 is not None:
        if str(expected_sha256).lower() != sha256:
            errors.append(
                _("the sha256 is %(sha256)s, not the %(expected)s the source names")
                % {"sha256": sha256, "expected": expected_sha256}
            )
        else:
            verified = True
    if installed_sha256 is not None and not errors:
        known = installed_sha256(plugin_id, manifest["version"])
        if known is not None and known != sha256:
            errors.append(
                _(
                    "%(plugin)s is installed already with other bytes: a new build needs "
                    "a new version"
                )
                % {"plugin": f"{plugin_id}@{manifest['version']}"}
            )
    if errors:
        raise InvalidPlugin(errors)
    modules, warnings = (), []
    if manifest.get("entry"):
        modules = tuple(entry_modules(manifest["entry"], files))
        if len(modules) > MODULE_WARNING:
            warnings.append(
                _(
                    "the entry loads %(count)s modules, more than %(limit)s: each is one "
                    "more request on every table load (bundle it into one)"
                )
                % {"count": len(modules), "limit": MODULE_WARNING}
            )
    return Checked(
        manifest=manifest,
        tier=tier,
        files=MappingProxyType(dict(files)),
        sha256=sha256,
        verified=verified,
        modules=modules,
        warnings=tuple(warnings),
    )


def _manifest(files):
    content = files.get(manifests.MANIFEST_FILE)
    if content is None:
        raise InvalidPlugin(
            [
                _("no %(file)s at the plugin's root (no other name is taken)")
                % {"file": manifests.MANIFEST_FILE}
            ]
        )
    try:
        manifest = read_json(content)
    except (UnicodeDecodeError, ValueError) as error:
        raise InvalidPlugin(
            [
                _("%(file)s is no JSON (%(error)s)")
                % {"file": manifests.MANIFEST_FILE, "error": error}
            ]
        ) from None
    errors = manifests.check_manifest(manifest)
    if errors:
        raise InvalidPlugin(errors)
    return manifest


def _version_problems(manifest):
    where = manifests.MANIFEST_FILE
    errors = []
    api = manifest.get("api")
    if api is not None:
        try:
            if not semver.satisfies(taflor_protocol.API_VERSION, api):
                errors.append(
                    _field(
                        "api",
                        where,
                        _("%(range)s doesn't take this server's plugin API %(api)s")
                        % {"range": repr(api), "api": taflor_protocol.API_VERSION},
                    )
                )
        except ValueError as error:
            errors.append(_field("api", where, str(error)))
    versions = manifest.get("protocol")
    if versions is not None and protocol.PROTOCOL_VERSION not in versions:
        errors.append(
            _field(
                "protocol",
                where,
                _("%(versions)s lacks this server's protocol %(protocol)s")
                % {"versions": versions, "protocol": protocol.PROTOCOL_VERSION},
            )
        )
    for field_name in ("requires", "recommends", "conflicts"):
        for index, entry in enumerate(manifest.get(field_name, ())):
            if not semver.is_range(entry["version"]):
                errors.append(
                    _field(
                        f"{field_name}[{index}].version",
                        where,
                        _("%(range)s is no version range this server reads")
                        % {"range": repr(entry["version"])},
                    )
                )
    return errors


def frames_prefix(manifest):
    """The ``frames`` directory as a path prefix ending in ``/``, or None.

    The one reading of ``frames`` for validation and for serving
    (``installs.serve``), so both agree on which files are frame files:
    ``frames``, ``frames/``, ``./frames/.`` and ``frames/./`` are all
    ``frames/``. A value that leaves the plugin, names the plugin's root,
    or has a part with spaces around it (``"frames "``) names no directory,
    so validation refuses a plugin that relies on it."""
    frames = manifest.get("frames")
    if not isinstance(frames, str) or not frames:
        return None
    frames = posixpath.normpath(frames.strip("/"))
    parts = frames.split("/")
    if frames in (".", "") or ".." in parts or "\\" in frames:
        return None
    if any(not part or part != part.strip() for part in parts):
        return None
    return f"{frames}/"


def _in_frames(path, frames):
    return frames is not None and path.startswith(frames)


def _suffix(path):
    name = posixpath.basename(path)
    return name.rsplit(".", 1)[1].lower() if "." in name else ""


def tier_of(manifest, files):
    """The tier (§10.4) the plugin's manifest and files give: the highest
    rule that matches."""
    frames = frames_prefix(manifest)
    if manifest.get("entry") or any(
        _suffix(path) in SCRIPT_TYPES and not _in_frames(path, frames) for path in files
    ):
        return TIER_MODULE
    if manifest.get("sheets") or any(_in_frames(path, frames) for path in files):
        return TIER_IFRAME
    if manifest.get("styles") or any(_suffix(path) == "css" for path in files):
        return TIER_SKIN
    return TIER_CONTENT


def _tier_label(tier):
    return f"T{TIERS.index(tier)}"


def _type_problems(files, tier, frames):
    """Files of a type the plugin's tier doesn't allow there (§10.2)."""
    rank = TIERS.index(tier)
    errors = []
    for path in files:
        suffix = _suffix(path)
        inside = _in_frames(path, frames)
        if suffix in PYTHON_TYPES:
            errors.append(
                _line(
                    path,
                    _("Python files are refused (server code is a server extension)"),
                )
            )
        elif suffix in FILE_TYPES[TIER_CONTENT] or (suffix == "css" and rank >= 1):
            continue
        elif suffix == "html" and not inside:
            errors.append(_line(path, _("an html file outside the frames directory")))
        elif inside and suffix in FILE_TYPES[TIER_IFRAME]:
            continue
        elif not inside and suffix in FILE_TYPES[TIER_MODULE] and rank >= 3:
            continue
        else:
            problem = (
                _("no file type a %(tier)s plugin may have in its frames directory")
                if inside
                else _("no file type a %(tier)s plugin may have")
            )
            errors.append(_line(path, problem % {"tier": tier}))
    return errors


def _path_problems(manifest, files, frames):
    """Paths the manifest names that are no file of the plugin, or of the
    wrong type or place."""
    where = manifests.MANIFEST_FILE
    errors = []

    def need(label, path, types=None, inside=False):
        normal = posixpath.normpath(path) if path else path
        if not path or normal.startswith("../") or normal not in files:
            errors.append(
                _field(
                    label,
                    where,
                    _("%(path)s is no file of the plugin") % {"path": repr(path)},
                )
            )
            return
        if types is not None and _suffix(normal) not in types:
            errors.append(
                _field(
                    label,
                    where,
                    _("%(path)s is no %(types)s file")
                    % {"path": repr(path), "types": "/".join(sorted(types))},
                )
            )
        if inside != _in_frames(normal, frames):
            problem = (
                _("%(path)s must be inside the frames directory")
                if inside
                else _("%(path)s must be outside the frames directory")
            )
            errors.append(_field(label, where, problem % {"path": repr(path)}))

    if manifest.get("entry"):
        need("entry", manifest["entry"], SCRIPT_TYPES)
    for index, path in enumerate(manifest.get("styles", ())):
        need(f"styles[{index}]", path, {"css"})
    for lang, path in manifest.get("labels", {}).items():
        need(f"labels.{lang}", path, {"json"})
    if manifest.get("settings"):
        need("settings", manifest["settings"], {"json"})
    for registry, contribution in manifest.get("contributes", {}).items():
        if registry == "objectKinds":
            for kind, spec in contribution.items():
                need(
                    f"contributes.objectKinds.{kind}.dataSchema",
                    spec["dataSchema"],
                    {"json"},
                )
        elif isinstance(contribution, dict) and contribution.get("data"):
            need(f"contributes.{registry}.data", contribution["data"], {"json"})
    for index, message in enumerate(manifest.get("messages", ())):
        need(f"messages[{index}].schema", message["schema"], {"json"})
    sheets = manifest.get("sheets", ())
    if sheets and frames is None:
        errors.append(_field("frames", where, _("sheets need a frames directory")))
    elif manifest.get("frames") and not any(_in_frames(path, frames) for path in files):
        errors.append(
            _field(
                "frames",
                where,
                _("%(path)s holds no file of the plugin")
                % {"path": repr(manifest["frames"])},
            )
        )
    first = {}
    for index, sheet in enumerate(sheets):
        if sheet["kind"] in first:
            # The table registers one sheet per kind, and refuses the whole plugin
            # over a second one.
            errors.append(
                _field(
                    f"sheets[{index}].kind",
                    where,
                    _(
                        "%(kind)s has a sheet already (sheets[%(first)d]): a kind opens "
                        "one page, which can show each subtype in its own way"
                    )
                    % {"kind": repr(sheet["kind"]), "first": first[sheet["kind"]]},
                )
            )
        first.setdefault(sheet["kind"], index)
        page = sheet["url"].split("?", 1)[0].split("#", 1)[0]
        if frames is not None:
            need(f"sheets[{index}].url", page, {"html"}, inside=True)
    return errors


def _csp_problems(manifest, tier):
    csp = manifest.get("csp")
    if not csp:
        return []
    where = manifests.MANIFEST_FILE
    rank = TIERS.index(tier)
    if rank < 2:
        return [
            _field(
                "csp",
                where,
                _("a %(tier)s plugin (tier %(label)s) may name no CSP origins")
                % {"tier": tier, "label": _tier_label(tier)},
            )
        ]
    return [
        _field(
            f"csp.{directive}",
            where,
            _("needs a module plugin (T3), this one is %(label)s")
            % {"label": _tier_label(tier)},
        )
        for directive in csp
        if directive != "frame-src" and rank < 3
    ]


_INITIATIVE_POINTER = re.compile(r"@\{([^}]*)\}")


def _schema_has(schema, tokens):
    """Whether the JSON Schema ``schema`` declares the place ``tokens`` (keys through
    ``properties``, list indexes through ``items``)."""
    node = schema
    for token in tokens:
        if not isinstance(node, dict):
            return False
        properties = node.get("properties")
        if isinstance(properties, dict) and token in properties:
            node = properties[token]
        elif token.isdigit() and isinstance(node.get("items"), dict):
            node = node["items"]
        else:
            return False
    return True


def _initial_data_problem(schema, data):
    """Why a subtype's ``initialData`` doesn't fit its schema, or None."""
    from taflor_server.documents.limits import limits

    try:
        error = plugin_kinds.first_error(
            plugin_kinds.counted_validator(schema),
            data,
            budget=plugin_kinds.CHECK_BUDGET,
            max_depth=limits()["max_depth"],
        )
    except plugin_kinds.OutOfBudget:
        return _("it is too large to check against the schema")
    except protocol.ProtocolError as error:
        return str(error)
    if error is None:
        return None
    from taflor_server.documents.patch import pointer_of

    where = list(error.absolute_path)
    if error.validator == "required" and isinstance(error.instance, dict):
        # A key the schema requires, for instance after a schema version made a field
        # required and the starting data wasn't given it.
        missing = [
            key
            for key in error.validator_value
            if isinstance(key, str) and key not in error.instance
        ]
        if missing:
            return _("it lacks %(path)s, which the schema requires") % {
                "path": pointer_of([*where, missing[0]])
            }
    return _("it doesn't fit the schema at %(path)s") % {
        "path": pointer_of(where) or "/"
    }


def system_problems(manifest, files):
    """The problems of a plugin's document types, migrations and other system parts (see
    the module)."""
    from taflor_server.documents.patch import parse_pointer
    from taflor_server.documents.schemas import SCHEMA_LIMITS

    errors = []
    where = manifests.MANIFEST_FILE
    types = manifest.get("types") or {}
    versions = {}
    for type_, subtypes in types.items():
        for subtype, declared in subtypes.items():
            label = f"types.{type_}.{subtype}"
            versions[(type_, subtype)] = declared["schemaVersion"]
            path = posixpath.normpath(declared["schema"])
            content = files.get(path)
            if content is None:
                errors.append(
                    _field(
                        f"{label}.schema",
                        where,
                        _("%(path)s is no file of the plugin")
                        % {"path": repr(declared["schema"])},
                    )
                )
                continue
            try:
                schema = read_json(content)
            except (UnicodeDecodeError, ValueError) as error:
                errors.append(_no_json(path, error))
                continue
            problems = plugin_kinds.schema_problems(schema, len(content), SCHEMA_LIMITS)
            errors.extend(_line(path, problem) for problem in problems)
            if problems:
                continue
            initial = declared.get("initialData")
            if initial is not None:
                problem = _initial_data_problem(schema, initial)
                if problem:
                    errors.append(_field(f"{label}.initialData", where, problem))
            token = declared.get("token") or {}
            pointers = [
                (f"{label}.token.health.{part}", pointer)
                for part, pointer in (token.get("health") or {}).items()
            ]
            initiative = token.get("initiative")
            if isinstance(initiative, str):
                pointers += [
                    (f"{label}.token.initiative", found)
                    for found in _INITIATIVE_POINTER.findall(initiative)
                ]
            for field_name, pointer in pointers:
                try:
                    tokens = parse_pointer(pointer)
                except ValueError:
                    tokens = None
                if not tokens or not _schema_has(schema, tokens):
                    errors.append(
                        _field(
                            field_name,
                            where,
                            _("%(pointer)s is no place the schema declares")
                            % {"pointer": repr(pointer)},
                        )
                    )
    seen = {}
    for index, item in enumerate(manifest.get("migrations") or ()):
        key = (item["type"], item["subtype"])
        label = f"migrations[{index}]"
        if key not in versions:
            errors.append(
                _field(
                    label,
                    where,
                    _("%(type)s/%(subtype)s is no declared type")
                    % {"type": key[0], "subtype": key[1]},
                )
            )
            continue
        if item["to"] > versions[key]:
            errors.append(
                _field(
                    label,
                    where,
                    _("it leads past schema version %(version)s")
                    % {"version": versions[key]},
                )
            )
            continue
        previous = seen.get(key, 1)
        if item["to"] != previous + 1:
            errors.append(
                _field(
                    label,
                    where,
                    _(
                        "it leads to schema version %(to)s, but the one before led to "
                        "%(previous)s: one entry per version, in order"
                    )
                    % {"to": item["to"], "previous": previous},
                )
            )
        seen[key] = max(previous, item["to"])
    for key, version in sorted(versions.items()):
        if version > 1 and seen.get(key, 1) < version:
            errors.append(
                _field(
                    "migrations",
                    where,
                    _(
                        "%(type)s/%(subtype)s is at schema version %(version)s, but no "
                        "entry leads to %(missing)s"
                    )
                    % {
                        "type": key[0],
                        "subtype": key[1],
                        "version": version,
                        "missing": seen.get(key, 1) + 1,
                    },
                )
            )
    return errors


def _data_problems(manifest, files):
    errors = []
    checked = set()

    def load(label, path, limit=None):
        path = posixpath.normpath(path)
        checked.add(path)
        content = files.get(path)
        if content is None:
            return None  # _path_problems names it
        if limit is not None and len(content) > limit:
            errors.append(
                _line(
                    label,
                    _("%(size)s, more than the %(limit)s a data file may have")
                    % {"size": _size(len(content)), "limit": _size(limit)},
                )
            )
            return None
        try:
            return read_json(content)
        except (UnicodeDecodeError, ValueError) as error:
            errors.append(_no_json(label, error))
            return None

    def schema(label, path, bounded=False):
        data = load(label, path)
        if data is None:
            return
        if bounded:
            # The server checks every change of the kind's objects with it
            # (``plugin_kinds``); a base kind's own code checks its objects.
            size = len(files[posixpath.normpath(path)])
            errors.extend(
                _line(label, problem)
                for problem in plugin_kinds.schema_problems(data, size=size)
            )
            return
        try:
            Draft202012Validator.check_schema(data)
        except SchemaError as error:
            errors.append(
                _line(label, _("no JSON Schema (%(error)s)") % {"error": error.message})
            )

    for registry, contribution in manifest.get("contributes", {}).items():
        if registry == "objectKinds":
            for kind, spec in contribution.items():
                schema(
                    _("the dataSchema of %(kind)s %(path)s")
                    % {"path": repr(spec["dataSchema"]), "kind": kind},
                    spec["dataSchema"],
                    bounded=not plugin_kinds.is_base_kind(f"{manifest['id']}:{kind}"),
                )
            continue
        if not isinstance(contribution, dict) or not contribution.get("data"):
            continue
        label = _("the %(registry)s data %(path)s") % {
            "registry": registry,
            "path": repr(contribution["data"]),
        }
        data = load(label, contribution["data"], limit=MAX_DATA_FILE_BYTES)
        if data is None:
            continue
        if not isinstance(data, dict):
            errors.append(_line(label, _("no JSON object of defs by name")))
            continue
        bad = sorted(name for name in data if not SHORT_NAME_RE.fullmatch(name))
        if bad:
            errors.append(
                _line(
                    label,
                    _("%(names)s are no short names (a-z, 0-9 and -)") % {"names": bad},
                )
            )
        if registry in manifests.DATA_REGISTRIES:
            # Every def against its registry's schema (SPEC §10.2 content data).
            defs = {name: data[name] for name in data if name not in bad}
            errors += manifests.check_content_data(registry, defs, label)
        names = contribution.get("names")
        if names is not None and set(data) - set(names):
            errors.append(
                _line(
                    label,
                    _("names %(names)s it doesn't declare")
                    % {"names": sorted(set(data) - set(names))},
                )
            )
    if manifest.get("settings"):
        schema(
            _("the settings schema %(path)s") % {"path": repr(manifest["settings"])},
            manifest["settings"],
        )
    for message in manifest.get("messages", ()):
        schema(
            _("the schema of message %(name)s %(path)s")
            % {"path": repr(message["schema"]), "name": message["name"]},
            message["schema"],
        )
    for lang, path in manifest.get("labels", {}).items():
        label = _("the %(lang)s labels %(path)s") % {"lang": lang, "path": repr(path)}
        data = load(label, path)
        if data is not None and not (
            isinstance(data, dict)
            and all(isinstance(value, str) for value in data.values())
        ):
            errors.append(_line(label, _("no flat JSON object of texts")))
    for path, content in files.items():
        if (
            _suffix(path) == "json"
            and path not in checked
            and path != manifests.MANIFEST_FILE
        ):
            try:
                read_json(content)
            except (UnicodeDecodeError, ValueError) as error:
                errors.append(_no_json(path, error))
    return errors


def _no_json(where, error):
    return _line(where, _("no JSON (%(error)s)") % {"error": error})


def read_json(content):
    """A plugin's JSON file as the browser reads it. Python's ``json`` also
    takes ``NaN`` and ``Infinity``, and makes ``1e400`` an infinite float,
    which would pass a schema's bounds; ``JSON.parse`` refuses the first and
    the client's checks the infinite numbers, so they are no JSON here."""
    return json.loads(
        content.decode("utf-8"),
        parse_constant=_no_constant,
        parse_float=_finite(float),
        parse_int=_finite(int),
    )


def _no_constant(name):
    raise ValueError(_("%(name)s is no JSON number") % {"name": name})


def _finite(kind):
    def parse(text):
        if not math.isfinite(float(text)):
            raise ValueError(
                _("%(text)s... is too large for a number") % {"text": text[:20]}
            )
        return kind(text)

    return parse


def entry_modules(entry, files):
    """The modules the plugin's ``entry`` loads by static imports, the entry
    first (``bundled.module_graph``)."""
    modules = {
        path: content
        for path, content in files.items()
        if _suffix(path) in (*SCRIPT_TYPES, "json")
    }
    return bundled.module_graph(modules, posixpath.normpath(entry))


# ---------------------------------------------------------------- SVG lint

_SVG_NS = "http://www.w3.org/2000/svg"
_FORBIDDEN_ELEMENTS = frozenset({"script", "foreignobject", "style"})
_URL_RE = re.compile(r"url\(\s*['\"]?\s*([^)'\"]*)", re.IGNORECASE)


def svg_problems(content):
    """Why an SVG file is refused (§10.2), or []: no DOCTYPE or entities,
    no processing instructions, no ``<script>``, ``<foreignObject>`` or
    ``<style>``, no event-handler attributes, no ``javascript:`` URLs and
    no references outside the file. A lint, not the security boundary:
    plugin SVG is only used through ``<img>``, CSS ``url()`` and SVG
    ``<image>``, never inlined."""
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return [_("no UTF-8")]
    lowered = text.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        return [_("a DOCTYPE or entity declaration")]
    body = text.lstrip("﻿ \t\r\n")
    if body.startswith("<?xml"):
        body = body[body.find("?>") + 2 :]
    if "<?" in body:
        return [_("a processing instruction (such as xml-stylesheet)")]
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as error:
        return [_("no well-formed XML (%(error)s)") % {"error": error}]
    problems = []
    if _local(root.tag) != "svg":
        problems.append(
            _("its root is <%(tag)s>, not <svg>") % {"tag": _local(root.tag)}
        )
    for element in root.iter():
        name = _local(element.tag)
        if name.lower() in _FORBIDDEN_ELEMENTS:
            problems.append(_("a <%(tag)s> element") % {"tag": name})
        for attribute, value in element.attrib.items():
            local = _local(attribute)
            if local.lower().startswith("on"):
                problems.append(
                    _("an event handler attribute %(attribute)s on <%(tag)s>")
                    % {"attribute": local, "tag": name}
                )
                continue
            squeezed = re.sub(r"[\s\x00-\x1f]", "", value).lower()
            if "javascript:" in squeezed:
                problems.append(
                    _("a javascript: URL in %(attribute)s on <%(tag)s>")
                    % {"attribute": local, "tag": name}
                )
            elif local.lower() == "href" and not _local_reference(value):
                problems.append(_outside(local, name))
            else:
                for target in _URL_RE.findall(value):
                    if not _local_reference(target):
                        problems.append(_outside(local, name))
                        break
    return sorted(set(problems))


def _outside(attribute, tag):
    return _("a reference outside the file in %(attribute)s on <%(tag)s>") % {
        "attribute": attribute,
        "tag": tag,
    }


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else str(tag)


def _local_reference(value):
    """Whether a reference stays in the file: a fragment, or an image as a
    data URL."""
    value = value.strip()
    return value.startswith("#") or value.lower().startswith("data:image/")
