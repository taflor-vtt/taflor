#!/usr/bin/env python3
"""Build the release archives of the example plugins in docs/examples/plugins.

    scripts/build-example-plugins.py OUT_DIR

Writes one zip per example, ``example-<id>-<version>.zip`` with the id and version of its
table-plugin.json, into OUT_DIR. The release job (.forgejo/workflows/release.yml) attaches them to
the Forgejo release, so the docs can link a download that installs. Each archive holds the
plugin's folder as ``<id>-<version>/`` without its tests: test modules outside the frames would
make a plugin T3 (SPEC §10.4). Hidden files stay out too. The archives are reproducible: sorted
entries, a fixed date and fixed permissions, so a re-run of the release builds the same bytes.

Plain Python 3 without dependencies: the release's build job runs it before anything is
installed. installs/tests/test_validate.py builds every archive with it and checks it as an
install would.
"""

import io
import json
import sys
import zipfile
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parent.parent / "docs" / "examples" / "plugins"
# The earliest date a zip entry can carry: no build time ends up in the archive.
DATE = (1980, 1, 1, 0, 0, 0)


def included(path):
    """Whether a file (relative to the plugin's folder) goes into the archive."""
    parts = path.parts
    return parts[0] != "tests" and not any(part.startswith(".") for part in parts)


def archive(folder):
    """The release archive of the example in ``folder``: ``(file name, zip bytes)``."""
    manifest = json.loads((folder / "table-plugin.json").read_text(encoding="utf-8"))
    top = f"{manifest['id']}-{manifest['version']}"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        for path in sorted(folder.rglob("*")):
            relative = path.relative_to(folder)
            if not path.is_file() or not included(relative):
                continue
            entry = zipfile.ZipInfo(f"{top}/{relative.as_posix()}", date_time=DATE)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            zipped.writestr(entry, path.read_bytes())
    return f"example-{top}.zip", buffer.getvalue()


def examples():
    """The example plugins' folders, sorted."""
    return sorted(path.parent for path in EXAMPLES.glob("*/table-plugin.json"))


def main(argv):
    if len(argv) != 2:
        raise SystemExit(f"usage: {argv[0]} OUT_DIR")
    out = Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for folder in examples():
        name, data = archive(folder)
        (out / name).write_bytes(data)
        print(f"{name}: {len(data)} bytes")


if __name__ == "__main__":
    main(sys.argv)
