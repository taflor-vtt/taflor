#!/usr/bin/env python3
"""The API surface diff (SPEC §13.4): the public surface against the last release.

    scripts/api_surface.py check            compare with api-surface/baseline.json
    scripts/api_surface.py update VERSION   write the baseline of release VERSION (release.sh)
    scripts/api_surface.py dump [--root DIR]   print the surface of a checkout as JSON

The surface has five parts:

- plugin-api: the exports of ``@taflor/api`` and the declarations they reference, as the
  ``.d.ts`` that tsc generates (scripts/types/plugin-surface.mjs);
- hooks: the client hooks of protocol/data/hooks.json;
- server-api: ``taflor_server.api.__all__`` with the modules it exports (``registry`` among
  them) and the host interface of ``taflor_server.host`` (scripts/api_surface_server.py);
- server-hooks: protocol/data/server-hooks.json;
- schemas: the JSON Schemas under protocol/schemas.

Descriptions, titles and comments don't count: only what a plugin, an extension or a host
relies on does. A change is an addition (a new name, a new optional parameter, a change
api-surface/reviewed.toml accepts as compatible) or a break (a removal, any other change). The
rules hold from 1.0 on, that is when the baseline's release is 1.0.0 or later. Before that the
check only reports. RELEASING.md describes the rules and how a release updates the baseline.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "api-surface" / "baseline.json"
REVIEWED = ROOT / "api-surface" / "reviewed.toml"

#: Keys of hook entries and schemas that only document.
DOC_KEYS = frozenset({"description", "title", "$comment", "examples", "since"})

#: The entries that hold an interface's own version. The versions are compared on their own
#: (``problems``), so a new version is no change of the surface.
VERSION_ENTRIES = frozenset(
    {("plugin-api", "API_VERSION"), ("server-api", "API_VERSION")}
)

#: Which interface version governs each part (docs/integrating/versioning.md).
INTERFACES = {
    "plugin-api": "plugin",
    "hooks": "plugin",
    "server-api": "server",
    "server-hooks": "server",
    "schemas": "schemas",
}
INTERFACE_NAMES = {
    "plugin": "plugin API (@taflor/api API_VERSION)",
    "server": "server API (taflor_server.api.API_VERSION)",
    "schemas": "JSON Schemas (protocol/schemas, versioned by path)",
}

REVIEWED_HEADER = """\
# Changes to the API surface that a reviewer accepted as compatible (scripts/api_surface.py).
# The check counts each entry as an addition instead of a break, as long as the entry's digest
# still matches: change it again and it needs a new review. A release empties this file.
#
# [[reviewed]]
# entry = "server-api:create_object"
# digest = "<the digest the check prints>"
# reason = "a new keyword parameter with a default"
"""


# --- the surface of a checkout -------------------------------------------------------------------


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def without_docs(value):
    if isinstance(value, dict):
        return {k: without_docs(v) for k, v in value.items() if k not in DOC_KEYS}
    if isinstance(value, list):
        return [without_docs(v) for v in value]
    return value


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()[:16]


def hooks_surface(path):
    # The server hooks came with 1.0.0: a release without the catalogue has none.
    if not path.exists():
        return {}
    hooks = json.loads(path.read_text())["hooks"]
    return {
        hook["name"]: {"text": canonical(without_docs(hook))}
        for hook in sorted(hooks, key=lambda hook: hook["name"])
    }


def schemas_surface(root):
    schemas = root / "protocol" / "schemas"
    return {
        path.relative_to(schemas).as_posix(): {
            "text": canonical(without_docs(json.loads(path.read_text())))
        }
        for path in sorted(schemas.rglob("*.json"))
    }


def product_version(root):
    return (root / "VERSION").read_text().strip()


def run_json(command, cwd):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        raise SystemExit(f"api_surface: {' '.join(map(str, command))} failed")
    return json.loads(result.stdout)


def dump(root):
    """The surface of the checkout at ``root``. Needs scripts/types' node packages (``npm ci``)
    and server/'s environment (``uv sync``) of that checkout."""
    root = Path(root).resolve()
    plugin = run_json(["node", ROOT / "scripts/types/plugin-surface.mjs", root], ROOT)
    server = run_json(
        [
            "uv",
            "run",
            "--frozen",
            "--quiet",
            "python",
            ROOT / "scripts/api_surface_server.py",
        ],
        root / "server",
    )
    return {
        "release": None,
        "versions": {
            "product": product_version(root),
            "plugin": plugin["version"],
            "server": server["version"],
        },
        "surface": {
            "plugin-api": plugin["entries"],
            "hooks": hooks_surface(root / "protocol/data/hooks.json"),
            "server-api": server["entries"],
            "server-hooks": hooks_surface(root / "protocol/data/server-hooks.json"),
            "schemas": schemas_surface(root),
        },
    }


