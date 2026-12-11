"""Server extensions from the official registry (SPEC §9.5, §10.12).

``registry:<id>`` or ``registry:<id>@<version>`` is a source like ``pip:`` (``pipeline``): the
wheel of that listing in the signed official index, downloaded from the registry's mirror and
pinned by the index's sha256. Its dependencies resolve as for any other wheel.

- ``resolve`` picks the version: the one named, or the newest stable one whose ``api`` admits
  this server's API. A yanked version installs only when named, with a warning. A blocked one
  never does, from any catalogue in use (``installs.catalogues.refusal``).
- ``vet`` refuses a wheel that a catalogue in use blocks, whatever the source says: a ``pip:``
  or ``git+`` source of a blocked wheel is refused by its sha256 too, any hash of a pinned line
  (``lockfile.wheel_hashes``).
- ``block`` is connected to ``installs.signals.official_index_accepted``. For each installed
  wheel the signed index blocks as malware it writes ``extensions/blocked.json``, an audit row
  and the extension's record. A running server can't unload a Django app, so the extension stays
  loaded until the restart: ``lockfile.read_lock`` marks its entry ``blocked``, the settings
  leave it out of ``INSTALLED_APPS`` and ``taflor extension sync`` (the supervisor and the image
  run it before each start) builds the venv without it. The restart banner and the extensions
  screen say so.

The index itself, its signature and the stored statuses are ``installs.catalogues``.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from django.conf import settings
from django.utils.translation import gettext as _
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from taflor_server.extensions import API_VERSION
from taflor_server.installs import fetch
from taflor_server.models import localized
from taflor_server.standalone.ext_install import lockfile
from taflor_server.standalone.ext_install.pipeline import PipelineError, sha256_of

logger = logging.getLogger(__name__)

EXTENSION = "extension"
STABLE = "stable"
YANKED = "yanked"
BLOCKED = "blocked"
MALWARE = "malware"
#: The largest wheel downloaded from the registry. The registry itself takes at most 20 MB.
MAX_WHEEL_BYTES = 32 * 1024 * 1024
WHEEL_FILE = re.compile(r"[A-Za-z0-9_.+-]+\.whl")

BLOCK = "extension.block"


def _catalogues():
    """``installs.catalogues``, imported when first used."""
    from taflor_server.installs import catalogues

    return catalogues


def _off(catalogues):
    """Why the official index isn't used here, or ""."""
    from taflor_server.installs.policy import policy

    pol = policy()
    if (
        not pol.allows_source("catalog")
        or catalogues.OFFICIAL_INDEX not in pol.catalogs
    ):
        return _(
            "The official registry is off on this server: plugins.catalogs or the allowed "
            "sources leave it out."
        )
    return ""


def compatible(api):
    """Whether the PEP 440 range ``api`` admits this server's extension API. A version without
    one counts as compatible."""
    if not api:
        return True
    try:
        return Version(API_VERSION) in SpecifierSet(api)
    except InvalidSpecifier:
        return False


def _newest(entries):
    from taflor_server.installs import sources

    chosen = sources.newest([entry["version"] for entry in entries])
    return next((entry for entry in entries if entry["version"] == chosen), None)


@dataclass(frozen=True)
class Release:
    """One version of a listing, as ``resolve`` found it."""

    id: str
    version: str
    package: str
    url: str
    sha256: str
    size: int | None
    api: str = ""
    status: str = STABLE
    reason: str = ""
    title: str = ""
    warnings: tuple = field(default_factory=tuple)


def _listings(*, fresh):
    catalogues = _catalogues()
    reason = _off(catalogues)
    if reason:
        raise PipelineError(reason)
    try:
        return catalogues.official_listings(EXTENSION, fresh=fresh)
    except fetch.FetchError as error:
        raise PipelineError(
            _("The registry's index can't be used: %(error)s") % {"error": error}
        ) from None


