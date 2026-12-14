"""The import of taflor/registry's listings (``manage.py import_listings``), once at the cutover:
``plugins/*.toml`` of a checkout or a ``git archive`` become listings and versions.

From a file it takes ``owner``, ``source``, ``category``, ``tags`` and the texts it has, and of
each version ``version``, ``download``, ``sha256``, ``size``, ``api``, ``tier``, the status with
its reason and ``reviewed`` (as accepted_by and published). It ignores ``path``, ``manifest`` and
``homepage``. A listing without versions (a draft) becomes a listing without versions, and an
Accept adds them later. Server extensions (``extensions/*.toml``) are refused: the registry
lists plugins and systems only.

The plugin texts (title, description, kind, licence, systems) aren't in the files: the old index
build read them from the manifests. The import takes them the way an Accept does, from the
manifest in the release archive of a listing's newest version, fetched through Taflor's safe
fetch and only with the sha256 of the file. ``fetch=False`` leaves them empty until the next
Accept.

A second run changes nothing. A listing that is there keeps its fields, a version that is there
with the same sha256, download and size is skipped, and one with other values stops the import
before it writes anything. A version gets the accepted Submission of the same plugin and version
as its record, where the database has one, so nothing is listed twice.
"""

import logging
import re
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from django.db import transaction

from registry_tools import validate
from submissions import checks, index
from submissions.models import AuditEntry, Listing, Submission, Version

log = logging.getLogger(__name__)

#: common/v1.json's pluginId, without the reserved "core".
ID = re.compile(r"[a-z0-9][a-z0-9-]{1,31}")
SHA256 = re.compile(r"[0-9a-f]{64}")
STATUSES = {"stable", "yanked", "blocked"}
TIERS = {"content", "skin", "iframe", "module"}
#: The importer's name in the audit.
BY = "import"


class ImportProblem(Exception):
    """The files can't be imported. Nothing was written."""


@dataclass
class Outcome:
    listings: list = field(default_factory=list)
    versions: list = field(default_factory=list)
    skipped: int = 0
    #: Lines for the operator: texts not fetched, fields that differ from the database.
    notes: list = field(default_factory=list)
    #: Submissions in the review queue for a version the import listed: Accept refuses them
    #: ("listed already"), so a maintainer rejects them.
    waiting: list = field(default_factory=list)