# --- versions ----------------------------------------------------------------------------------


def version_tuple(text):
    """``1.2.3``, ``0.13.0.dev0`` (PEP 440) or ``0.13.0-dev.0`` as (major, minor, patch)."""
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", str(text))
    if not match:
        raise ValueError(f"not a version: {text!r}")
    return tuple(int(part) for part in match.groups())


def schema_successor(path, paths):
    """Whether ``paths`` holds a later version of the schema at ``path``: ``content/v2/x.json``
    for ``content/v1/x.json``, ``manifest/v3.json`` for ``manifest/v2.json``."""
    match = re.search(r"(^|/)v(\d+)(/|\.json$)", path)
    if not match:
        return False
    before, after = path[: match.start(2) - 1], path[match.end(2) :]
    pattern = re.compile(re.escape(before) + r"v(\d+)" + re.escape(after) + "$")
    return any(
        (m := pattern.match(other)) and int(m.group(1)) > int(match.group(2))
        for other in paths
    )


# --- the diff ----------------------------------------------------------------------------------


def params_compatible(old, new):
    """Whether a callable with the parameters ``new`` accepts every call ``old`` accepted.

    Each parameter is ``[name, kind, has_default, text]`` (text: as the signature shows it). Every
    old parameter stays with its annotation and default, positional ones in their order, and
    every new one has a default or collects the rest (``*args``, ``**kwargs``)."""
    if old is None or new is None:
        return False
    new_by_name = {param[0]: param for param in new}
    for param in old:
        match = new_by_name.get(param[0])
        if match is None or match[3:] != param[3:] or (param[2] and not match[2]):
            return False
        if match[1] != param[1] and match[1] != "POSITIONAL_OR_KEYWORD":
            return False
    positional = ("POSITIONAL_ONLY", "POSITIONAL_OR_KEYWORD")
    old_positional = [p[0] for p in old if p[1] in positional]
    new_positional = [p[0] for p in new if p[1] in positional]
    if new_positional[: len(old_positional)] != old_positional:
        return False
    old_names = {param[0] for param in old}
    return all(
        param[2] or param[1] in ("VAR_POSITIONAL", "VAR_KEYWORD")
        for param in new
        if param[0] not in old_names
    )


#: Keys whose value maps names to subschemas: a new name there adds, it doesn't constrain.
NAMED_SUBSCHEMAS = frozenset(
    {"properties", "$defs", "definitions", "patternProperties", "dependentSchemas"}
)
#: Keys whose list holds alternatives: a new alternative adds.
ALTERNATIVES = frozenset({"enum", "oneOf", "anyOf", "type"})


def json_extends(old, new, named=False):
    """Whether the schema (or hook entry) ``new`` only adds to ``old``: new properties,
    definitions or alternatives (``enum``, ``oneOf``, ``anyOf``, new ``allOf`` branches as
    ``all_of_extends`` allows), nothing removed, nothing else changed. ``required`` stays as it is: a new required field breaks the writers, one that is
    no longer required breaks the readers. Every other new keyword may constrain, so it breaks."""
    if isinstance(old, dict) and isinstance(new, dict):
        if not named and new.keys() - old.keys():
            return False
        for key, value in old.items():
            if key not in new:
                return False
            if key == "required":
                if sorted(value) != sorted(new[key]):
                    return False
            elif key == "allOf" and isinstance(value, list):
                if not isinstance(new[key], list) or not all_of_extends(
                    value, new[key]
                ):
                    return False
            elif key in ALTERNATIVES and isinstance(value, list):
                if not isinstance(new[key], list):
                    return False
                if not all(
                    any(json_extends(item, other) for other in new[key])
                    for item in value
                ):
                    return False
            elif not json_extends(
                value, new[key], named=key in NAMED_SUBSCHEMAS and not named
            ):
                return False
        return True
    if isinstance(old, list) and isinstance(new, list):
        return len(old) == len(new) and all(map(json_extends, old, new))
    return old == new