def resolve(item_id, version=None, *, fresh=True):
    """The ``Release`` of ``registry:<item_id>[@<version>]``, or ``PipelineError`` saying why
    it can't be installed. ``fresh`` reads the index again: an install never trusts the
    cache."""
    found = _listings(fresh=fresh).get(item_id)
    if found is None:
        raise PipelineError(
            _("The registry lists no server extension %(id)s.") % {"id": item_id}
        )
    listing, versions = found["listing"], found["versions"]
    warnings = []
    if version is None:
        offered = [
            entry
            for entry in versions
            if entry["status"] == STABLE and compatible(entry.get("api"))
        ]
        entry = _newest(offered)
        if entry is None:
            raise PipelineError(
                _(
                    "The registry has no version of %(id)s for this server's extension API "
                    "%(api)s."
                )
                % {"id": item_id, "api": API_VERSION}
            )
    else:
        entry = next((entry for entry in versions if entry["version"] == version), None)
        if entry is None:
            raise PipelineError(
                _("The registry lists no version %(version)s of %(id)s.")
                % {"id": item_id, "version": version}
            )
        if entry["status"] == BLOCKED:
            raise PipelineError(
                _("The registry blocks %(id)s %(version)s: %(reason)s")
                % {
                    "id": item_id,
                    "version": version,
                    "reason": entry.get("reason") or entry.get("reasonType"),
                }
            )
        if entry["status"] == YANKED:
            warnings.append(
                _(
                    "The registry has yanked %(id)s %(version)s: %(reason)s. It installs "
                    "because you named this version."
                )
                % {"id": item_id, "version": version, "reason": entry.get("reason", "")}
            )
        if not compatible(entry.get("api")):
            raise PipelineError(
                _(
                    "%(id)s %(version)s needs the extension API %(range)s, this server has "
                    "%(api)s."
                )
                % {
                    "id": item_id,
                    "version": version,
                    "range": entry.get("api"),
                    "api": API_VERSION,
                }
            )
    refused = _catalogues().refusal(
        item_id, entry["version"], entry["sha256"], kind=EXTENSION
    )
    if refused:
        raise PipelineError(refused)
    url = entry.get("download") or ""
    if not url.startswith("https://") or not WHEEL_FILE.fullmatch(
        url.rsplit("/", 1)[-1]
    ):
        raise PipelineError(
            _("The registry gives no wheel to download for %(id)s %(version)s.")
            % {"id": item_id, "version": entry["version"]}
        )
    if not listing.get("package"):
        raise PipelineError(
            _("The registry names no package for %(id)s.") % {"id": item_id}
        )
    size = entry.get("size")
    return Release(
        id=item_id,
        version=entry["version"],
        package=canonicalize_name(listing["package"]),
        url=url,
        sha256=entry["sha256"],
        size=size if isinstance(size, int) and not isinstance(size, bool) else None,
        api=entry.get("api") or "",
        status=entry["status"],
        reason=entry.get("reason") or "",
        title=localized(listing.get("title"), item_id),
        warnings=tuple(warnings),
    )


def download(release, path):
    """Fetch the wheel of ``release`` into ``path`` (``installs.fetch``: https, public hosts,
    a size cap), after checking its size and sha256 against the index."""
    limit = min(release.size or MAX_WHEEL_BYTES, MAX_WHEEL_BYTES)
    try:
        data = fetch.fetch(release.url, max_bytes=limit)
    except fetch.FetchError as error:
        raise PipelineError(
            _("The wheel %(url)s can't be downloaded: %(error)s")
            % {"url": release.url, "error": error}
        ) from None
    if release.size is not None and len(data) != release.size:
        raise PipelineError(
            _("The wheel %(url)s has %(got)s bytes, the registry says %(size)s.")
            % {"url": release.url, "got": len(data), "size": release.size}
        )
    new = path.with_name(path.name + ".part")
    new.write_bytes(data)
    if sha256_of(new) != release.sha256:
        new.unlink()
        raise PipelineError(
            _("The wheel %(url)s isn't the one the registry lists: its sha256 differs.")
            % {"url": release.url}
        )
    new.replace(path)


def check_inspected(resolved, distribution, version):
    """The installed wheel of a ``registry:`` source must be the listing's package and
    version."""
    if canonicalize_name(distribution) != resolved.get("package"):
        raise PipelineError(
            _("The wheel is %(found)s, the registry lists %(package)s for %(id)s.")
            % {
                "found": distribution,
                "package": resolved.get("package"),
                "id": resolved.get("id"),
            }
        )
    try:
        same = Version(version) == Version(resolved.get("version", ""))
    except InvalidVersion:
        same = version == resolved.get("version")
    if not same:
        raise PipelineError(
            _("The wheel is version %(found)s, the registry lists %(version)s.")
            % {"found": version, "version": resolved.get("version")}
        )


# --- statuses of installed wheels


def vet(entry):
    """Refuse the wheel of a pinned lock ``entry`` when it is blocked: in ``blocked.json``, or
    by a catalogue in use, matched by each of its hashes whatever the source."""
    if not lockfile.wheel_hashes(entry):
        return
    blocked = lockfile.blocked_entry(
        entry, lockfile.read_blocked(settings.TABLE_DATA_DIR)
    )
    if blocked is not None:
        raise PipelineError(
            _(
                "The registry blocked this wheel (%(id)s %(version)s) as malware: "
                "%(reason)s"
            )
            % {
                "id": blocked.get("id", "?"),
                "version": blocked.get("version", "?"),
                "reason": blocked.get("reason", ""),
            }
        )
    status = status_of(entry)
    if status is not None and status.blocked:
        raise PipelineError(
            _("%(catalog)s blocks this wheel (%(id)s %(version)s): %(reason)s")
            % {
                "catalog": status.catalog,
                "id": status.id,
                "version": status.version,
                "reason": status.reason or status.reason_type,
            }
        )


def statuses():
    """``{sha256: [Status]}`` of the extension wheels the catalogues in use list as yanked or
    blocked, in one query. Empty when the catalogues can't be read here, such as before the
    migrations."""
    found = {}
    try:
        for status in _catalogues().statuses(EXTENSION):
            found.setdefault(status.sha256.lower(), []).append(status)
    except Exception:  # noqa: BLE001 - no statuses is no block, blocked.json still holds
        logger.debug("No catalogue statuses for extensions", exc_info=True)
        return {}
    return found


