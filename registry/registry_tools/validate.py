"""One version through Taflor's own install validator (``taflor_server.installs.validate``, the
release uv.lock pins), and a wheel through the registry's checks.

``check_archive`` and ``check_wheel`` never raise for a bad file: they fill ``errors``.
"""

import email.parser
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from types import MappingProxyType

from . import FIELDS_1_2, MAX_SIZE, _django

MANIFEST_FILE = "table-plugin.json"
#: The largest manifest or METADATA read before the validator's own limits apply: a small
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
    #: The manifest fields added in Taflor 1.2 that it uses, sorted.
    uses_1_2: tuple = ()
    #: The archive's files (path: bytes), read-only, for the icon and the media.
    files: MappingProxyType = field(default_factory=lambda: MappingProxyType({}))
    warnings: tuple = ()
    errors: tuple = ()

    @property
    def ok(self):
        return not self.errors


@dataclass(frozen=True)
class WheelResult:
    sha256: str
    size: int
    package: str | None = None
    version: str | None = None
    requires_dist: tuple = ()
    #: The server API range: a wheel's metadata doesn't carry it (the descriptor does, in
    #: code), so the listing gives it. Always None here.
    api: str | None = None
    #: The metadata's licence (License-Expression, else License), or None.
    license: str | None = None
    summary: str | None = None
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
    uses_1_2 = tuple(sorted(FIELDS_1_2 & set(raw or {})))
    try:
        files = validate.read_zip(data)
        checked = validate.check(files, archive_sha256=sha256)
    except validate.InvalidPlugin as refused:
        errors.extend(refused.errors)
        if uses_1_2 and _knows_1_2() is False:
            errors.append(
                f"the manifest uses fields of Taflor 1.2 ({', '.join(uses_1_2)}), which the "
                "pinned taflor-server doesn't know yet: raise its pin to 1.2 or later"
            )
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
            uses_1_2=uses_1_2,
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
        uses_1_2=tuple(sorted(FIELDS_1_2 & set(manifest))),
        files=checked.files,
        warnings=tuple(checked.warnings),
        errors=tuple(errors),
    )


def _text(value):
    return value if isinstance(value, str) else None


def _knows_1_2():
    """Whether the pinned taflor-server's manifest schema has the 1.2 fields."""
    import taflor_protocol

    return "icon" in taflor_protocol.schema("manifest/v2.json").get("properties", {})


def normalise(name):
    """A distribution name as PEP 503 compares it."""
    return re.sub(r"[-_.]+", "-", name).lower()


def check_wheel(data, *, package=None, version=None, expected_sha256=None, expected_size=None):
    """Check the wheel ``data``: a zip with one ``.dist-info/METADATA``, whose Name and Version
    are ``package`` and ``version`` where given. Returns its Requires-Dist for the listing's
    ``dependencies``."""
    sha256 = hashlib.sha256(data).hexdigest()
    errors = _common_problems(data, sha256, expected_sha256, expected_size)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [
                name for name in archive.namelist() if name.count("/") == 1 and name.endswith(".dist-info/METADATA")
            ]
            if len(names) != 1:
                errors.append("a wheel has exactly one <name>.dist-info/METADATA")
                return WheelResult(sha256=sha256, size=len(data), errors=tuple(errors))
            if archive.getinfo(names[0]).file_size > MAX_METADATA_BYTES:
                errors.append(f"its METADATA is larger than {MAX_METADATA_BYTES} bytes")
                return WheelResult(sha256=sha256, size=len(data), errors=tuple(errors))
            metadata = archive.read(names[0]).decode("utf-8")
    except (zipfile.BadZipFile, UnicodeDecodeError, OSError) as error:
        errors.append(f"no wheel: {error}")
        return WheelResult(sha256=sha256, size=len(data), errors=tuple(errors))
    message = email.parser.Parser().parsestr(metadata)
    name = message.get("Name")
    found_version = message.get("Version")
    if not name or not found_version:
        errors.append("METADATA has no Name or no Version")
    if package is not None and name and normalise(name) != normalise(package):
        errors.append(f"the wheel is {name!r}, not the listing's package {package!r}")
    if version is not None and found_version and found_version != version:
        errors.append(f"the wheel's version is {found_version}, not {version}")
    return WheelResult(
        sha256=sha256,
        size=len(data),
        package=normalise(name) if name else None,
        version=found_version,
        requires_dist=tuple(message.get_all("Requires-Dist") or ()),
        license=message.get("License-Expression") or message.get("License"),
        summary=message.get("Summary"),
        errors=tuple(errors),
    )
