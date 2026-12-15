"""Where installed plugins come from (SPEC §10.1): each source fetches a plugin
and says what it is, before validation (``installs.validate``) sees it.

Every source returns a ``Fetched``: an archive (``data``) or a folder, the
``source`` record that ``PluginRecord.source`` keeps (its ``type`` is the
policy's word for the source: ``folder``, ``zip``, ``github``,
``manifest_url`` or ``catalog``), the version the source names, and the
sha256 a manifest or catalogue gives. A given sha256 is checked here, so a
``Fetched`` with ``expected_sha256`` is verified (§10.2 hash). Without one the
install is unverified, trust on first use.

- ``from_folder``: a folder on the server (the admin's path).
- ``from_dev_link``: the same, DEBUG only, versioned ``0.0.0-dev+<mtime>``.
- ``from_zip_upload``: an uploaded archive, size-capped.
- ``from_github``: ``owner/repo[@tag]``. A release (the latest, or the one of
  the tag) and its first ``*.zip`` asset that holds ``table-plugin.json``
  (of the first three that fit the cap), else the source archive of the
  tag's commit. A branch head only with ``track_branch``,
  in DEBUG. The token goes to ``api.github.com`` only and is dropped on the
  redirects to the download hosts.
- ``from_manifest_url``: the manifest at the URL (always the latest), then its
  ``download``, checked against its ``sha256``.
- ``from_catalogue``: a version from a catalogue's index, its ``download``
  or else its manifest URL, checked against the index's ``sha256``. A
  blocked version raises ``BlockedVersion``.

A catalogue's index is JSON (``catalogue/v1.json``): a list of plugins, or
``{"plugins": [...]}``, each ``{"id", "versions": [{"version", "manifest",
"download", "sha256", "status", "reason", "reasonType", ...}]}``. The parsers
are lenient: an entry that misses a field or has a wrong type is left out,
never the whole index (``catalogue_versions``, ``parse_catalogue``). A version
is ``stable``, ``yanked`` or ``blocked`` (§10.12). Only a stable version is
offered as the newest (``offered``), a yanked one installs when it is asked
for by its version, and a blocked one never.

``available_version`` answers the on-demand update check (§10.7) of a stored
``source``: the newest version the source offers, None where it has no
check (folders, uploads, branches).

All network access goes through ``installs.fetch``. Errors are ``FetchError``,
with a message for the admin.
"""

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.utils.translation import gettext as _

from taflor_server.installs import fetch as net
from taflor_server.installs.fetch import FetchError

MANIFEST_FILE = "table-plugin.json"
#: The archive cap when the caller gives none (``plugins.max_archive_mb``, §10.10).
DEFAULT_MAX_BYTES = 50 * 1024 * 1024
#: How many ``*.zip`` assets of a release are downloaded in search of the plugin.
MAX_ASSET_TRIES = 3

GITHUB_API = "api.github.com"
GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
GITHUB_SPEC = re.compile(
    r"^(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<repo>[A-Za-z0-9._-]{1,100})"
    r"(?:@(?P<ref>[A-Za-z0-9._/+-]{1,200}))?$"
)
SHA256 = re.compile(r"^[0-9a-f]{64}$")
SEMVER = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<pre>[0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)


@dataclass(frozen=True)
class Fetched:
    """A plugin as its source delivered it, before validation."""

    #: What ``PluginRecord.source`` keeps. Its ``type`` is the policy's source word.
    source: dict
    #: The archive, for the sources that deliver one.
    data: bytes | None = None
    #: The folder, for ``folder`` (a dev link too).
    folder: Path | None = None
    #: The version the source names (a tag, a manifest's, a catalogue's), for
    #: validation to compare with the manifest. None where it names none.
    version: str | None = None
    #: The sha256 the source gave for ``data``. It matched.
    expected_sha256: str | None = None
    #: The sha256 of ``data``.
    sha256: str | None = field(default=None)

    @property
    def verified(self):
        """Whether the archive matched a hash from a manifest or catalogue."""
        return self.expected_sha256 is not None


def _archive(source, data, *, version=None, expected=None):
    digest = hashlib.sha256(data).hexdigest()
    if expected is not None and digest != expected:
        raise FetchError(
            _(
                "The archive's sha256 is %(actual)s, not %(expected)s as its source says."
            )
            % {"actual": digest, "expected": expected}
        )
    return Fetched(
        source=source,
        data=data,
        version=version,
        expected_sha256=expected,
        sha256=digest,
    )


# -- folders and uploads -----------------------------------------------------


