"""The index: ``index.json`` in ``settings.PUBLIC_DIR``, which nginx serves as
``https://taflor.org/registry/index.json`` (SPEC §10.12).

It is a catalogue/v1 of ``@taflor/protocol``, unsigned, with the plugins and systems only. Each
version names the author's own download and the sha256 the checks computed, and the registry
keeps no copy: no ``manifest``, ``icon``, ``media``, ``extensions``, ``expires`` or
``signatures``. A blocked version stays with its status, reason and reasonType but without
``download``, so no instance installs it and every instance learns of the block. A listing
without a version stays out.

``write`` builds the index from the database, validates it against the schema, and replaces the
file in one rename, so nginx serves either the old index or the new one. It writes nothing while
the database holds no listing, and keeps the file that is there: a fresh database before the
import of the listings must not publish an empty registry.
"""

import fcntl
import json
import logging
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import taflor_protocol
from django.conf import settings
from taflor_server.installs import sources

from submissions.models import Listing, Version

log = logging.getLogger(__name__)

FILE_NAME = "index.json"


class InvalidIndex(Exception):
    """The index the database gives doesn't validate against catalogue/v1."""


def timestamp(moment):
    return moment.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def version_key(version):
    """A sort key for semver, as instances order versions (``sources.version_key``). The
    validator accepts only semver versions, so the fallback for another string is only a guard
    and sorts it first."""
    return sources.version_key(version) or ()


def version_entry(version):
    entry = {"version": version.version}
    if version.status != Version.Status.BLOCKED:
        entry["download"] = version.download
    entry["sha256"] = version.sha256
    entry["size"] = version.size
    if version.api:
        entry["api"] = version.api
    entry["tier"] = version.tier
    entry["status"] = version.status
    if version.status != Version.Status.STABLE:
        entry["reason"] = version.reason
    if version.status == Version.Status.BLOCKED:
        entry["reasonType"] = version.reason_type
    entry["published"] = timestamp(version.published)
    return entry


def listing_entry(listing, versions):
    entry = {"id": listing.plugin_id}
    for field in ("kind", "title", "description", "category", "tags", "systems", "license", "source", "owner"):
        value = getattr(listing, field)
        if value:
            entry[field] = value
    entry["versions"] = [version_entry(v) for v in sorted(versions, key=lambda v: version_key(v.version), reverse=True)]
    return entry


def build(now=None):
    """The index as a dict, from the listings and versions in the database."""
    by_listing = {}
    for version in Version.objects.all():
        by_listing.setdefault(version.listing_id, []).append(version)
    plugins = [
        listing_entry(listing, by_listing[listing.pk]) for listing in Listing.objects.all() if listing.pk in by_listing
    ]
    return {
        "catalogueVersion": 1,
        "generated": timestamp(now or datetime.now(UTC)),
        "plugins": plugins,
    }


def problems(index):
    """What makes ``index`` invalid against catalogue/v1, one line each."""
    validator = taflor_protocol.validator("catalogue/v1.json")
    return [f"{error.json_path}: {error.message}" for error in validator.iter_errors(index)]


def check(index):
    found = problems(index)
    if found:
        raise InvalidIndex("; ".join(found))
    return index


def path():
    return Path(settings.PUBLIC_DIR) / FILE_NAME


def write():
    """Write the index from the database, or nothing while there is no listing. Returns the
    path written, or None. ``InvalidIndex`` when the data doesn't validate, the old file kept.
    A lock next to the file keeps two writers apart, and each writes what the database holds
    at that moment, so the last write is the newest state."""
    folder = Path(settings.PUBLIC_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".index.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if not Listing.objects.exists():
                log.info("no listing yet: %s left as it is", path())
                return None
            index = check(build())
            text = json.dumps(index, ensure_ascii=False, indent=2) + "\n"
            handle, temporary = tempfile.mkstemp(dir=folder, prefix=".index-", suffix=".json")
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as out:
                    out.write(text)
                    out.flush()
                    os.fsync(out.fileno())
                # mkstemp makes the file 0600, and nginx reads it as another user.
                os.chmod(temporary, 0o644)
                os.replace(temporary, path())
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
            return path()
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
