"""The cockpit's "What's new": the changelog's section of the installed version.

The package carries ``CHANGELOG.md`` (``taflor_server/CHANGELOG.md``, a link to the repository's),
so this reads no outside service. A pre-release (a development version) shows the newest
release before it.
"""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import taflor_server
from taflor_server.markup import markup_html

CHANGELOG = Path(taflor_server.__file__).resolve().parent / "CHANGELOG.md"

SECTION_RE = re.compile(r"^## (\d+)\.(\d+)\.(\d+)\s*(?:\((?P<date>[^)]*)\))?\s*$")
GROUP_RE = re.compile(r"^### (?P<title>.+?)\s*$")
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)")

#: The entries the panel shows of a section, as their first sentence.
PANEL_ENTRIES = 4


@dataclass
class Entry:
    html: str
    summary: str


@dataclass
class Release:
    version: str
    date: str
    groups: list = field(default_factory=list)

    @property
    def entries(self):
        return [entry for _title, entries in self.groups for entry in entries]

    def highlights(self):
        return self.entries[:PANEL_ENTRIES]


def first_sentence(text):
    """The text up to its first full stop that ends a sentence, without Markdown links."""
    plain = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", " ".join(text.split()))
    match = re.match(r"(.+?[.!?])(\s|$)", plain)
    return match.group(1) if match else plain


def parse(text):
    """``[Release]`` of a changelog, newest first."""
    releases, release, group, item = [], None, None, None

    def close_item():
        nonlocal item
        if item is not None and group is not None:
            body = "\n".join(item)
            group[1].append(
                Entry(
                    html=markup_html(body, strip=True),
                    summary=markup_html(first_sentence(body), strip=True),
                )
            )
        item = None

    for line in text.splitlines():
        section = SECTION_RE.match(line)
        if section:
            close_item()
            release = Release(
                ".".join(section.groups()[:3]), section.group("date") or ""
            )
            releases.append(release)
            group = None
            continue
        if release is None:
            continue
        heading = GROUP_RE.match(line)
        if heading:
            close_item()
            group = (heading.group("title"), [])
            release.groups.append(group)
        elif line.startswith("- "):
            close_item()
            item = [line[2:]]
        elif item is not None and line.startswith("  ") and line.strip():
            item.append(line.strip())
        elif not line.strip():
            close_item()
    close_item()
    return releases


def _number(version):
    match = VERSION_RE.match(version)
    return tuple(int(part) for part in match.groups()) if match else (0, 0, 0)


@lru_cache(maxsize=4)
def _releases(path, mtime):
    return parse(Path(path).read_text(encoding="utf-8"))


def current(version=None, path=CHANGELOG):
    """The ``Release`` of ``version`` (the installed one), else the newest one before it, or
    None without a changelog."""
    try:
        releases = _releases(str(path), path.stat().st_mtime)
    except OSError:
        return None
    version = version or taflor_server.__version__
    installed = _number(version)
    # A pre-release (1.1.0.dev0, 1.1.0rc1) comes before its release.
    before = bool(re.match(r"^\d+\.\d+\.\d+\S", version))
    for release in releases:
        number = _number(release.version)
        if number < installed or (number == installed and not before):
            return release
    return None