def _folder(path):
    folder = Path(path)
    if not folder.is_absolute():
        raise FetchError(
            _("The folder must be an absolute path: %(path)s") % {"path": path}
        )
    folder = folder.resolve()
    if not folder.is_dir():
        raise FetchError(_("No such folder: %(path)s") % {"path": folder})
    if not (folder / MANIFEST_FILE).is_file():
        raise FetchError(
            _("%(path)s has no %(manifest)s.")
            % {"path": folder, "manifest": MANIFEST_FILE}
        )
    return folder


def from_folder(path):
    """A plugin folder on the server. Its version identity is the manifest's
    ``version`` and the tree hash, which validation computes."""
    folder = _folder(path)
    return Fetched(source={"type": "folder", "path": str(folder)}, folder=folder)


def dev_version(folder):
    """``0.0.0-dev+<mtime>``: the newest modification time of the folder's
    files, so a change gives a new version. Symlinks aren't followed."""
    newest = 0
    for item in Path(folder).rglob("*"):
        if item.is_file() and not item.is_symlink():
            newest = max(newest, int(item.lstat().st_mtime))
    return f"0.0.0-dev+{newest}"


def from_dev_link(path):
    """A dev link (``taflor plugin link``): a folder served with ``no-cache``
    and reloaded on change. DEBUG only."""
    if not settings.DEBUG:
        raise FetchError(_("Dev links work only with DEBUG on."))
    folder = _folder(path)
    return Fetched(
        source={"type": "folder", "path": str(folder), "dev": True},
        folder=folder,
        version=dev_version(folder),
    )


def from_zip_upload(upload, *, max_bytes=DEFAULT_MAX_BYTES, filename=""):
    """An uploaded archive: bytes, or a file with ``chunks()`` (Django's
    uploads) or ``read()``. Refused above ``max_bytes``."""
    name = Path(filename or getattr(upload, "name", "") or "").name
    if isinstance(upload, bytes | bytearray):
        data = bytes(upload)
    else:
        size = getattr(upload, "size", None)
        if isinstance(size, int) and size > max_bytes:
            data = None
        else:
            buffer = bytearray()
            chunks = (
                upload.chunks()
                if hasattr(upload, "chunks")
                else iter(lambda: upload.read(64 * 1024), b"")
            )
            for chunk in chunks:
                buffer += chunk
                if len(buffer) > max_bytes:
                    break
            data = bytes(buffer)
    if data is None or len(data) > max_bytes:
        raise FetchError(
            _("The archive is larger than %(size)s MB.")
            % {"size": round(max_bytes / 1024 / 1024, 1)}
        )
    return _archive({"type": "zip", "filename": name}, data)


# -- GitHub ------------------------------------------------------------------


def parse_github(spec):
    """``(owner, repo, ref or None)`` of ``owner/repo[@ref]``."""
    match = GITHUB_SPEC.match((spec or "").strip())
    if not match or match["repo"] in {".", ".."} or ".." in (match["ref"] or ""):
        raise FetchError(
            _(
                "Not a GitHub repository: %(spec)s (expected owner/repo or owner/repo@tag)."
            )
            % {"spec": spec}
        )
    return match["owner"], match["repo"], match["ref"]


class GitHub:
    """GitHub's REST API for one repository, with an optional token that
    only ``api.github.com`` gets."""

    def __init__(self, owner, repo, token=None, max_bytes=DEFAULT_MAX_BYTES):
        self.owner, self.repo = owner, repo
        self.base = f"https://{GITHUB_API}/repos/{quote(owner)}/{quote(repo)}"
        self.secret = {"Authorization": f"Bearer {token}"} if token else None
        self.max_bytes = max_bytes

    def _options(self, accept=None):
        headers = dict(GITHUB_HEADERS)
        if accept:
            headers["Accept"] = accept
        return {
            "headers": headers,
            "secret_headers": self.secret,
            "secret_hosts": {GITHUB_API},
        }

    def json(self, path):
        return net.fetch_json(self.base + path, **self._options())

    def download(self, path):
        """An archive from the API, which redirects to GitHub's download
        hosts. The redirect drops the token."""
        return net.fetch(
            self.base + path,
            max_bytes=self.max_bytes,
            **self._options("application/octet-stream"),
        )

    def release(self, tag=None):
        """The latest release, or the release of ``tag``, None without one."""
        path = f"/releases/tags/{quote(tag, safe='')}" if tag else "/releases/latest"
        try:
            release = self.json(path)
        except FetchError as error:
            if error.status == 404:
                return None
            raise
        return release if isinstance(release, dict) else None

    def is_tag(self, ref):
        try:
            self.json(f"/git/ref/tags/{quote(ref, safe='')}")
        except FetchError as error:
            if error.status == 404:
                return False
            raise
        return True

    def commit(self, ref):
        data = self.json(f"/commits/{quote(ref, safe='')}")
        sha = data.get("sha") if isinstance(data, dict) else None
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise FetchError(_("GitHub sent no commit for %(ref)s.") % {"ref": ref})
        return sha


