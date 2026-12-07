#!/usr/bin/env python3
"""Copy the protocol's JSON Schemas into the website, where their ``$id`` points.

    build_schemas.py protocol/schemas <dist>/schemas

Every schema's ``$id`` is ``https://taflor.org/schemas/<path>``, its path below
protocol/schemas, so the file lands at ``<dist>/schemas/<path>`` and nginx serves it at that
URL (website/nginx/default.conf, ``location /schemas/``). A schema whose ``$id`` doesn't match
its path fails the build: its URL would serve nothing, or another file. Standard library only.
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

BASE_URI = "https://taflor.org/schemas/"


def schema_ids(schemas: Path) -> dict[str, Path]:
    """Every schema below ``schemas`` by its ``$id``. Raises ``ValueError`` for a schema whose
    ``$id`` isn't ``BASE_URI`` plus its path."""
    ids = {}
    for path in sorted(schemas.rglob("*.json")):
        rel = path.relative_to(schemas).as_posix()
        found = json.loads(path.read_text(encoding="utf-8")).get("$id")
        if found != BASE_URI + rel:
            raise ValueError(f"{path}: $id is {found!r}, not {BASE_URI + rel!r}")
        ids[found] = path
    return ids


def copy_schemas(schemas: Path, out: Path) -> dict[str, Path]:
    """Copy every schema below ``schemas`` to ``out`` (the site's ``schemas/`` folder) at its
    path, and return the copies by ``$id``."""
    copies = {}
    for schema_id, path in schema_ids(schemas).items():
        target = out / path.relative_to(schemas)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        copies[schema_id] = target
    return copies


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("schemas", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    try:
        copies = copy_schemas(args.schemas, args.out)
    except ValueError as error:
        sys.exit(str(error))
    print(f"schemas: {len(copies)} files")


if __name__ == "__main__":
    main()
