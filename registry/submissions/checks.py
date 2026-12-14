"""The checks of a submission: fetch its archive or wheel the way a Taflor instance does, run
the registry's validation (``registry_tools.validate``, Taflor's install validator) and compare it
with the newest listed version.

Everything that reaches the network goes through Taflor's safe fetch
(``taflor_server.installs.fetch``, by way of ``registry_tools.fetch``): https only, public addresses
only, a size cap and a deadline.
"""

import difflib
import hashlib
import io
import logging
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.utils.translation import gettext as _
from taflor_server.installs import fetch as net
from taflor_server.installs import validate as taflor_validate

from registry_tools import entries, validate
from registry_tools import fetch as registry_fetch
from submissions.models import Submission

log = logging.getLogger(__name__)
TIERS = ["content", "skin", "iframe", "module"]
# Text files whose changes the review shows line by line.
TEXT_SUFFIXES = {
    "json",
    "js",
    "mjs",
    "css",
    "html",
    "svg",
    "md",
    "txt",
    "py",
    "toml",
    "cfg",
    "ini",
    "typed",
}
TEXT_NAMES = {"METADATA", "RECORD", "WHEEL", "entry_points.txt"}
MAX_DIFF_LINES = 400
MAX_DIFF_TOTAL = 3000


def download(url):
    return registry_fetch.download(url, max_size=settings.MAX_ARCHIVE_BYTES)


def fetch_json(url):
    return net.fetch_json(url)


def tier_rank(tier):
    return TIERS.index(tier) if tier in TIERS else None


def version_key(version):
    """A sort key for semver: the release numbers, then a release above its pre-releases."""
    release, _dash, pre = version.partition("-")
    numbers = tuple(int(part) if part.isdigit() else 0 for part in release.split("."))
    return numbers, not pre, pre


def listing_path(section, plugin_id):
    return entries.path_for(Path(settings.REPO), section, plugin_id)


def listing(section, plugin_id):
    """The listing ``<section>/<id>.toml`` in the registry clone, or None (also for an id
    that can't be one)."""
    try:
        path = listing_path(section, plugin_id)
    except ValueError:
        return None
    return entries.load(path) if path.is_file() else None


def newest(data):
    versions = (data or {}).get("versions") or []
    return max(versions, key=lambda v: version_key(v["version"]), default=None)


def extension_listing(package):
    """The id and listing of the extension whose ``package`` is ``package``, or (None, None)."""
    folder = Path(settings.REPO) / "extensions"
    for path in sorted(folder.glob("*.toml")):
        data = entries.load(path)
        if data.get("package") == package:
            return path.stem, data
    return None, None


class NotYet(Exception):
    """The archive a polled manifest names can't be fetched (yet): the poll tries again."""


class TooLarge(Exception):
    """An archive with more files or more bytes than the service lists."""


def run(submission):
    """Check ``submission`` and store the result. It goes to the review queue, also when the
    checks failed: the maintainer sees why and rejects it with that reason. For a polled
    submission whose archive can't be fetched it raises ``NotYet`` and stores no result."""
    submission.attempts += 1
    submission.save(update_fields=["attempts"])
    check = check_extension if submission.kind == Submission.Kind.EXTENSION else check_plugin
    try:
        if submission.attempts > settings.MAX_CHECK_ATTEMPTS:
            raise RuntimeError(
                _("The checks stopped %(count)s times without a result.") % {"count": submission.attempts - 1}
            )
        result, data = check(submission)
    except NotYet:
        raise
    except Exception as error:  # noqa: BLE001 (a failed fetch or a broken file, for the review)
        log.info("submission %s: %s", submission.pk, error)
        result, data = {"errors": [str(error) or type(error).__name__]}, None
    errors = result.setdefault("errors", [])
    result.setdefault("warnings", [])
    diff = {}
    if result.get("id") and result.get("version"):
        current = listing(submission.section, result["id"])
        if current is not None:
            result["listed"] = True
            result["owner"] = current.get("owner", "")
            result["listing_status"] = current.get("status", "listed")
            if current.get("status") == "blocked":
                errors.append(_("This listing is blocked: %(reason)s") % {"reason": current.get("reason", "")})
            if any(v["version"] == result["version"] for v in current.get("versions", [])):
                errors.append(_("Version %(version)s is listed already.") % {"version": result["version"]})
            elif data is not None:
                diff = compare(submission, current, data, result)
        else:
            result["listed"] = False
    submission.result = result
    submission.diff = diff
    # A polled submission knows its listing and version before the checks.
    submission.plugin_id = (result.get("id") or submission.plugin_id)[:100]
    submission.version = (result.get("version") or submission.version)[:100]
    submission.state = Submission.State.REVIEW
    submission.checked_at = datetime.now(UTC)
    submission.save()
    return submission