def holds_manifest(data):
    """Whether the zip ``data`` has ``table-plugin.json`` at its top or in
    its one top folder. Reads the directory only, extracts nothing."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, ValueError):
        return False
    return any(
        name == MANIFEST_FILE
        or (name.count("/") == 1 and name.endswith("/" + MANIFEST_FILE))
        for name in names
    )


def from_github(spec, *, token=None, max_bytes=DEFAULT_MAX_BYTES, track_branch=False):
    """A plugin from GitHub (§10.1): ``owner/repo`` (the latest release) or
    ``owner/repo@tag``. Never a branch head, unless ``track_branch`` (a dev
    install, DEBUG only), which pins the branch's current commit."""
    owner, repo, ref = parse_github(spec)
    github = GitHub(owner, repo, token=token, max_bytes=max_bytes)
    name = f"{owner}/{repo}"
    if track_branch:
        if not settings.DEBUG or not ref:
            raise FetchError(
                _(
                    "Tracking a branch is for development only (DEBUG, owner/repo@branch)."
                )
            )
        commit = github.commit(ref)
        data = github.download(f"/zipball/{commit}")
        source = {
            "type": "github",
            "repo": name,
            "branch": ref,
            "commit": commit,
            "track_branch": True,
        }
        return _archive(source, data)
    release = github.release(ref)
    if release is None:
        if ref is None:
            raise FetchError(_("%(repo)s has no release.") % {"repo": name})
        if not github.is_tag(ref):
            raise FetchError(
                _(
                    "%(ref)s is not a release or tag of %(repo)s. Branches can't be "
                    "installed."
                )
                % {"ref": ref, "repo": name}
            )
        tag = ref
    else:
        tag = release.get("tag_name")
        if not isinstance(tag, str) or not tag:
            raise FetchError(_("GitHub sent a release without a tag."))
    commit = github.commit(tag)
    asset_name, data = None, None
    tries = 0
    for asset in (release or {}).get("assets") or ():
        if not isinstance(asset, dict):
            continue
        asset_name = asset.get("name")
        asset_id, size = asset.get("id"), asset.get("size")
        if not (isinstance(asset_name, str) and asset_name.lower().endswith(".zip")):
            continue
        if not isinstance(asset_id, int):
            continue
        if isinstance(size, int) and size > max_bytes:
            continue
        # Each try downloads a whole archive, so only the first few count.
        tries += 1
        if tries > MAX_ASSET_TRIES:
            break
        candidate = github.download(f"/releases/assets/{asset_id}")
        if holds_manifest(candidate):
            data = candidate
            break
    if data is None:
        asset_name = None
        # By commit, so the archive is the commit the source records, even if
        # the tag moves in between.
        data = github.download(f"/zipball/{commit}")
    source = {
        "type": "github",
        "repo": name,
        "tag": tag,
        "commit": commit,
        "asset": asset_name,
    }
    return _archive(source, data, version=_tag_version(tag))


def _tag_version(tag):
    match = SEMVER.match(tag)
    return tag[1:] if match and tag.startswith("v") else tag


# -- manifest URLs and catalogues --------------------------------------------


def _remote_manifest(url, private_hosts):
    manifest = net.fetch_json(url, private_hosts=private_hosts)
    if not isinstance(manifest, dict):
        raise FetchError(_("%(url)s is not a plugin manifest.") % {"url": url})
    version, download = manifest.get("version"), manifest.get("download")
    sha256 = manifest.get("sha256")
    if not isinstance(version, str) or not version:
        raise FetchError(_("The manifest at %(url)s has no version.") % {"url": url})
    if not isinstance(download, str) or not download.startswith("https://"):
        raise FetchError(
            _("The manifest at %(url)s has no https download.") % {"url": url}
        )
    if sha256 is not None and not (isinstance(sha256, str) and SHA256.match(sha256)):
        raise FetchError(
            _("The manifest at %(url)s has an invalid sha256.") % {"url": url}
        )
    return manifest