def all_of_extends(old, new):
    """Every old ``allOf`` branch is still there (or extended), and each new one is an
    ``if``/``then`` for a condition no old branch had: the message schemas' way of adding a
    message type (protocol/v3/client-message.json)."""
    if not all(any(json_extends(item, other) for other in new) for item in old):
        return False
    old_conditions = {
        canonical(item.get("if")) for item in old if isinstance(item, dict)
    }
    for item in new:
        if any(json_extends(before, item) for before in old):
            continue
        if not (isinstance(item, dict) and item.keys() == {"if", "then"}):
            return False
        if canonical(item["if"]) in old_conditions:
            return False
    return True


def returns(text):
    """What a signature's text says after its parameters: `` -> 'bool'`` or ""."""
    depth = 0
    for index, char in enumerate(text):
        depth += char == "("
        depth -= char == ")"
        if char == ")" and depth == 0:
            return text[index + 1 :]
    return ""


def changes(base, current, reviewed=()):
    """The differences between two surfaces: dicts with ``part``, ``key``, ``what`` (added,
    removed, changed), ``effect`` (addition, break), ``experimental``, ``digest``."""
    accepted = {(item["entry"], item["digest"]) for item in reviewed}
    found = []
    for part, interface in INTERFACES.items():
        old = base["surface"].get(part, {})
        new = current["surface"].get(part, {})
        for key in sorted(old.keys() | new.keys()):
            before, after = old.get(key), new.get(key)
            if before == after or (part, key) in VERSION_ENTRIES:
                continue
            what = (
                "added" if before is None else "removed" if after is None else "changed"
            )
            # Experimental only when it is on both sides: a stable name that turns experimental
            # is gone from the stable surface.
            experimental = all(
                side.get("experimental") for side in (before, after) if side is not None
            )
            entry_digest = "removed" if after is None else digest(after)
            effect = "break"
            if what == "added":
                params = after.get("params") or []
                # A new field without a default breaks every call that builds the class.
                required_field = any(p[1] == "FIELD" and not p[2] for p in params)
                parent = key.rpartition(".")[0]
                effect = "break" if required_field and parent in old else "addition"
            elif what == "changed" and part == "server-api":
                if returns(before["text"]) == returns(
                    after["text"]
                ) and params_compatible(before.get("params"), after.get("params")):
                    effect = "addition"
            elif part == "schemas" and schema_successor(key, new.keys()):
                # The schema has a new version: the old one may go or change with it.
                effect = "addition"
            elif what == "changed" and part in ("schemas", "hooks", "server-hooks"):
                if json_extends(json.loads(before["text"]), json.loads(after["text"])):
                    effect = "addition"
            if effect == "break" and (f"{part}:{key}", entry_digest) in accepted:
                effect = "addition"
            found.append(
                {
                    "part": part,
                    "interface": interface,
                    "key": key,
                    "what": what,
                    "effect": effect,
                    "experimental": experimental,
                    "digest": entry_digest,
                }
            )
    return found


# --- the rules ---------------------------------------------------------------------------------


def fragment_types(root):
    folder = Path(root) / "changes"
    if not folder.is_dir():
        return set()
    return {
        path.name.split(".")[-2]
        for path in folder.glob("*.md")
        if path.name != "README.md" and path.name.count(".") >= 2
    }