def status_of(entry, found=None):
    """The gravest catalogue status of the lock ``entry``'s wheel, any of its hashes, or None.
    ``found`` is ``statuses()``, read once for a list of entries."""
    if found is None:
        found = statuses()
    found = [
        status
        for sha256 in lockfile.wheel_hashes(entry)
        for status in found.get(sha256, ())
    ]
    if not found:
        return None
    return max(
        found, key=lambda status: (status.malware, status.blocked, status.signed)
    )


def block(sender=None, *, statuses=(), **kwargs):
    """``official_index_accepted``: block each installed wheel the signed index blocks as
    malware (the module docstring). Returns the apps newly blocked."""
    malware = {
        status.sha256: status
        for status in statuses
        if status.kind == EXTENSION and status.malware
    }
    if not malware:
        return []
    data_dir = settings.TABLE_DATA_DIR
    with lockfile.blocked_lock(data_dir):
        lock = lockfile.read_lock(data_dir)
        hits = {}
        for app, entry in lock["extensions"].items():
            if lockfile.BLOCKED in entry:
                continue
            found = sorted(lockfile.wheel_hashes(entry) & set(malware))
            if found:
                hits[app] = [malware[sha256] for sha256 in found]
        if not hits:
            return []
        blocked = lockfile.read_blocked(data_dir)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        for found in hits.values():
            for status in found:
                blocked[status.sha256.lower()] = {
                    "id": status.id,
                    "version": status.version,
                    "reason": status.reason,
                    "at": now,
                }
        lockfile.write_blocked(data_dir, blocked)
    from taflor_server.installs import audit
    from taflor_server.standalone.ext_install import records

    for app, found in hits.items():
        status = found[0]
        logger.error(
            "The registry blocks %s %s (%s) as malware: it stays out from the next start",
            status.id,
            status.version,
            app,
        )
        records.blocked(app, status.reason)
        audit.record(
            BLOCK,
            target=app,
            detail={
                "name": status.id,
                "version": status.version,
                "reason": status.reason,
            },
            sha256=status.sha256,
        )
    return sorted(hits)


def forget(entry):
    """``entry`` left the lock: its wheel leaves ``blocked.json``, unless another entry has it.
    Installing it again then asks the catalogues only: refused while the block stands, allowed
    once the registry has lifted it (a false positive)."""
    data_dir = settings.TABLE_DATA_DIR
    with lockfile.blocked_lock(data_dir):
        blocked = lockfile.read_blocked(data_dir)
        gone = lockfile.wheel_hashes(entry) & set(blocked)
        if not gone:
            return
        # read_lock reads blocked.json too, which this lock keeps as it is.
        lock = lockfile.read_lock(data_dir)
        for other in lock["extensions"].values():
            gone -= lockfile.wheel_hashes(other)
        if not gone:
            return
        for sha256 in gone:
            del blocked[sha256]
        lockfile.write_blocked(data_dir, blocked)


def connect():
    """Connect ``block`` to the registry's signal."""
    from taflor_server.installs.signals import official_index_accepted

    official_index_accepted.connect(block, dispatch_uid="taflor-extensions-block")


# --- the screen's list


def catalogue(*, fresh=False):
    """``(rows, problem)`` for the "From the catalogue" list: one dict per listed extension
    with ``id``, ``title``, ``description``, ``license``, ``plugin``, ``package``, ``status``
    and ``reason`` of the listing, ``offer`` (the version an install takes, or None) and
    ``versions``, newest first, each with ``version``, ``status``, ``reason``, ``api``,
    ``compatible`` and ``dependencies``. ``problem`` says why the list is empty when the
    index can't be read."""
    try:
        found = _listings(fresh=fresh)
    except PipelineError as error:
        return [], str(error)
    from taflor_server.installs import sources

    rows = []
    for item_id, item in sorted(found.items()):
        listing = item["listing"]
        versions = sorted(
            item["versions"],
            key=lambda entry: sources.version_key(entry["version"]) or (),
            reverse=True,
        )
        shown = [
            {
                "version": entry["version"],
                "status": entry["status"],
                "reason": entry.get("reason") or "",
                "reason_type": entry.get("reasonType") or "",
                "api": entry.get("api") or "",
                "compatible": compatible(entry.get("api")),
                "dependencies": list(entry.get("dependencies") or ()),
            }
            for entry in versions
        ]
        offered = [
            row for row in shown if row["status"] == STABLE and row["compatible"]
        ]
        rows.append(
            {
                "id": item_id,
                "title": localized(listing.get("title"), item_id),
                "description": localized(listing.get("description"), ""),
                "license": listing.get("license") or "",
                "plugin": listing.get("plugin") or "",
                "package": listing.get("package") or "",
                "status": listing.get("status") or "listed",
                "reason": listing.get("reason") or "",
                "offer": _newest(offered),
                "versions": shown,
            }
        )
    return rows, ""
