"""Reading a game archive that someone uploaded (SPEC §11.4): untrusted input.

``Archive(path)`` opens the zip file at ``path`` and refuses it, before anything is unpacked,
when it breaks a rule:

- the import limits (``transfer.limits``): its size, its entries, what they unpack to;
- the entry rules of the plugin archives (``installs.validate``, §10.2): no absolute path,
  ``..``, backslash, drive letter or control character, no link, device or encrypted entry,
  stored or deflate only, and no entry that unpacks more than 100 times its packed size;
- only the entries of the format: ``export.json``, ``tables/<n>.json``, ``documents/<n>.json``
  and ``media/<name>``, each once, a JSON file at most ``JSON_BYTES``.

Its JSON files are read one at a time (``json``) and its media as streams (``media``) that end
at the size their entry declares, so memory stays bounded whatever the archive holds.
"""

import re
import zipfile
from pathlib import Path

from django.utils.translation import gettext as _

from taflor_server.installs import validate
from taflor_server.transfer.limits import JSON_BYTES, archive_limits

EXPORT_JSON = "export.json"
PART_RE = re.compile(r"^(tables|documents)/[0-9]{1,6}\.json\Z")
MEDIA_RE = re.compile(r"^media/[A-Za-z0-9][A-Za-z0-9._-]{0,199}\Z")
#: The most problems a refusal lists.
MAX_ERRORS = 50


class ImportRefused(Exception):
    """An archive that isn't imported: ``message`` for people, ``errors`` the details."""

    def __init__(self, message, errors=()):
        super().__init__(message)
        self.message = message
        self.errors = list(errors)[:MAX_ERRORS]

    def __str__(self):
        return "\n".join([self.message, *(f"  {line}" for line in self.errors)])


def _mb(count):
    return f"{count / (1024 * 1024):.0f} MB"


class Archive:
    """The checked entries of the archive at ``path``. Close it (or use it as a context)."""

    def __init__(self, path, limits=None):
        limits = limits or archive_limits()
        path = Path(path)
        size = path.stat().st_size
        if size > limits.max_archive_bytes:
            raise ImportRefused(
                _("The archive has %(size)s, more than the %(limit)s allowed.")
                % {"size": _mb(size), "limit": _mb(limits.max_archive_bytes)}
            )
        try:
            self.zip = zipfile.ZipFile(path)
            infos = self.zip.infolist()
        except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, EOFError):
            raise ImportRefused(_("The file is no zip archive.")) from None
        try:
            self.entries = self._check(infos, limits)
        except BaseException:
            self.zip.close()
            raise

    def _check(self, infos, limits):
        if len(infos) > limits.max_entries:
            raise ImportRefused(
                _("The archive has %(count)s entries, more than the %(limit)s allowed.")
                % {"count": len(infos), "limit": limits.max_entries}
            )
        errors, entries, declared = [], {}, 0
        for info in infos:
            name = info.filename
            shown = validate._shown(name)
            problem = validate.path_problem(name.rstrip("/") if info.is_dir() else name)
            problem = problem or validate.entry_problem(info, limits)
            if problem is None and info.is_dir():
                continue
            if problem is None and not (
                name == EXPORT_JSON or PART_RE.match(name) or MEDIA_RE.match(name)
            ):
                problem = _("no entry of a game archive")
            if problem is None and name in entries:
                problem = _("in the archive twice")
            if (
                problem is None
                and name.endswith(".json")
                and not name.startswith("media/")
                and info.file_size > JSON_BYTES
            ):
                problem = _("larger than the %(limit)s a JSON file may have") % {
                    "limit": _mb(JSON_BYTES)
                }
            if problem:
                errors.append(f"{shown}: {problem}")
                continue
            declared += info.file_size
            entries[name] = info
        if declared > limits.max_unpacked_bytes:
            errors.append(
                _("The archive unpacks to %(size)s, more than the %(limit)s allowed.")
                % {"size": _mb(declared), "limit": _mb(limits.max_unpacked_bytes)}
            )
        if EXPORT_JSON not in entries and not errors:
            errors.append(_("export.json is missing: this is no game archive."))
        if errors:
            raise ImportRefused(_("The archive can't be imported."), errors)
        return entries

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.zip.close()

    def has(self, name):
        return name in self.entries

    def json(self, name):
        """The parsed JSON file ``name``, read up to the size its entry declares.
        ``ImportRefused`` for a missing, damaged or invalid one."""
        info = self.entries.get(name)
        if info is None:
            raise ImportRefused(
                _("The archive lists %(name)s, which it doesn't have.") % {"name": name}
            )
        try:
            with self.zip.open(info) as entry:
                content = entry.read(info.file_size + 1)
        except (zipfile.BadZipFile, OSError, EOFError, ValueError) as error:
            raise ImportRefused(
                _("%(name)s can't be unpacked: %(error)s")
                % {"name": name, "error": error}
            ) from None
        if len(content) != info.file_size:
            raise ImportRefused(
                _("%(name)s holds other than the size it declares.") % {"name": name}
            )
        try:
            return validate.read_json(content)
        except (ValueError, UnicodeDecodeError, RecursionError) as error:
            raise ImportRefused(
                _("%(name)s is no valid JSON: %(error)s")
                % {"name": name, "error": error}
            ) from None

    def size(self, name):
        return self.entries[name].file_size

    def media(self, name):
        """A stream of the media file ``name``. Reading past its declared size or a damaged
        entry raises ``zipfile.BadZipFile``."""
        return self.zip.open(self.entries[name])