def problems(base, current, found, fragments):
    """What the rules refuse, as sentences, whether or not they are enforced yet."""
    gated = [change for change in found if not change["experimental"]]
    if not gated:
        return []
    refused = []
    product_base = version_tuple(base["versions"]["product"])
    product = version_tuple(current["versions"]["product"])
    if product[:2] == product_base[:2]:
        refused.append(
            f"the API surface changed on the patch line of {base['release']}: a PATCH release "
            "changes no interface"
        )
    for interface in ("plugin", "server"):
        mine = [c for c in gated if c["interface"] == interface]
        if not mine:
            continue
        old = version_tuple(base["versions"][interface])
        new = version_tuple(current["versions"][interface])
        name = INTERFACE_NAMES[interface]
        if any(c["effect"] == "break" for c in mine):
            if new[0] <= old[0]:
                refused.append(
                    f"{name}: a break needs a new MAJOR version, it is still "
                    f"{current['versions'][interface]}"
                )
            if product[0] <= product_base[0]:
                refused.append(
                    f"{name}: a MAJOR of the API needs a MAJOR release of Taflor, "
                    f"{current['versions']['product']} is none"
                )
        elif new[:2] <= old[:2]:
            refused.append(
                f"{name}: additions need a new MINOR version, it is still "
                f"{current['versions'][interface]}"
            )
    for change in gated:
        if change["interface"] == "schemas" and change["effect"] == "break":
            refused.append(
                f"schema {change['key']} {change['what']}: a published schema doesn't change "
                "incompatibly, publish the next version of it next to it"
            )
    if any(c["effect"] == "addition" for c in gated) and "added" not in fragments:
        refused.append(
            "additions to the API need an `added` changelog fragment (changes/)"
        )
    if any(c["effect"] == "break" for c in gated) and not fragments & {
        "removed",
        "changed",
    }:
        refused.append(
            "breaks of the API need a `removed` or `changed` changelog fragment (changes/)"
        )
    return refused


def enforced(base):
    """The rules hold from 1.0 on (§13.4, decided 2026-12-08); before, the check reports."""
    return version_tuple(base["versions"]["product"])[0] >= 1


# --- commands ----------------------------------------------------------------------------------


def read_reviewed(path=REVIEWED):
    if not path.exists():
        return []
    items = tomllib.loads(path.read_text()).get("reviewed", [])
    for item in items:
        if not {"entry", "digest", "reason"} <= item.keys():
            raise SystemExit(
                f"{path}: every [[reviewed]] needs entry, digest and reason"
            )
    return items


def report(base, current, found, refused):
    lines = [f"API surface against release {base['release']}:"]
    for interface, name in INTERFACE_NAMES.items():
        mine = [c for c in found if c["interface"] == interface]
        if not mine:
            continue
        versions = ""
        if interface in ("plugin", "server"):
            versions = f", {base['versions'][interface]} in {base['release']}, now {current['versions'][interface]}"
        lines.append(f"  {name}{versions}")
        for change in mine:
            notes = []
            if change["experimental"]:
                notes.append("experimental, not checked")
            if change["effect"] == "break" and not change["experimental"]:
                notes.append(f"break, digest {change['digest']}")
            note = f" ({', '.join(notes)})" if notes else ""
            lines.append(
                f"    {change['what']:8} {change['part']}:{change['key']}{note}"
            )
    if not found:
        lines.append("  no changes")
    if refused:
        heading = (
            "Refused:" if enforced(base) else "From 1.0 on, the check would refuse:"
        )
        lines.append(heading)
        lines += [f"  - {problem}" for problem in refused]
    return "\n".join(lines)


def check(root):
    base = json.loads(BASELINE.read_text())
    current = dump(root)
    found = changes(base, current, read_reviewed())
    refused = problems(base, current, found, fragment_types(root))
    print(report(base, current, found, refused))
    if refused and enforced(base):
        print(
            "Raise the versions, add the fragment, or accept a reviewed compatible change in "
            "api-surface/reviewed.toml (RELEASING.md, API surface)."
        )
        return 1
    return 0


def update(root, release):
    surface = dump(root)
    if version_tuple(surface["versions"]["product"]) != version_tuple(
        release
    ) or not re.fullmatch(r"\d+\.\d+\.\d+", surface["versions"]["product"]):
        raise SystemExit(
            f"api_surface: VERSION is {surface['versions']['product']}, not the release {release}"
        )
    surface["release"] = release
    BASELINE.parent.mkdir(exist_ok=True)
    BASELINE.write_text(
        json.dumps(surface, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    )
    REVIEWED.write_text(REVIEWED_HEADER)
    print(f"api-surface: baseline of {release} written, reviewed.toml emptied")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "dump"):
        command = sub.add_parser(name)
        command.add_argument("--root", default=ROOT, type=Path)
    command = sub.add_parser("update")
    command.add_argument("release")
    args = parser.parse_args(argv)
    if args.command == "check":
        return check(args.root)
    if args.command == "dump":
        json.dump(
            dump(args.root), sys.stdout, indent=1, sort_keys=True, ensure_ascii=False
        )
        print()
        return 0
    return update(ROOT, args.release)


if __name__ == "__main__":
    sys.exit(main())
