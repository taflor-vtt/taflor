"""The listing format: one TOML file per listing, ``plugins/<id>.toml`` or
``extensions/<id>.toml`` (Taflor's reference "Plugin registry", #entry).

``load`` and ``loads`` read a listing, ``dump`` writes it in a stable order (versions newest
first), so accepting a version changes only its lines, and ``problems`` checks it without the
network. Values are what tomllib returns: ``reviewed.at`` is an aware datetime.
"""

import datetime
import json
import re
import tomllib
from pathlib import Path

from . import MAX_SIZE, semver

SECTIONS = ("plugins", "extensions")

ID = re.compile(r"[a-z0-9][a-z0-9-]{1,31}")
SHA256 = re.compile(r"[0-9a-f]{64}")
SHORT_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
LANG = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*")
PACKAGE = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?")

CATEGORIES = ("system", "dice", "props", "maps", "tokens", "ui", "sound", "content", "tools")
TIERS = ("content", "skin", "iframe", "module")
LISTING_STATUSES = ("listed", "deprecated", "blocked")
VERSION_STATUSES = ("stable", "yanked", "blocked")
REASON_TYPES = ("malware", "license", "broken", "other")

#: The order ``dump`` writes, which is also every field a listing may have.
LISTING_FIELDS = (
    "owner",
    "source",
    "path",
    "package",
    "plugin",
    "manifest",
    "title",
    "description",
    "license",
    "category",
    "tags",
    "systems",
    "homepage",
    "status",
    "reason",
    "reasonType",
)
VERSION_FIELDS = (
    "version",
    "download",
    "manifest",
    "sha256",
    "size",
    "api",
    "tier",
    "dependencies",
    "status",
    "reason",
    "reasonType",
    "reviewed",
)
#: Only in an extension's file.
EXTENSION_ONLY = frozenset({"package", "plugin"})
EXTENSION_VERSION_ONLY = frozenset({"dependencies"})
PLUGIN_VERSION_ONLY = frozenset({"tier", "manifest"})


def path_for(root, section, listing_id):
    """Where the listing ``listing_id`` of ``section`` lives below the repository ``root``."""
    if section not in SECTIONS:
        raise ValueError(f"not a section: {section!r}")
    if not isinstance(listing_id, str) or not ID.fullmatch(listing_id):
        raise ValueError(f"not an id: {listing_id!r}")
    return Path(root) / section / f"{listing_id}.toml"


def listings(root, section):
    """The ids and paths of the listings of ``section``, sorted by id."""
    folder = Path(root) / section
    return sorted((path.stem, path) for path in folder.glob("*.toml"))


def loads(text):
    return tomllib.loads(text)


def load(path):
    return loads(Path(path).read_text(encoding="utf-8"))


def add_version(data, version):
    """A copy of the listing ``data`` with ``version`` added, versions newest first.
    ``ValueError`` if that version is listed already."""
    versions = list(data.get("versions", []))
    if any(listed.get("version") == version.get("version") for listed in versions):
        raise ValueError(f"version {version.get('version')} is listed already")
    versions.append(dict(version))
    return {**data, "versions": _sorted_versions(versions)}


def _sorted_versions(versions):
    if all(semver.valid(item.get("version")) for item in versions):
        return sorted(versions, key=lambda item: semver.key(item["version"]), reverse=True)
    return versions


# Writing


def dump(data):
    """The listing ``data`` as TOML: the fields in ``LISTING_FIELDS`` order, then one
    ``[[versions]]`` table per version, newest first, each in ``VERSION_FIELDS`` order. Fields
    outside those orders follow, sorted, so nothing is lost."""
    lines = []
    for key in _ordered(data, LISTING_FIELDS, skip={"versions"}):
        lines.append(f"{_key(key)} = {_value(data[key])}")
    for version in _sorted_versions(list(data.get("versions", []))):
        lines.append("")
        lines.append("[[versions]]")
        for key in _ordered(version, VERSION_FIELDS):
            lines.append(f"{_key(key)} = {_value(version[key])}")
    return "\n".join(lines) + "\n"


