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
A page with such a marker fails the build without `--changelog`.
"""

import argparse
import re
import shutil
import sys
from pathlib import Path

INCLUDE = re.compile(r"<!--\s*include:\s*([\w./-]+)\s*-->")
RELEASE = re.compile(r"<!--\s*release:\s*(version|date)\s*-->")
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


def fill_release(
    html: str, release: tuple[str, str, int, int] | None, path: Path
) -> str:
    """The page with its release markers replaced (see the module's docstring)."""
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
    args = parser.parse_args()
    src, dist = args.src, args.dist
    release = latest_release(args.changelog) if args.changelog else None

    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if rel.parts[0] in SKIP or path.is_dir():
            continue
        out = dist / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".html":
            out.write_text(
                fill_release(render(path, src), release, path), encoding="utf-8"
            )
        else:
            shutil.copy2(path, out)

    for name in args.placeholder:
        page = src / "placeholders" / name / "index.html"
        out = dist / name / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(fill_release(render(page, src), release, page), encoding="utf-8")


if __name__ == "__main__":
    main()
