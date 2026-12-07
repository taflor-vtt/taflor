#!/usr/bin/env python3
"""The product version: VERSION in the repository root is the single source.

    scripts/version.py show [--npm]   the version (PEP 440, or the npm form)
    scripts/version.py check          every copy agrees with VERSION
    scripts/version.py set VERSION    write VERSION and sync the copies
    scripts/version.py sync           sync the copies from VERSION
    scripts/version.py paths          VERSION and every copy, one path per line (for git add)

VERSION holds a PEP 440 version: ``X.Y.Z`` for a release, ``X.Y.Z.devN`` on main between
releases. The JavaScript packages get the same version in npm's form (``X.Y.Z-dev.N``).

The copies:
- ``server/taflor_server/__init__.py`` (``__version__``), which the wheel reads
  (``[tool.setuptools.dynamic]`` in server/pyproject.toml);
- ``protocol/taflor_protocol/__init__.py`` (``__version__``), which the protocol wheel reads
  (``[tool.hatch.version]`` in protocol/pyproject.toml);
- the server's pin of the protocol package, ``taflor-protocol[...]==VERSION`` in
  server/pyproject.toml (both come from one release, SPEC §6.2);
- the ``version`` of every JavaScript package: ``package.json`` in protocol/, client/ and
  testkit/ (SPEC §3.1), as far as they exist. They are private and not published since 0.8.0,
  but they keep the version so the copies don't drift and npm could come back without a jump.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "VERSION"
SERVER_INIT = ROOT / "server" / "taflor_server" / "__init__.py"
PROTOCOL_INIT = ROOT / "protocol" / "taflor_protocol" / "__init__.py"
SERVER_PYPROJECT = ROOT / "server" / "pyproject.toml"
NPM_PACKAGE_DIRS = ("protocol", "client", "testkit")

VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:\.dev(\d+))?")
INIT_RE = re.compile(r'^__version__ = "([^"]*)"$', re.MULTILINE)
# The requirement line in [project].dependencies; group 1 is everything up to the version.
PIN_RE = re.compile(
    r'^(\s*"taflor-protocol(?:\[[a-z,-]+\])?==)([^"]*)(",?)$', re.MULTILINE
)


def parse(version):
    match = VERSION_RE.fullmatch(version)
    if not match:
        raise SystemExit(
            f"{version!r} is not a version of the form X.Y.Z or X.Y.Z.devN"
        )
    return match


def npm_form(version):
    major, minor, patch, dev = parse(version).groups()
    core = f"{major}.{minor}.{patch}"
    return core if dev is None else f"{core}-dev.{dev}"


def read_version():
    version = VERSION_FILE.read_text().strip()
    parse(version)
    return version


def npm_packages():
    return [
        ROOT / name / "package.json"
        for name in NPM_PACKAGE_DIRS
        if (ROOT / name / "package.json").exists()
    ]


def python_inits():
    return [path for path in (SERVER_INIT, PROTOCOL_INIT) if path.exists()]


def copies(version):
    """``(path, found, expected)`` for every copy of the version."""
    result = []
    for path in python_inits():
        match = INIT_RE.search(path.read_text())
        result.append((path, match.group(1) if match else None, version))
    if SERVER_PYPROJECT.exists():
        match = PIN_RE.search(SERVER_PYPROJECT.read_text())
        result.append((SERVER_PYPROJECT, match.group(2) if match else None, version))
    for path in npm_packages():
        found = json.loads(path.read_text()).get("version")
        result.append((path, found, npm_form(version)))
    return result


def sync(version):
    for path in python_inits():
        text = path.read_text()
        if INIT_RE.search(text):
            text = INIT_RE.sub(f'__version__ = "{version}"', text)
        else:
            text += f'__version__ = "{version}"\n'
        path.write_text(text)
    if SERVER_PYPROJECT.exists():
        text = SERVER_PYPROJECT.read_text()
        if not PIN_RE.search(text):
            raise SystemExit(
                "server/pyproject.toml has no taflor-protocol==... requirement"
            )
        SERVER_PYPROJECT.write_text(PIN_RE.sub(rf"\g<1>{version}\g<3>", text))
    for path in npm_packages():
        data = json.loads(path.read_text())
        data["version"] = npm_form(version)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def check(version):
    wrong = [(p, f, e) for p, f, e in copies(version) if f != e]
    for path, found, expected in wrong:
        print(f"{path.relative_to(ROOT)}: version {found!r}, VERSION says {expected!r}")
    if wrong:
        print("run scripts/version.py sync")
        return 1
    count = len(copies(version))
    print(
        f"version {version}: {count} {'copy agrees' if count == 1 else 'copies agree'}"
    )
    return 0


def main(args):
    command = args[0] if args else ""
    if command == "show":
        version = read_version()
        print(npm_form(version) if args[1:] == ["--npm"] else version)
    elif command == "check":
        return check(read_version())
    elif command == "sync":
        sync(read_version())
    elif command == "paths":
        for path in [VERSION_FILE] + [p for p, _, _ in copies(read_version())]:
            print(path.relative_to(ROOT))
    elif command == "set" and len(args) == 2:
        parse(args[1])
        VERSION_FILE.write_text(args[1] + "\n")
        sync(args[1])
    else:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