def _ordered(data, order, skip=()):
    known = [key for key in order if key in data]
    rest = sorted(key for key in data if key not in order and key not in skip)
    return known + rest


BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")


def _key(key):
    return key if BARE_KEY.fullmatch(key) else _string(key)


def _string(text):
    # A JSON string is a TOML basic string: the same escapes, \uXXXX included.
    return json.dumps(text, ensure_ascii=False)


def _value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, datetime.datetime):
        if value.tzinfo is None:
            raise ValueError(f"a time without its offset: {value}")
        value = value.astimezone(datetime.UTC)
        pattern = "%Y-%m-%dT%H:%M:%S.%fZ" if value.microsecond else "%Y-%m-%dT%H:%M:%SZ"
        return value.strftime(pattern)
    if isinstance(value, list):
        return "[" + ", ".join(_value(item) for item in value) + "]"
    if isinstance(value, dict):
        if not value:
            return "{}"
        items = ", ".join(f"{_key(key)} = {_value(item)}" for key, item in value.items())
        return "{ " + items + " }"
    raise ValueError(f"no TOML for {type(value).__name__}: {value!r}")


# Checking


def problems(data, *, section, id):
    """What is wrong with the listing ``data`` of ``section`` ("plugins" or "extensions") named
    ``id``: one line each, empty when it is fine. Needs no network."""
    if section not in SECTIONS:
        raise ValueError(f"not a section: {section!r}")
    found = []
    extension = section == "extensions"
    if not ID.fullmatch(id or ""):
        found.append(f"the file name {id!r} is no id (a-z, 0-9 and -, 2 to 32 characters)")
    allowed = set(LISTING_FIELDS) | {"versions"}
    if not extension:
        allowed -= EXTENSION_ONLY
    for key in sorted(set(data) - allowed):
        found.append(f"unknown field {key!r}")

    _need_text(found, data, "owner", max_length=128)
    _need_url(found, data, "source", required=True)
    _optional_url(found, data, "manifest")
    _optional_url(found, data, "homepage")
    if "path" in data and not _relative_path(data["path"]):
        found.append("path: a folder inside the source repository, such as plugins/clocks")
    if extension:
        if not isinstance(data.get("package"), str) or not PACKAGE.fullmatch(data["package"]):
            found.append("package: the wheel's distribution name, lower case, - for _ and .")
        if "plugin" in data and not ID.fullmatch(str(data["plugin"])):
            found.append("plugin: the id of the client plugin it belongs to")
        if "title" not in data:
            found.append("title: an extension's listing needs one (its wheel has none)")
    for key in ("title", "description"):
        if key in data:
            found.extend(f"{key}: {problem}" for problem in _localized_problems(data[key]))
    if "license" in data:
        _need_text(found, data, "license", max_length=256)
    if "category" in data and data["category"] not in CATEGORIES:
        found.append(f"category: one of {', '.join(CATEGORIES)}")
    if "tags" in data:
        tags = data["tags"]
        if (
            not isinstance(tags, list)
            or len(tags) > 8
            or len(set(map(str, tags))) != len(tags)
            or not all(isinstance(tag, str) and SHORT_NAME.fullmatch(tag) for tag in tags)
        ):
            found.append("tags: at most 8 different short names (a-z, 0-9 and -)")
    if "systems" in data:
        found.extend(_systems_problems(data["systems"]))
    found.extend(_status_problems(data, LISTING_STATUSES, "listed"))

    versions = data.get("versions", [])
    if not isinstance(versions, list):
        found.append("versions: a list of [[versions]] tables")
        return found
    seen = set()
    for index, version in enumerate(versions):
        where = f"versions[{index}]"
        if not isinstance(version, dict):
            found.append(f"{where}: a table")
            continue
        number = version.get("version")
        if isinstance(number, str):
            where = f"version {number}"
        found.extend(f"{where}: {problem}" for problem in _version_problems(version, extension))
        if number in seen:
            found.append(f"{where}: listed twice")
        seen.add(number)
    return found