def read(folder):
    """``{id: listing}`` of ``folder/plugins/*.toml``."""
    folder = Path(folder)
    plugins = folder / "plugins"
    if not plugins.is_dir():
        raise ImportProblem(f"{plugins} is no folder: give the folder that holds plugins/")
    extensions = sorted(path.name for path in (folder / "extensions").glob("*.toml"))
    if extensions:
        raise ImportProblem(
            f"extensions/ holds {', '.join(extensions)}: the registry lists no server extensions. "
            "Import a folder with plugins/ only (git archive <commit> plugins)."
        )
    files = sorted(plugins.glob("*.toml"))
    if not files:
        raise ImportProblem(f"{plugins} holds no .toml file")
    listings = {}
    for path in files:
        try:
            listings[path.stem] = tomllib.loads(path.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            raise ImportProblem(f"{path.name}: {error}") from None
    return listings


def _texts(value):
    if isinstance(value, str) and value:
        return {"en": value}
    return value if isinstance(value, dict) else {}


def listing_fields(plugin_id, data):
    problems = []
    if not ID.fullmatch(plugin_id) or plugin_id == "core":
        problems.append("the file name is no plugin id")
    if data.get("status", "listed") != "listed":
        problems.append(
            f"the listing is {data['status']}: the registry sets statuses on versions only, so block or "
            "yank them, and import it as listed"
        )
    for name in ("owner", "source"):
        if not isinstance(data.get(name), str) or not data[name].strip():
            problems.append(f"{name} is missing")
    if isinstance(data.get("source"), str) and not data["source"].startswith("https://"):
        problems.append("source is no https URL")
    if problems:
        raise ImportProblem(f"{plugin_id}: {'; '.join(problems)}")
    return {
        "owner": data["owner"].strip(),
        "source": data["source"].strip(),
        "category": data.get("category") or "",
        "tags": list(data.get("tags") or []),
        "systems": list(data.get("systems") or []),
        "license": data.get("license") or "",
        "title": _texts(data.get("title")),
        "description": _texts(data.get("description")),
    }


def version_fields(plugin_id, data):
    name = f"{plugin_id} {data.get('version', '?')}"
    problems = []
    reviewed = data.get("reviewed")
    if not isinstance(reviewed, dict) or not isinstance(reviewed.get("at"), datetime) or not reviewed.get("by"):
        problems.append("reviewed = {by, at} is missing")
    elif reviewed["at"].tzinfo is None:
        problems.append("reviewed.at has no offset")
    if not isinstance(data.get("version"), str) or index.version_key(data["version"]) == ():
        problems.append("version is no semver version")
    if not isinstance(data.get("download"), str) or not data["download"].startswith("https://"):
        problems.append("download is no https URL")
    if not isinstance(data.get("sha256"), str) or not SHA256.fullmatch(data["sha256"]):
        problems.append("sha256 isn't 64 hex digits")
    if not isinstance(data.get("size"), int) or data["size"] <= 0:
        problems.append("size is no positive number")
    if data.get("tier") not in TIERS:
        problems.append("tier is missing")
    status = data.get("status", "stable")
    if status not in STATUSES:
        problems.append(f"status {status} is unknown")
    elif status != "stable" and not data.get("reason"):
        problems.append(f"a {status} version needs its reason")
    elif status == "blocked" and data.get("reasonType") not in Version.ReasonType.values:
        problems.append("a blocked version needs its reasonType")
    if problems:
        raise ImportProblem(f"{name}: {'; '.join(problems)}")
    return {
        "version": data["version"],
        "download": data["download"],
        "sha256": data["sha256"],
        "size": data["size"],
        "api": data.get("api") or "",
        "tier": data["tier"],
        "status": status,
        "reason": data.get("reason", "") if status != "stable" else "",
        "reason_type": data.get("reasonType", "") if status == "blocked" else "",
        "published": reviewed["at"].astimezone(UTC),
        "accepted_by": str(reviewed["by"]),
    }


def manifest_fields(version):
    """The listing fields of the manifest in ``version``'s archive, or a note why there are
    none."""
    try:
        data = checks.download(version.download)
    except Exception as error:  # noqa: BLE001 (any failed fetch is a note for the operator)
        return None, f"{version}: no texts, the download failed: {error}"
    checked = validate.check_archive(data, expected_sha256=version.sha256)
    if checked.sha256 != version.sha256:
        return None, f"{version}: no texts, the download's sha256 is {checked.sha256}, not the listed one"
    if not checked.manifest:
        return None, f"{version}: no texts, the archive has no readable manifest"
    return checks.listing_fields(checked.manifest), None


def import_listings(folder, *, commit="", fetch=True):
    """Import ``folder/plugins/*.toml``. All or nothing: a problem in any file raises
    ``ImportProblem`` before anything is written."""
    files = read(folder)
    planned = {
        plugin_id: (listing_fields(plugin_id, data), [version_fields(plugin_id, v) for v in data.get("versions", [])])
        for plugin_id, data in files.items()
    }
    reason = f"imported from taflor/registry {commit}".strip()
    outcome = Outcome()
    with transaction.atomic():
        for plugin_id, (fields, versions) in planned.items():
            listing = Listing.objects.select_for_update().filter(plugin_id=plugin_id).first()
            created = listing is None
            if created:
                listing = Listing.objects.create(plugin_id=plugin_id, **fields)
                outcome.listings.append(plugin_id)
                AuditEntry.objects.create(by=BY, action=AuditEntry.Action.IMPORT, plugin_id=plugin_id, reason=reason)
            else:
                differ = [
                    name for name in ("owner", "source", "category", "tags") if getattr(listing, name) != fields[name]
                ]
                if differ:
                    outcome.notes.append(f"{plugin_id}: kept the database's {', '.join(differ)}")
            new = []
            for values in versions:
                current = listing.versions.filter(version=values["version"]).first()
                if current is not None:
                    differ = [name for name in ("download", "sha256", "size") if getattr(current, name) != values[name]]
                    if differ:
                        raise ImportProblem(
                            f"{plugin_id} {values['version']} is in the database with another "
                            f"{', '.join(differ)}: nothing imported"
                        )
                    outcome.skipped += 1
                    continue
                version = Version.objects.create(listing=listing, submission=_submission(plugin_id, values), **values)
                new.append(version)
                outcome.versions.append(str(version))
                AuditEntry.objects.create(
                    by=BY,
                    action=AuditEntry.Action.IMPORT,
                    plugin_id=plugin_id,
                    version=version.version,
                    reason=reason,
                    submission=version.submission,
                )
            newest = checks.newest(listing)
            if fetch and newest in new and (created or not listing.title):
                texts, note = manifest_fields(newest)
                if texts is None:
                    outcome.notes.append(note)
                else:
                    for name in ("kind", "title", "description", "systems", "license"):
                        if texts.get(name):
                            setattr(listing, name, texts[name])
                    listing.save()
            elif created and versions and not fetch:
                outcome.notes.append(f"{plugin_id}: no texts (not fetched), the next Accept sets them")
        index.check(index.build())
    open_states = [Submission.State.QUEUED, Submission.State.REVIEW]
    for name in outcome.versions:
        plugin_id, version = name.split(" ", 1)
        outcome.waiting.extend(
            Submission.objects.filter(state__in=open_states, plugin_id=plugin_id, version=version).order_by("pk")
        )
    return outcome


def _submission(plugin_id, values):
    """The accepted Submission of this version, the record of its acceptance, or None."""
    return (
        Submission.objects.filter(state=Submission.State.ACCEPTED, plugin_id=plugin_id, version=values["version"])
        .filter(listed_versions__isnull=True)
        .order_by("-decided_at")
        .first()
    )
