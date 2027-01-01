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

The lines are for plugin authors and admins, in the active language
(gettext). What JSON Schema says inside them, and a schema's descriptions,
stay in English like the schemas.
"""

import difflib
import re
from functools import cache

import taflor_protocol
from django.utils.translation import gettext as _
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
    plugin_id = data.get("id") if isinstance(data, dict) else None
    reserved = plugin_id in RESERVED_PLUGIN_IDS
    # The schema's "not" says it less clearly.
    errors = _errors(_MANIFEST, data, MANIFEST_FILE, skip=("id",) if reserved else ())
    if reserved:
        errors.append(
            _field_line(
                "id",
                MANIFEST_FILE,
                _("%(id)s is reserved for the core") % {"id": repr(plugin_id)},
            )
        )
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
                _field_line(
                    f"contributes.{registry}.data",
                    MANIFEST_FILE,
                    _(
                        "%(registry)s takes no data file, its defs come from the plugin's code only"
                    )
                    % {"registry": registry},
                )
            )
    return errors + _policy_errors(data)


def _policy_errors(data):
    """What the schema lets pass in ``dataPolicies`` but the server can't apply (§7.3)."""
    from taflor_server.host import WHEN_FIELDS

    errors = []
    policies = data.get("dataPolicies") if isinstance(data, dict) else None
    for index, policy in enumerate(policies if isinstance(policies, list) else ()):
        if not isinstance(policy, dict):
            continue
        for name in ("key", "hidden_by"):
            value = policy.get(name)
            if isinstance(value, str) and "." in value:
                errors.append(
                    _field_line(
                        f"dataPolicies[{index}].{name}",
                        MANIFEST_FILE,
                        _(
                            "%(key)s has a dot, but a policy covers a key at the top of the plugin's part with everything in it"
                        )
                        % {"key": _shown(value)},
                    )
                )
        when = policy.get("when")
        for path in when if isinstance(when, dict) else ():
            if path not in WHEN_FIELDS:
                errors.append(
                    _field_line(
                        f"dataPolicies[{index}].when",
                        MANIFEST_FILE,
                        _("unknown field %(path)s, possible are %(known)s")
                        % {"path": _shown(path), "known": ", ".join(WHEN_FIELDS)},
                    )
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


def _errors(validator, data, name, skip=()):
    """The lines of every error, without those at the top-level fields ``skip``."""
    lines = []
    for error in sorted(validator.iter_errors(data), key=_sort_key):
        path = list(error.absolute_path)
        if path and path[0] in skip:
            continue
        lines += _lines(_leaf(error), name, validator.schema)
    return lines


def _field_line(where, name, message):
    """One line: where in the file ``name`` (a field's path), and what is wrong."""
    return _("%(field)s in %(file)s: %(problem)s") % {
        "field": where,
        "file": name,
        "problem": message,
    }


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
    where = _path(error.absolute_path) or _("the top level")
    message = error.message
    shown = repr(error.instance)
    if len(shown) > MAX_SHOWN:
        # A long path or a whole def would bury the reason.
        message = message.replace(shown, shown[: MAX_SHOWN - 5] + "...", 1)
    if error.validator == "pattern":
        # The pattern itself tells an author little; its description does.
        message = (
            _("%(value)s is not valid: %(description)s")
            % {
                "value": _shown(error.instance),
                "description": error.schema["description"],
            }
            if "description" in error.schema
            else _("%(value)s does not have the expected form")
            % {"value": _shown(error.instance)}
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
            message = _("not allowed here: %(fields)s") % {
                "fields": ", ".join(forbidden)
            }
    rule = _rule(root, error.absolute_schema_path)
    if rule:
        message = _("%(message)s (%(rule)s)") % {"message": message, "rule": rule}
    return [_field_line(where, name, message)]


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
    known = [str(other) for other in schema.get("properties", {})]
    hint = difflib.get_close_matches(str(key), known, n=1)
    values = {"field": field, "file": name}
    if hint:
        return _("unknown field '%(field)s' in %(file)s (did you mean '%(hint)s'?)") % {
            **values,
            "hint": hint[0],
        }
    if not path:
        return (
            _(
                "unknown field '%(field)s' in %(file)s (extras go in fields named x-<name>)"
            )
            % values
        )
    return _("unknown field '%(field)s' in %(file)s") % values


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
