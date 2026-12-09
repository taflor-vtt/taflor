#!/usr/bin/env python3
"""The release the docs' install examples pin: every pin in one list, set by the release.

    scripts/docs_pins.py show            the pinned version, which every pin must agree on
    scripts/docs_pins.py check           every kind of pin is there, and all agree
    scripts/docs_pins.py set X.Y.Z       write X.Y.Z into every pin (scripts/release.sh does)
    scripts/docs_pins.py paths           the files that hold a pin, one per line (for git add)

The install pages pin a release so a copied command installs what the page describes: the image
tag, the compose file of the tag and the package version. ``scripts/release.sh X.Y.Z`` sets them
to the release it makes, in the release commit, so the published docs always name the newest
release.

The upgrade example (docs/hosting/upgrading.md) takes the same version: it shows the command
for the newest release, which exists and is what a reader upgrades to. A made-up next patch
release would be a command that fails when copied.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
#: Generated from CHANGELOG.md, whose versions are history, not pins.
SKIPPED = {DOCS / "changelog.md"}

_V = r"\d+\.\d+\.\d+"
#: Every pin, as a regular expression whose group ``v`` is the version. A new kind of pin in the
#: docs goes here, and nowhere else.
PINS = {
    "package": rf"taflor-server(?:\[[a-z,]+\])?==(?P<v>{_V})",
    "image tag": rf"TAFLOR_VERSION=(?P<v>{_V})",
    "compose file": rf"/raw/tag/(?P<v>{_V})/compose\.yaml",
    "settings example": rf"a release such as `(?P<v>{_V})`",
    "image": rf"lorebase\.eu/sven/taflor:(?P<v>{_V})",
}
VERSION_RE = re.compile(_V)


def pages():
    return sorted(path for path in DOCS.rglob("*.md") if path not in SKIPPED)


def found():
    """``[(path, pin name, version)]`` of every pin in the docs."""
    pins = []
    for path in pages():
        text = path.read_text(encoding="utf-8")
        for name, pattern in PINS.items():
            for match in re.finditer(pattern, text):
                pins.append((path, name, match["v"]))
    return pins


def problems():
    """What is wrong with the pins: a kind that no page has any more, or versions that
    disagree."""
    pins = found()
    errors = [
        f"no page has the {name} pin any more: fix PINS in scripts/docs_pins.py"
        for name in PINS
        if not any(pin[1] == name for pin in pins)
    ]
    versions = sorted({pin[2] for pin in pins})
    if len(versions) > 1:
        errors.append(
            "the pins disagree: "
            + ", ".join(
                sorted(
                    {
                        f"{path.relative_to(ROOT)} ({name}) {version}"
                        for path, name, version in pins
                    }
                )
            )
        )
    return errors


def set_version(version):
    """Write ``version`` into every pin; the paths it changed."""
    if not VERSION_RE.fullmatch(version):
        raise SystemExit(f"{version!r} is not a release version X.Y.Z")
    changed = []
    for path in pages():
        text = path.read_text(encoding="utf-8")
        new = text
        for pattern in PINS.values():
            # The version occurs once in a pin's match.
            new = re.sub(
                pattern, lambda match: match[0].replace(match["v"], version), new
            )
        if new != text:
            path.write_text(new, encoding="utf-8")
            changed.append(path)
    return changed


def main(argv):
    command, *rest = argv or ["help"]
    if command == "show" and not rest:
        versions = sorted({pin[2] for pin in found()})
        print(" ".join(versions))
    elif command == "check" and not rest:
        errors = problems()
        for error in errors:
            print(f"docs pins: {error}", file=sys.stderr)
        if errors:
            return 1
        print(f"docs pins: {len(found())} pins at {found()[0][2]}")
    elif command == "set" and len(rest) == 1:
        set_version(rest[0])
        errors = problems()
        if errors:
            raise SystemExit("\n".join(errors))
    elif command == "paths" and not rest:
        for path in sorted({pin[0] for pin in found()}):
            print(path.relative_to(ROOT))
    else:
        print(__doc__.strip().split("\n\n")[1], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
