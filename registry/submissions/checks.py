"""The checks of a submission: fetch its release zip the way a Taflor instance does, run Taflor's
install validator (``registry_tools.validate``) and compare it with the newest listed version.

Everything that reaches the network goes through Taflor's safe fetch
(``taflor_server.installs.fetch``, by way of ``registry_tools.fetch``): https only, public addresses
only, a size cap and a deadline.
"""

import difflib
import hashlib
import logging
from datetime import UTC, datetime
from urllib.parse import urlsplit

from django.conf import settings
from django.utils.translation import gettext as _
from taflor_server.installs import fetch as net
from taflor_server.installs import validate as taflor_validate

from registry_tools import fetch as registry_fetch
from registry_tools import validate
from submissions.index import version_key
from submissions.models import Listing, Submission

log = logging.getLogger(__name__)
TIERS = ["content", "skin", "iframe", "module"]
# Text files whose changes the review shows line by line.
TEXT_SUFFIXES = {"json", "js", "mjs", "css", "html", "svg", "md", "txt"}
MAX_DIFF_LINES = 400
MAX_DIFF_TOTAL = 3000


def download(url):
    return registry_fetch.download(url, max_size=settings.MAX_ARCHIVE_BYTES)


def tier_rank(tier):
    return TIERS.index(tier) if tier in TIERS else None


def listing_of(plugin_id):
    return Listing.objects.filter(plugin_id=plugin_id).first() if plugin_id else None


def newest(listing):
    """The newest listed version of ``listing``, or None."""
    return max(listing.versions.all(), key=lambda v: version_key(v.version), default=None)


def run(submission):
    """Check ``submission`` and store the result. It goes to the review queue, also when the
    checks failed: the maintainer sees why and rejects it with that reason."""
    submission.attempts += 1
    submission.save(update_fields=["attempts"])
    try:
        if submission.attempts > settings.MAX_CHECK_ATTEMPTS:
            raise RuntimeError(
                _("The checks stopped %(count)s times without a result.") % {"count": submission.attempts - 1}
            )
        result, data = check_plugin(submission)
    except Exception as error:  # noqa: BLE001 (a failed fetch or a broken file, for the review)
        log.info("submission %s: %s", submission.pk, error)
        result, data = {"errors": [str(error) or type(error).__name__]}, None
    errors = result.setdefault("errors", [])
    result.setdefault("warnings", [])
    diff = {}
    if result.get("id") and result.get("version"):
        current = listing_of(result["id"])
        result["listed"] = current is not None
        if current is not None:
            result["owner"] = current.owner
            if current.versions.filter(version=result["version"]).exists():
                errors.append(_("Version %(version)s is listed already.") % {"version": result["version"]})
            elif data is not None:
                diff = compare(current, data)
    submission.result = result
    submission.diff = diff
    submission.plugin_id = (result.get("id") or "")[:100]
    submission.version = (result.get("version") or "")[:100]
    submission.state = Submission.State.REVIEW
    submission.checked_at = datetime.now(UTC)
    submission.save()
    return submission


def check_plugin(submission):
    url = submission.url
    if not urlsplit(url).path.lower().endswith(".zip"):
        raise ValueError(_("The URL must name the release zip (.zip)."))
    data = download(url)
    checked = validate.check_archive(data)
    result = {
        "id": checked.id or "",
        "version": checked.version or "",
        "kind": checked.kind or "",
        "tier": checked.tier or "",
        "tier_rank": tier_rank(checked.tier),
        "api": checked.api or "",
        "protocol": checked.protocol,
        "license": checked.license or "",
        "size": checked.size,
        "sha256": checked.sha256,
        "warnings": list(checked.warnings or []),
        "errors": list(checked.errors or []),
        "download": url,
        "title": title_of(checked.manifest),
        "listing": listing_fields(checked.manifest or {}),
        "files": file_list(checked.files) if checked.files else file_list(files_of(data)),
    }
    if checked.kind:
        submission.kind = Submission.Kind.SYSTEM if checked.kind == "system" else Submission.Kind.PLUGIN
    return result, data


def listing_fields(manifest):
    """The listing fields the manifest gives, as the index writes them: kind, title and
    description by language, category, tags, systems and licence."""
    fields = {}
    for name in ("title", "description"):
        value = manifest.get(name)
        if isinstance(value, str) and value:
            fields[name] = {"en": value}
        elif isinstance(value, dict) and value:
            fields[name] = value
    for name in ("kind", "category", "license"):
        if isinstance(manifest.get(name), str) and manifest[name]:
            fields[name] = manifest[name]
    for name in ("tags", "systems"):
        if isinstance(manifest.get(name), list) and manifest[name]:
            fields[name] = manifest[name]
    return fields


def title_of(manifest):
    title = (manifest or {}).get("title")
    if isinstance(title, dict):
        return title.get("en") or next(iter(title.values()), "")
    return title or ""


def files_of(data):
    """``{path: bytes}`` of a plugin archive as Taflor reads it: its top folder stripped,
    within Taflor's limits. Empty when it can't be read."""
    try:
        return dict(taflor_validate.read_zip(data))
    except taflor_validate.InvalidPlugin:
        return {}


def file_list(files):
    return [
        {"path": path, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        for path, content in sorted(files.items())
    ]


def is_text(path):
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower() in TEXT_SUFFIXES


def previous_archive(version):
    """The archive of a listed version from its author's URL, and only with the sha256 the
    registry recorded. None when the URL fails or gives other bytes."""
    try:
        data = download(version.download)
    except registry_fetch.FetchError, net.FetchError:
        return None
    return data if hashlib.sha256(data).hexdigest() == version.sha256 else None


def compare(current, data):
    """The difference to the newest listed version: files added, removed and changed, and the
    changed text files line by line. Without the previous archive (its URL fails or gives
    other bytes now) only ``missing``."""
    previous = newest(current)
    if previous is None:
        return {}
    diff = {"previous": previous.version, "previous_tier": previous.tier, "previous_api": previous.api}
    old_data = previous_archive(previous)
    if old_data is None:
        diff["missing"] = True
        return diff
    old, new = files_of(old_data), files_of(data)
    diff["added"] = sorted(set(new) - set(old))
    diff["removed"] = sorted(set(old) - set(new))
    changed = sorted(path for path in set(old) & set(new) if old[path] != new[path])
    diff["changed"] = changed
    texts, total = [], 0
    for path in changed + diff["added"]:
        if not is_text(path) or total >= MAX_DIFF_TOTAL:
            continue
        before = old.get(path, b"").decode("utf-8", "replace").splitlines()
        after = new[path].decode("utf-8", "replace").splitlines()
        lines = list(difflib.unified_diff(before, after, f"a/{path}", f"b/{path}", lineterm=""))
        cut = len(lines) > MAX_DIFF_LINES
        lines = lines[:MAX_DIFF_LINES]
        total += len(lines)
        texts.append({"path": path, "lines": lines, "cut": cut})
    diff["texts"] = texts
    diff["cut"] = total >= MAX_DIFF_TOTAL
    return diff