def from_manifest_url(url, *, max_bytes=DEFAULT_MAX_BYTES, private_hosts=()):
    """The manifest at ``url`` (always the latest version), then its
    ``download``, an immutable zip of exactly that version, checked against
    its ``sha256`` when it has one."""
    manifest = _remote_manifest(url, private_hosts)
    data = net.fetch(
        manifest["download"], max_bytes=max_bytes, private_hosts=private_hosts
    )
    source = {"type": "manifest_url", "manifest": url, "download": manifest["download"]}
    return _archive(
        source, data, version=manifest["version"], expected=manifest.get("sha256")
    )


#: A version's status in a catalogue (§10.12), and what kind of block it is.
STABLE = "stable"
YANKED = "yanked"
BLOCKED = "blocked"
VERSION_STATUSES = (STABLE, YANKED, BLOCKED)
LISTING_STATUSES = ("listed", "deprecated", BLOCKED)
REASON_TYPES = ("malware", "license", "broken", "other")


class BlockedVersion(FetchError):
    """The catalogue blocks the version that was asked for."""


def _https(value):
    return isinstance(value, str) and value.startswith("https://")


def _block_fields(item, fallback):
    """``(reason, reasonType)`` of a status: a block without a known reason type counts
    as ``other``, the safe reading of an entry the schema refuses."""
    reason = item.get("reason") if isinstance(item.get("reason"), str) else ""
    reason_type = item.get("reasonType")
    if reason_type not in REASON_TYPES:
        reason_type = fallback
    return reason, reason_type


def listings(index, key="plugins"):
    """The listings under ``key`` (``plugins`` or ``extensions``) of a catalogue index, the
    dicts with a text ``id``. A bare list is the plugins of a catalogue before version 1.
    FetchError when the index has no such list."""
    if isinstance(index, list):
        items = index if key == "plugins" else []
    elif isinstance(index, dict):
        items = index.get(key, [] if key != "plugins" else None)
    else:
        items = None
    if not isinstance(items, list):
        raise FetchError(_("The catalogue is not a list of plugins."))
    return [
        item
        for item in items
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]


def catalogue_versions(index, key="plugins"):
    """Every version of the listings under ``key``: ``{id: [entries]}``. Each entry is a
    copy with ``status``, ``reason`` and ``reasonType`` filled in. A blocked listing blocks
    each of its versions, with its reason where the version has none of its own. A version
    without a text ``version`` or a valid ``sha256``, or with an unknown status, is left
    out."""
    result = {}
    for listing in listings(index, key):
        listing_blocked = listing.get("status") == BLOCKED
        listing_reason = _block_fields(listing, "other")
        versions = []
        for entry in listing.get("versions") or ():
            if not (
                isinstance(entry, dict)
                and isinstance(entry.get("version"), str)
                and isinstance(entry.get("sha256"), str)
                and SHA256.match(entry["sha256"])
            ):
                continue
            status = entry.get("status", STABLE)
            if status not in VERSION_STATUSES:
                continue
            entry = dict(entry)
            reason, reason_type = _block_fields(entry, "other")
            if status != BLOCKED and listing_blocked:
                status = BLOCKED
                reason, reason_type = listing_reason
            entry["status"] = status
            entry["reason"] = reason
            entry["reasonType"] = reason_type if status == BLOCKED else ""
            versions.append(entry)
        if versions:
            result[listing["id"]] = versions
    return result


def parse_catalogue(index):
    """The installable plugin versions of a catalogue index: ``{id: [entries]}``, as
    ``catalogue_versions`` gives them, without the blocked ones and those without an https
    ``manifest`` or ``download``."""
    result = {}
    for plugin_id, entries in catalogue_versions(index).items():
        versions = [
            entry
            for entry in entries
            if entry["status"] != BLOCKED
            and (_https(entry.get("manifest")) or _https(entry.get("download")))
        ]
        if versions:
            result[plugin_id] = versions
    return result


def newest_offered(index):
    """``{id: (listing, entry)}``: for each plugin of a catalogue index, its listing's own
    fields and the newest version offered as a new install or update (``parse_catalogue``,
    ``offered``). A plugin without one, or with a blocked listing, is left out. FetchError
    when the index has no list of plugins."""
    versions = parse_catalogue(index)
    meta = {item["id"]: item for item in listings(index)}
    found = {}
    for plugin_id, entries in versions.items():
        by_version = {entry["version"]: entry for entry in offered(entries)}
        newest_version = newest(by_version)
        info = meta.get(plugin_id, {})
        if newest_version is None or info.get("status") == BLOCKED:
            continue
        found[plugin_id] = (info, by_version[newest_version])
    return found


def offered(entries):
    """The entries of ``entries`` that are offered as a new install or update: the stable
    ones."""
    return [entry for entry in entries if entry.get("status", STABLE) == STABLE]


