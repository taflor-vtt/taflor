"""What the review screen and ``taflor plugin install`` show before a commit (SPEC §10.5), and
what grew between two versions of a plugin (SAS3 L-C12).

``summary`` describes one plugin from its manifest and, for a staged one, its validated files.
``growth`` compares two manifests and tiers: the permissions, the CSP origins per directive and
the tier a newer version adds, and the game master's data it shows players. An update or a
rollback that grows any of them needs confirming again.
"""

import json
import posixpath

from taflor_server import data_policies
from taflor_server.installs.policy import TIERS
from taflor_server.installs.validate import MODULE_WARNING


def _permissions(manifest):
    return {
        item["name"]: item.get("reason", "")
        for item in manifest.get("permissions") or ()
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    }


def _csp(manifest):
    csp = manifest.get("csp") or {}
    return {
        directive: tuple(origins)
        for directive, origins in csp.items()
        if isinstance(origins, list)
    }


def _sheet_origins(manifest):
    origins = set()
    for sheet in manifest.get("sheets") or ():
        if isinstance(sheet, dict):
            origins.update(sheet.get("origins") or ())
    return origins


def _dependencies(items):
    """``requires`` or ``conflicts`` as ``[{"id", "version"}]``: the version range may be
    empty. A server extension's entry keeps its ``type`` (§7.3), so the review can resolve it
    (``jobs.requirement``)."""
    return [
        {
            "id": item["id"],
            "version": str(item.get("version") or ""),
            **(
                {"type": item["type"]} if item.get("type") == "server-extension" else {}
            ),
        }
        for item in items or ()
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]


def growth(old_manifest, old_tier, new_manifest, new_tier):
    """What ``new`` adds over ``old``: ``{"permissions": [names], "csp": {directive:
    [origins]}, "tier": [old, new] or None, "shown": ["<kind>: <key>"]}``, each empty when
    nothing grew. ``shown``: the keys under ``data.ext`` that ``old`` keeps from players and
    ``new`` may show them (``data_policies.newly_shown``)."""
    old_permissions = _permissions(old_manifest)
    added = sorted(set(_permissions(new_manifest)) - set(old_permissions))
    old_csp = _csp(old_manifest)
    csp = {}
    for directive, origins in sorted(_csp(new_manifest).items()):
        new_origins = sorted(set(origins) - set(old_csp.get(directive, ())))
        if new_origins:
            csp[directive] = new_origins
    sheet_origins = sorted(_sheet_origins(new_manifest) - _sheet_origins(old_manifest))
    if sheet_origins:
        csp["sheets"] = sheet_origins
    tier = None
    if TIERS.index(new_tier) > TIERS.index(old_tier):
        tier = [old_tier, new_tier]
    shown = data_policies.newly_shown(old_manifest, new_manifest)
    return {"permissions": added, "csp": csp, "tier": tier, "shown": shown}


def grew(change):
    """Whether ``growth`` found anything that needs confirming again."""
    return bool(asks_more(change) or change["shown"])


def asks_more(change):
    """Whether the new version asks for more rights than the old one."""
    return bool(change["permissions"] or change["csp"] or change["tier"])


def _types(declared):
    """A plugin's document types (SPEC §5.5) for the review: one entry per type and subtype,
    sorted, with its schema version and what it offers players and tokens."""
    if not isinstance(declared, dict):
        return []
    found = []
    for kind, subtypes in sorted(declared.items()):
        if not isinstance(subtypes, dict):
            continue
        for subtype, spec in sorted(subtypes.items()):
            spec = spec if isinstance(spec, dict) else {}
            found.append(
                {
                    "name": f"{kind}/{subtype}",
                    "schema_version": spec.get("schemaVersion"),
                    "player_creatable": spec.get("playerCreatable") is True,
                    "token": isinstance(spec.get("token"), dict),
                }
            )
    return found


def _dice(spec):
    """A system's declarative dice (SPEC §8.5) for the review: its named rolls with their
    expressions and its result classes, in order. None without a dice spec."""
    if not isinstance(spec, dict):
        return None
    rolls = spec.get("rolls") if isinstance(spec.get("rolls"), dict) else {}
    classes = spec.get("classes") if isinstance(spec.get("classes"), list) else []
    return {
        "rolls": [
            {
                "name": name,
                "expression": roll.get("expression")
                if isinstance(roll, dict)
                else None,
            }
            for name, roll in sorted(rolls.items())
        ],
        "classes": [entry.get("name") for entry in classes if isinstance(entry, dict)],
        "explode": bool(spec.get("explode")),
        "success": bool(spec.get("success")),
    }


def _names(registry, contribution, files):
    """The short names ``contribution`` adds to ``registry`` (§7.3), in the manifest's order:
    a list as it is, the ``names`` of ``{"names", "data"}``, else the keys of its data file in
    ``files``. ``objectKinds`` maps names to specs. The data file's path when its names can't
    be read."""
    if not isinstance(contribution, dict):
        return contribution
    if registry == "objectKinds" or not set(contribution) <= {"names", "data"}:
        return sorted(contribution)
    if isinstance(contribution.get("names"), list):
        return contribution["names"]
    path = contribution.get("data")
    try:
        # As validate.load reads it: "./inks.json" is inks.json.
        data = json.loads((files or {})[posixpath.normpath(path)])
    except (KeyError, TypeError, ValueError):
        data = None
    return list(data) if isinstance(data, dict) and data else [path]


def summary(
    manifest,
    *,
    tier,
    source,
    sha256,
    verified,
    size=None,
    modules=(),
    warnings=(),
    files=None,
):
    """The review of one plugin (§10.5) as a dict of plain values, for a screen or the CLI.
    ``files``: the plugin's validated files, for the names of a data-only contribution."""
    contributes = manifest.get("contributes") or {}
    return {
        "id": manifest.get("id"),
        "version": manifest.get("version"),
        "kind": manifest.get("kind"),
        "title": manifest.get("title") or {},
        "tier": tier,
        "api": manifest.get("api", ""),
        "protocol": list(manifest.get("protocol") or ()),
        "requires": _dependencies(manifest.get("requires")),
        "conflicts": _dependencies(manifest.get("conflicts")),
        "contributes": {
            registry: _names(registry, entries, files)
            for registry, entries in sorted(contributes.items())
        },
        "permissions": [
            {"name": name, "reason": reason}
            for name, reason in sorted(_permissions(manifest).items())
        ],
        "needs": list(manifest.get("needs") or ()),
        "types": _types(manifest.get("types")),
        "sheets": [
            {"kind": sheet.get("kind"), "url": sheet.get("url")}
            for sheet in manifest.get("sheets") or ()
            if isinstance(sheet, dict)
        ],
        "dice": _dice(manifest.get("dice")),
        "csp": {
            directive: list(origins)
            for directive, origins in sorted(_csp(manifest).items())
        },
        "modules": len(modules),
        "too_many_modules": len(modules) > MODULE_WARNING,
        "size": size,
        "source": dict(source),
        "sha256": sha256,
        "verified": verified,
        "warnings": list(warnings),
    }
