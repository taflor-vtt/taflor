"""One version through Taflor's own install validator (``taflor_server.installs.validate``, from
the server of this checkout).

``check_archive`` never raises for a bad file: it fills ``errors``.
"""

import hashlib
import io
import json
import zipfile
from dataclasses import dataclass, field
from types import MappingProxyType

from . import MAX_SIZE, _django

MANIFEST_FILE = "table-plugin.json"
#: The largest manifest read before the validator's own limits apply: a small
#: archive may unpack to gigabytes.
MAX_METADATA_BYTES = 1024 * 1024


@dataclass(frozen=True)
class PluginResult:
    """What the validator found in a plugin archive. With ``errors`` the other fields hold
    what could be read (None where nothing could)."""

    sha256: str
    size: int
    id: str | None = None
    version: str | None = None
    kind: str | None = None
    tier: str | None = None
    api: str | None = None
    protocol: object = None
    license: str | None = None
    #: The archive's manifest, as the author wrote it.
    manifest: dict | None = None
    #: The archive's files (path: bytes), read-only, for the icon and the media.
    files: MappingProxyType = field(default_factory=lambda: MappingProxyType({}))
    warnings: tuple = ()
    errors: tuple = ()

    @property
    def ok(self):
        return not self.errors


def _common_problems(data, sha256, expected_sha256, expected_size):
    errors = []
    if expected_sha256 is not None and sha256 != expected_sha256:
        errors.append(f"sha256 is {sha256}, not {expected_sha256} as the listing says")
    if expected_size is not None and len(data) != expected_size:
        errors.append(f"size is {len(data)} bytes, not {expected_size} as the listing says")
    if len(data) > MAX_SIZE:
        errors.append(f"{len(data)} bytes, more than the registry's {MAX_SIZE}")
    return errors


def _raw_manifest(data):
    """The archive's manifest as plain JSON, read without the validator, or None."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [name for name in archive.namelist() if name.endswith(MANIFEST_FILE)]
            # The validator accepts the manifest at the root or in one top folder.
            names.sort(key=lambda name: name.count("/"))
            if not names or names[0].count("/") > 1:
                return None
            if archive.getinfo(names[0]).file_size > MAX_METADATA_BYTES:
                return None
            raw = json.loads(archive.read(names[0]))
    except zipfile.BadZipFile, ValueError, KeyError, OSError:
        return None
    return raw if isinstance(raw, dict) else None


def check_archive(data, *, expected_sha256=None, expected_size=None):
    """Check the plugin archive ``data`` as an instance checks an install: the archive rules,
    the manifest, the data files and the tier. ``expected_sha256`` and ``expected_size`` are
    what the listing says."""
    _django.setup()
    from taflor_server.installs import validate

    sha256 = hashlib.sha256(data).hexdigest()
    errors = _common_problems(data, sha256, expected_sha256, expected_size)
    raw = _raw_manifest(data)
    try:
        files = validate.read_zip(data)
        checked = validate.check(files, archive_sha256=sha256)
    except validate.InvalidPlugin as refused:
        errors.extend(refused.errors)
        manifest = raw or {}
        return PluginResult(
            sha256=sha256,
            size=len(data),
            id=_text(manifest.get("id")),
            version=_text(manifest.get("version")),
            kind=_text(manifest.get("kind")),
            api=_text(manifest.get("api")),
            license=_text(manifest.get("license")),
            manifest=raw,
            errors=tuple(errors),
        )
    manifest = checked.manifest
    return PluginResult(
        sha256=sha256,
        size=len(data),
        id=checked.id,
        version=checked.version,
        kind=checked.kind,
        tier=checked.tier,
        api=manifest.get("api"),
        protocol=manifest.get("protocol"),
        license=manifest.get("license"),
        manifest=manifest,
        files=checked.files,
        warnings=tuple(checked.warnings),
        errors=tuple(errors),
    )


def _text(value):
    return value if isinstance(value, str) else None