def version_key(version):
    """A sort key for semver ``version``: releases after their pre-releases,
    pre-release identifiers as semver orders them. None for no semver."""
    match = SEMVER.match(version or "")
    if not match:
        return None
    core = (int(match["major"]), int(match["minor"]), int(match["patch"]))
    if match["pre"] is None:
        return (*core, 1, ())
    ids = tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in match["pre"].split(".")
    )
    return (*core, 0, ids)


def newest(versions):
    """The newest of ``versions`` (strings): the newest release, else the
    newest pre-release. None when none is semver."""
    keyed = [(version_key(v), v) for v in versions if version_key(v) is not None]
    releases = [item for item in keyed if item[0][3] == 1]
    pool = releases or keyed
    return max(pool)[1] if pool else None


def from_catalogue(
    index_url,
    plugin_id,
    version=None,
    *,
    index=None,
    max_bytes=DEFAULT_MAX_BYTES,
    private_hosts=(),
):
    """``plugin_id`` from the catalogue at ``index_url``: ``version``, or the
    newest stable one. ``index`` is the index when the caller has fetched it
    already. Its ``download`` is fetched and checked against the index's sha256.
    A version with only a ``manifest`` goes as ``from_manifest_url``, but checked
    against the index's sha256, which a manifest's own can't override.
    ``BlockedVersion`` for a version the catalogue blocks."""
    if index is None:
        index = net.fetch_json(index_url, private_hosts=private_hosts)
    every = {
        entry["version"]: entry
        for entry in catalogue_versions(index).get(plugin_id, ())
    }
    entries = {
        entry["version"]: entry for entry in parse_catalogue(index).get(plugin_id, ())
    }
    if version is None:
        entry = entries.get(
            newest(entry["version"] for entry in offered(entries.values()))
        )
        if entry is None:
            raise FetchError(_("The catalogue has no %(id)s.") % {"id": plugin_id})
    else:
        blocked = every.get(version)
        if blocked is not None and blocked["status"] == BLOCKED:
            raise BlockedVersion(
                _("The catalogue blocks %(id)s %(version)s: %(reason)s")
                % {"id": plugin_id, "version": version, "reason": blocked["reason"]}
            )
        entry = entries.get(version)
        if entry is None:
            raise FetchError(
                _("The catalogue has no %(id)s %(version)s.")
                % {"id": plugin_id, "version": version}
            )
    source = {
        "type": "catalog",
        "catalog": index_url,
        "id": plugin_id,
        "version": entry["version"],
    }
    if _https(entry.get("manifest")):
        source["manifest"] = entry["manifest"]
    if _https(entry.get("download")):
        source["download"] = entry["download"]
        data = net.fetch(
            entry["download"], max_bytes=max_bytes, private_hosts=private_hosts
        )
        return _archive(
            source, data, version=entry["version"], expected=entry["sha256"]
        )
    manifest = _remote_manifest(entry["manifest"], private_hosts)
    if manifest["version"] != entry["version"]:
        raise FetchError(
            _(
                "The catalogue lists %(id)s %(listed)s, but its manifest says %(version)s."
            )
            % {
                "id": plugin_id,
                "listed": entry["version"],
                "version": manifest["version"],
            }
        )
    if manifest.get("sha256") not in (None, entry["sha256"]):
        raise FetchError(
            _("The catalogue's and the manifest's sha256 of %(id)s differ.")
            % {"id": plugin_id}
        )
    data = net.fetch(
        manifest["download"], max_bytes=max_bytes, private_hosts=private_hosts
    )
    source["download"] = manifest["download"]
    return _archive(source, data, version=entry["version"], expected=entry["sha256"])


# -- update checks -----------------------------------------------------------


def available_version(source, *, token=None, private_hosts=(), index=None):
    """The newest version ``source`` (a ``Fetched.source``) offers now, for
    the on-demand update check (§10.7). None for a source without one:
    folders, uploads, tracked branches. A catalogue offers its newest stable
    version, from ``index`` when the caller fetched it already."""
    kind = source.get("type")
    if kind == "github" and not source.get("track_branch"):
        owner, repo, _ref = parse_github(source["repo"])
        release = GitHub(owner, repo, token=token).release()
        tag = release.get("tag_name") if release else None
        return _tag_version(tag) if isinstance(tag, str) and tag else None
    if kind == "manifest_url":
        return _remote_manifest(source["manifest"], private_hosts)["version"]
    if kind == "catalog":
        if index is None:
            index = net.fetch_json(source["catalog"], private_hosts=private_hosts)
        plugins = parse_catalogue(index)
        return newest(
            entry["version"] for entry in offered(plugins.get(source["id"], ()))
        )
    return None
