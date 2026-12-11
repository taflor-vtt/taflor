#!/usr/bin/env python3
"""Render the product page sources in website/src into a dist directory.

HTML files may contain `<!-- include: partials/<file> -->`; the marker is
replaced by that file's content (relative to src/, nested includes allowed).
partials/ and placeholders/ are not copied. `--placeholder NAME` renders
placeholders/NAME/index.html to NAME/index.html, for docs and demo builds
that are not there yet.

`--changelog CHANGELOG.md` fills `<!-- release: version -->` and
`<!-- release: date -->` with the newest release of that file (its first
heading `## X.Y.Z (YYYY-MM-DD)`): the version, and the date as a `<time>`
element written in the page's language (its `<html lang>`, English or German).
`--protocol-js protocol/version.js` fills `<!-- release: plugin-api -->` and
`<!-- release: protocol -->` with its API_VERSION and PROTOCOL_VERSION, and
`--extensions-py server/taflor_server/extensions.py` fills
`<!-- release: server-api -->` with its API_VERSION: the versions the plugins
page judges compatibility by. A page with a marker fails the build without the
option that fills it.
"""

import argparse
import re
import shutil
import sys
from pathlib import Path

INCLUDE = re.compile(r"<!--\s*include:\s*([\w./-]+)\s*-->")
RELEASE = re.compile(
    r"<!--\s*release:\s*(version|date|plugin-api|server-api|protocol)\s*-->"
)
API_VERSION = re.compile(r"^(?:export const )?API_VERSION = \"([^\"]+)\"", re.MULTILINE)
PROTOCOL_VERSION = re.compile(r"^export const PROTOCOL_VERSION = (\d+);", re.MULTILINE)
RELEASE_HEADING = re.compile(
    r"^## (\d+\.\d+\.\d+) \((\d{4})-(\d{2})-(\d{2})\)$", re.MULTILINE
)
PAGE_LANG = re.compile(r"<html[^>]*\blang=\"([a-z]+)")
MONTHS = {
    "en": "January February March April May June July August September October November December",
    "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
}


def latest_release(changelog: Path) -> tuple[str, str, int, int]:
    """``(version, ISO date, day, month)`` of the newest release in ``changelog``."""
    match = RELEASE_HEADING.search(changelog.read_text(encoding="utf-8"))
    if not match:
        sys.exit(f"{changelog}: no release heading '## X.Y.Z (YYYY-MM-DD)'")
    version, year, month, day = match.groups()
    return version, f"{year}-{month}-{day}", int(day), int(month)


def found(pattern: re.Pattern[str], path: Path) -> str:
    """The first group of ``pattern`` in the file ``path``; the build stops without it."""
    match = pattern.search(path.read_text(encoding="utf-8"))
    if not match:
        sys.exit(f"{path}: no {pattern.pattern!r}")
    return match.group(1)


def fill_release(
    html: str,
    release: tuple[str, str, int, int] | None,
    path: Path,
    versions: dict[str, str] | None = None,
) -> str:
    """The page with its release markers replaced (see the module's docstring)."""
    if not RELEASE.search(html):
        return html
    versions = versions or {}
    for name in {m.group(1) for m in RELEASE.finditer(html)} - {"version", "date"}:
        if name not in versions:
            sys.exit(f"{path}: the marker release: {name} needs its option")
    html = RELEASE.sub(lambda m: versions.get(m.group(1), m.group(0)), html)
    if not RELEASE.search(html):
        return html
    if release is None:
        sys.exit(f"{path}: release markers need --changelog")
    version, iso, day, month = release
    lang = PAGE_LANG.search(html)
    lang = lang.group(1) if lang and lang.group(1) in MONTHS else "en"
    name = MONTHS[lang].split()[month - 1]
    year = iso[:4]
    written = f"{day}. {name} {year}" if lang == "de" else f"{day} {name} {year}"
    date = f'<time datetime="{iso}">{written}</time>'
    return RELEASE.sub(lambda m: version if m.group(1) == "version" else date, html)


SKIP = {"partials", "placeholders"}


def render(path: Path, src: Path, depth: int = 0) -> str:
    if depth > 5:
        sys.exit(f"include depth exceeded in {path}")
    text = path.read_text(encoding="utf-8")

    def replace(match: re.Match[str]) -> str:
        target = (src / match.group(1)).resolve()
        if src.resolve() not in target.parents:
            sys.exit(f"include outside src: {match.group(1)}")
        return render(target, src, depth + 1).strip()

    return INCLUDE.sub(replace, text)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("src", type=Path)
    parser.add_argument("dist", type=Path)
    parser.add_argument("--placeholder", action="append", default=[])
    parser.add_argument("--changelog", type=Path)
    parser.add_argument("--protocol-js", type=Path)
    parser.add_argument("--extensions-py", type=Path)
    args = parser.parse_args()
    src, dist = args.src, args.dist
    release = latest_release(args.changelog) if args.changelog else None
    versions = {}
    if args.protocol_js:
        versions["plugin-api"] = found(API_VERSION, args.protocol_js)
        versions["protocol"] = found(PROTOCOL_VERSION, args.protocol_js)
    if args.extensions_py:
        versions["server-api"] = found(API_VERSION, args.extensions_py)

    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if rel.parts[0] in SKIP or path.is_dir():
            continue
        out = dist / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".html":
            out.write_text(
                fill_release(render(path, src), release, path, versions),
                encoding="utf-8",
            )
        else:
            shutil.copy2(path, out)

    for name in args.placeholder:
        page = src / "placeholders" / name / "index.html"
        out = dist / name / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            fill_release(render(page, src), release, page, versions), encoding="utf-8"
        )


if __name__ == "__main__":
    main()
