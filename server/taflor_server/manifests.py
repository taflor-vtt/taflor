"""Checks of plugin manifests and server extension descriptors (SPEC §3.7,
§7.3, §9.2) and of the origins hosts name.

A manifest (``table-plugin.json``) and a descriptor (an extension's
``table_extension``) are refused with every error, one line each that names
the field by its path (``authors[0].twitter``). Unknown fields are errors:
extras go only in top-level ``x-<name>`` fields. The install pipeline (M2,
SPEC §10.2) reads manifests through ``check_manifest``, the extension
registry descriptors through ``check_extension_descriptor``, and the data
files of the registries in ``DATA_REGISTRIES`` through ``check_content_data``
(the protocol's ``content/v1/<registry>.json``).

The lines are for plugin authors and admins, in English like the schemas.
"""

import difflib
import re
from functools import cache

import taflor_protocol
from jsonschema.exceptions import best_match

MANIFEST_FILE = "table-plugin.json"

#: Plugin ids no plugin may have: ``core`` is the core's own registry owner
#: and namespace (``core.color``), a plugin with it would pass for the core.
RESERVED_PLUGIN_IDS = frozenset({"core"})
#: The registries a data file may fill (``contributes.<name>: {names, data}``):
#: their defs are plain data the client checks and uses as text, numbers, ids
#: and asset URLs, never as markup or code, so a plugin without code (content,
#: skin; SPEC §10.4) may bring them. The client's copy is ``registry.js``
#: ``DATA_DEF_REGISTRIES``; every other registry takes defs from code only.
DATA_REGISTRIES = frozenset(
    {
        "markerStyles",
        "notePapers",
        "noteFonts",
        "noteInks",
        "clothPatterns",
        "trails",
        "skins",
    }
)
DESCRIPTOR_NAME = "the extension descriptor"
#: The longest value an error line repeats, as its repr.
MAX_SHOWN = 80

_MANIFEST = taflor_protocol.validator("manifest/v2.json")
_DESCRIPTOR = taflor_protocol.validator("extension/v1.json")
_ORIGIN_RE = re.compile(
    taflor_protocol.schema("common/v1.json")["$defs"]["origin"]["pattern"]
)


def check_manifest(data):
    """The errors of a plugin manifest, one line each; empty if it is valid."""
    errors = _errors(_MANIFEST, data, MANIFEST_FILE)
    plugin_id = data.get("id") if isinstance(data, dict) else None
    if plugin_id in RESERVED_PLUGIN_IDS:
        # The schema's "not" says it less clearly.
        errors = [line for line in errors if not line.startswith("id in ")]
        errors.append(f"id in {MANIFEST_FILE}: {plugin_id!r} is reserved for the core")
    contributes = data.get("contributes") if isinstance(data, dict) else None
    for registry, contribution in (
        contributes.items() if isinstance(contributes, dict) else ()
    ):
        if (
            registry != "objectKinds"  # {kind: spec}, a kind may be called "data"
            and isinstance(contribution, dict)
            and "data" in contribution
            and registry not in DATA_REGISTRIES
        ):
            errors.append(
                f"contributes.{registry}.data in {MANIFEST_FILE}: {registry} "
                "takes no data file, its defs come from the plugin's code only"
            )
    return errors


def check_content_data(registry, data, name):
    """The errors of the data file ``name`` of ``registry`` (one of
    ``DATA_REGISTRIES``), one line each, which names the entry and its field
    (``pin.parts[0][1]``); empty if every def is valid. ``data`` is the file's
    JSON object of defs by short name: the caller reports a file that is no
    object or a name that is no short name, and leaves those names out."""
    return _errors(_content_validator(registry), data, name)


@cache
def _content_validator(registry):
    if registry not in DATA_REGISTRIES:
        raise ValueError(f"{registry} takes no data file")
    return taflor_protocol.validator(f"content/v1/{registry}.json")