def _version_problems(version, extension):
    found = []
    allowed = set(VERSION_FIELDS)
    allowed -= PLUGIN_VERSION_ONLY if extension else EXTENSION_VERSION_ONLY
    for key in sorted(set(version) - allowed):
        found.append(f"unknown field {key!r}")
    if not semver.valid(version.get("version")):
        found.append("version: a strict semantic version, such as 1.2.0")
    elif "+" in version["version"]:
        found.append("version: no build metadata (+…), which installs refuse")
    _need_url(found, version, "download", required=True)
    download = version.get("download")
    if extension and isinstance(download, str) and not download.split("?")[0].endswith(".whl"):
        found.append("download: an extension's download is a wheel, ending in .whl")
    _optional_url(found, version, "manifest")
    if not isinstance(version.get("sha256"), str) or not SHA256.fullmatch(version["sha256"]):
        found.append("sha256: 64 lower-case hex digits")
    size = version.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_SIZE:
        found.append(f"size: the size in bytes, at most {MAX_SIZE}")
    if "api" in version or extension:
        _need_text(found, version, "api", max_length=128)
    if not extension and version.get("tier") not in TIERS:
        found.append(f"tier: the validator's tier, one of {', '.join(TIERS)}")
    if extension:
        dependencies = version.get("dependencies")
        if not isinstance(dependencies, list) or not all(
            isinstance(item, str) and 0 < len(item) <= 256 for item in dependencies
        ):
            found.append("dependencies: the wheel's Requires-Dist as a list ([] for none)")
    found.extend(_status_problems(version, VERSION_STATUSES, "stable"))
    reviewed = version.get("reviewed")
    if not (
        isinstance(reviewed, dict)
        and set(reviewed) == {"by", "at"}
        and isinstance(reviewed["by"], str)
        and reviewed["by"].strip()
        and isinstance(reviewed["at"], datetime.datetime)
        and reviewed["at"].tzinfo is not None
    ):
        found.append('reviewed: {by = "<who>", at = <a time with its offset, such as 2026-12-11T08:00:00Z>}')
    return found


def _status_problems(data, statuses, default):
    found = []
    status = data.get("status", default)
    if status not in statuses:
        found.append(f"status: one of {', '.join(statuses)}")
        return found
    needs_reason = status not in (default, "listed", "stable")
    if needs_reason:
        if not isinstance(data.get("reason"), str) or not data["reason"].strip():
            found.append(f"reason: a {status} status needs one")
    elif "reason" in data:
        found.append(f"reason: only with a status other than {default}")
    if status == "blocked":
        if data.get("reasonType") not in REASON_TYPES:
            found.append(f"reasonType: a block needs one of {', '.join(REASON_TYPES)}")
    elif "reasonType" in data:
        found.append("reasonType: only with status blocked")
    return found


def _need_text(found, data, key, *, max_length):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        found.append(f"{key}: a text of at most {max_length} characters")


def _need_url(found, data, key, *, required):
    value = data.get(key)
    if value is None and not required:
        return
    if not isinstance(value, str) or not value.startswith("https://") or len(value) <= 8:
        found.append(f"{key}: an https URL")


def _optional_url(found, data, key):
    _need_url(found, data, key, required=False)


def _relative_path(value):
    if not isinstance(value, str) or not value or value.startswith("/"):
        return False
    return all(part not in ("", ".", "..") for part in value.split("/"))


def _localized_problems(value):
    if not isinstance(value, dict) or "en" not in value:
        return ['a table of texts by language, with en, such as {en = "…", de = "…"}']
    found = []
    for lang, text in value.items():
        if not LANG.fullmatch(lang):
            found.append(f"{lang!r} is no language tag")
        if not isinstance(text, str) or not text.strip():
            found.append(f"the {lang} text is empty")
    return found


def _systems_problems(systems):
    if not isinstance(systems, list):
        return ['systems: a list of {id = "…", version = "…"}']
    found = []
    for system in systems:
        if (
            not isinstance(system, dict)
            or not set(system) <= {"id", "version"}
            or not ID.fullmatch(str(system.get("id", "")))
            or ("version" in system and not isinstance(system["version"], str))
        ):
            found.append(f'systems: {system!r} is no {{id = "…", version = "…"}}')
    return found