def check_plugin(submission):
    url = submission.url
    manifest_url = None
    expected = None
    if urlsplit(url).path.lower().endswith(".zip"):
        download_url = url
    else:
        manifest_url = url
        manifest = fetch_json(url)
        if not isinstance(manifest, dict) or not isinstance(manifest.get("download"), str):
            raise ValueError(_("%(url)s is no plugin manifest with a download.") % {"url": url})
        download_url = manifest["download"]
        expected = manifest.get("sha256")
    try:
        data = download(download_url)
    except registry_fetch.FetchError as error:
        if submission.origin == Submission.Origin.POLL:
            # The release may not be there yet. From the form: an error for the review.
            raise NotYet(str(error)) from error
        raise
    checked = validate.check_archive(data, expected_sha256=expected)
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
        "uses_1_2": list(checked.uses_1_2 or []),
        "warnings": list(checked.warnings or []),
        "errors": list(checked.errors or []),
        "download": download_url,
        "manifest_url": manifest_url,
        "title": title_of(checked.manifest),
        "files": file_list(checked.files) if checked.files else archive_files(data),
    }
    if result["files"] is None:
        result["files"] = []
        result["warnings"].append(too_large())
    if manifest_url and isinstance(manifest, dict):
        for field in ("id", "version"):
            if manifest.get(field) and result[field] and manifest[field] != result[field]:
                result["errors"].append(
                    _("The manifest at the URL has %(field)s %(url_value)s, the archive %(value)s.")
                    % {"field": field, "url_value": manifest[field], "value": result[field]}
                )
    # The form's choice between plugin and system follows the archive.
    if checked.kind:
        submission.kind = Submission.Kind.SYSTEM if checked.kind == "system" else Submission.Kind.PLUGIN
    return result, data


def check_extension(submission):
    url = submission.url
    if not urlsplit(url).path.lower().endswith(".whl"):
        raise ValueError(_("A server extension is submitted as the URL of its wheel (.whl)."))
    data = download(url)
    checked = validate.check_wheel(data)
    listed_id, _data = extension_listing(checked.package) if checked.package else (None, None)
    guess = (checked.package or "").removeprefix("taflor-").removeprefix("taflor_")
    result = {
        "id": listed_id or guess,
        "id_guessed": listed_id is None,
        "version": checked.version or "",
        "package": checked.package or "",
        # A wheel's metadata doesn't name the server API range: the maintainer gives it.
        "api": checked.api or "",
        "license": checked.license or "",
        "title": checked.summary or "",
        "requires_dist": list(checked.requires_dist or []),
        "size": checked.size,
        "sha256": checked.sha256,
        "errors": list(checked.errors or []),
        "warnings": [],
        "download": url,
        "files": archive_files(data, strip_top=False),
    }
    if result["files"] is None:
        result["files"] = []
        result["warnings"].append(too_large())
    return result, data


def too_large():
    return _("The archive has too many files or bytes to list them: no file list and no diff.")


def title_of(manifest):
    title = (manifest or {}).get("title")
    if isinstance(title, dict):
        return title.get("en") or next(iter(title.values()), "")
    return title or ""


def files_of(data, strip_top=True):
    """``{path: bytes}`` of an archive: a plugin's as Taflor reads it (its top folder
    stripped, within Taflor's limits), a wheel's as it is. Empty when it can't be read.
    ``TooLarge`` for a wheel beyond ``MAX_ENTRIES`` files or ``MAX_UNPACKED_BYTES``."""
    if strip_top:
        try:
            return dict(taflor_validate.read_zip(data))
        except taflor_validate.InvalidPlugin:
            return {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = [info for info in archive.infolist() if not info.is_dir()]
            # The sizes the archive declares: zipfile reads no more than that of an entry.
            if len(infos) > settings.MAX_ENTRIES or (
                sum(info.file_size for info in infos) > settings.MAX_UNPACKED_BYTES
            ):
                raise TooLarge
            return {info.filename: archive.read(info) for info in infos}
    except zipfile.BadZipFile, OSError, ValueError, EOFError:
        return {}


def file_list(files):
    return [
        {"path": path, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        for path, content in sorted(files.items())
    ]


def archive_files(data, strip_top=True):
    """The file list of an archive, or None when it is too large to list."""
    try:
        return file_list(files_of(data, strip_top))
    except TooLarge:
        return None


def is_text(path):
    name = path.rsplit("/", 1)[-1]
    return name in TEXT_NAMES or name.rsplit(".", 1)[-1].lower() in TEXT_SUFFIXES


def previous_archive(submission, plugin_id, version):
    """The archive of a listed version: from the mirror, else from the author's URL, and only
    with the sha256 the listing names. None when neither gives it."""
    name = (
        urlsplit(version["download"]).path.rsplit("/", 1)[-1]
        if submission.kind == Submission.Kind.EXTENSION
        else f"{version['version']}.zip"
    )
    for url in (f"{settings.MIRROR_URL}/{plugin_id}/{name}", version["download"]):
        try:
            data = download(url)
        except registry_fetch.FetchError, net.FetchError:
            continue
        if hashlib.sha256(data).hexdigest() == version.get("sha256"):
            return data
    return None


def compare(submission, current, data, result):
    """The difference to the newest listed version: files added, removed and changed, and the
    changed text files line by line."""
    previous = newest(current)
    if previous is None:
        return {}
    diff = {
        "previous": previous["version"],
        "previous_tier": previous.get("tier", ""),
        "previous_api": previous.get("api", ""),
        "previous_dependencies": previous.get("dependencies"),
    }
    old_data = previous_archive(submission, result["id"], previous)
    if old_data is None:
        diff["missing"] = True
        return diff
    strip = submission.kind != Submission.Kind.EXTENSION
    try:
        old, new = files_of(old_data, strip), files_of(data, strip)
    except TooLarge:
        diff["too_large"] = True
        return diff
    if not strip:
        # A wheel's paths carry its version (<package>-<version>.dist-info/).
        old = {rename_dist_info(path): content for path, content in old.items()}
        new = {rename_dist_info(path): content for path, content in new.items()}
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


def rename_dist_info(path):
    top, slash, rest = path.partition("/")
    if top.endswith((".dist-info", ".data")):
        return top.rsplit("-", 1)[0] + top[top.rfind(".") :] + slash + rest
    return path