def check_extension_descriptor(data):
    """The errors of a server extension descriptor; empty if it is valid."""
    return _errors(_DESCRIPTOR, data, DESCRIPTOR_NAME)


def is_origin(value):
    """Whether ``value`` is a web origin a host may name (common
    ``$defs/origin``): https, or plain http only for localhost, 127.0.0.1
    and [::1]."""
    return isinstance(value, str) and _ORIGIN_RE.search(value) is not None


def check_origins(origins):
    """``origins`` (``SheetProvider.allowed_origins``, a frames origin) as a
    list; ValueError naming the first one that is no origin."""
    origins = list(origins)
    for origin in origins:
        if not is_origin(origin):
            raise ValueError(
                f"{origin!r} is not an origin: https://host[:port], plain http "
                "only for localhost, 127.0.0.1 and [::1]"
            )
    return origins


def _errors(validator, data, name):
    lines = []
    for error in sorted(validator.iter_errors(data), key=_sort_key):
        lines += _lines(_leaf(error), name, validator.schema)
    return lines


def _leaf(error):
    """The most telling error below a ``oneOf``/``anyOf``, so a typo inside
    one of its branches is named rather than the whole branch."""
    while error.context:
        error = best_match(error.context)
    return error


def _lines(error, name, root):
    if error.validator == "additionalProperties" and isinstance(error.instance, dict):
        return [
            _unknown(error.absolute_path, key, error.schema, name)
            for key in error.instance
            if _is_unknown(key, error.schema)
        ]
    where = _path(error.absolute_path) or "the top level"
    message = error.message
    shown = repr(error.instance)
    if len(shown) > MAX_SHOWN:
        # A long path or a whole def would bury the reason.
        message = message.replace(shown, shown[: MAX_SHOWN - 5] + "...", 1)
    if error.validator == "pattern":
        # The pattern itself tells an author little; its description does.
        message = f"{_shown(error.instance)} " + (
            f"is not valid: {error.schema['description']}"
            if "description" in error.schema
            else "does not have the expected form"
        )
    if error.validator == "not" and isinstance(error.instance, dict):
        # A rule that forbids fields (a content or skin plugin runs no code): name them.
        forbidden = [
            field
            for branch in error.validator_value.get("anyOf", [])
            for field in branch.get("required", [])
            if field in error.instance
        ]
        if forbidden:
            message = "not allowed here: " + ", ".join(forbidden)
    rule = _rule(root, error.absolute_schema_path)
    if rule:
        message += f" ({rule})"
    return [f"{where} in {name}: {message}"]


def _shown(value):
    shown = repr(value)
    return shown if len(shown) <= MAX_SHOWN else shown[: MAX_SHOWN - 5] + "..."


def _rule(root, schema_path):
    """The description of the conditional rule (``if``/``then``) an error
    comes from: the reason a field is required."""
    if "then" not in schema_path:
        return None
    node, description = root, None
    for part in schema_path:
        if part == "then":
            break
        try:
            node = node[part]
        except (KeyError, IndexError, TypeError):
            # Through a $ref: the path leaves the root schema.
            return description
        if isinstance(node, dict) and "description" in node:
            description = node["description"]
    return description


def _is_unknown(key, schema):
    if key in schema.get("properties", {}):
        return False
    return not any(
        re.search(pattern, key) for pattern in schema.get("patternProperties", {})
    )


def _unknown(path, key, schema, name):
    field = _path([*path, key])
    line = f"unknown field '{field}' in {name}"
    known = [str(other) for other in schema.get("properties", {})]
    hint = difflib.get_close_matches(str(key), known, n=1)
    if hint:
        line += f" (did you mean '{hint[0]}'?)"
    elif not path:
        line += " (extras go in fields named x-<name>)"
    return line


def _path(parts):
    text = ""
    for part in parts:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else str(part)
    return text


def _sort_key(error):
    return [str(part) for part in error.absolute_path]
