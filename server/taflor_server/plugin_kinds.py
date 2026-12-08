"""The server half of plugin object kinds (SPEC §7.7): what a plugin's
manifest declares in ``contributes.objectKinds``, enforced on the server.

A ``KindSpec`` holds one kind: its layer, sizes, defaults, the fields
players may create and change (``playerFields``) and its ``dataSchema``. The
kinds a table takes are those of its game's lock (``locks.kinds``): the
bundled plugins' that the game has on and the installed ones'. The base
plugins' kinds (``TableObject.BUNDLED_KINDS``) keep their own code and are
left out here, so they behave as before.

A ``dataSchema`` comes from the plugin's author and runs on every change of
an object of the kind, so ``schema_problems`` bounds it before it is used:
its size, its depth, its keywords (no regular expressions, which could
backtrack for seconds, and no keywords that evaluate a subschema twice) and
the size of the schema with its ``$ref`` resolved. The data it checks is
bounded already (``protocol.MAX_DATA_BYTES``, ``MAX_DATA_DEPTH``).

Both bounds together still allow a check that takes minutes: an ``anyOf`` of
500 branches under ``items`` checks each of 30,000 array items 500 times. So
``check_data`` also counts the work as it goes (``CHECK_BUDGET``) and refuses
the data with ``payload.too_large`` when the budget runs out. It checks a copy
of the data whose strings, lists and objects print as ``…``: the validator
prints the value it judges into every error message, also into the errors an
``anyOf`` drops, and printing 60 KB once per branch would cost more than the
check.
"""

import contextvars
import copy
import json
import logging
import posixpath
from functools import cached_property
from typing import NamedTuple

from django.utils.translation import gettext as _
from jsonschema import Draft202012Validator, validators
from jsonschema.exceptions import SchemaError, ValidationError

from taflor_server import bundled
from taflor_server.models import TableObject

logger = logging.getLogger(__name__)

#: The largest ``dataSchema`` file a plugin kind may have.
SCHEMA_MAX_BYTES = 16 * 1024
#: How deep its JSON may nest.
SCHEMA_MAX_DEPTH = 16
#: How many subschemas it may have, counting each ``$ref`` as the schema it
#: points to: what one value of ``data`` is checked against at most.
SCHEMA_MAX_NODES = 512
#: The most items an array with ``uniqueItems`` may have (``maxItems``):
#: comparing them all is quadratic.
UNIQUE_MAX_ITEMS = 256
#: The most work one check of an object's data may take, in steps
#: (``_cost``). A step took 0.2 to 1.7 microseconds in the worst cases
#: measured, so a check stops after 50 ms at most, and data the size of a
#: hundred objects with a dozen checked fields each passes.
CHECK_BUDGET = 30_000
#: The largest whole number in a plugin kind's data, as a value: the largest
#: a browser holds exactly (``Number.MAX_SAFE_INTEGER``). Larger ones would
#: also make ``multipleOf`` slow.
MAX_SAFE_INTEGER = 2**53 - 1

#: Keywords whose value is a schema.
_SCHEMA_KEYWORDS = (
    "additionalProperties",
    "propertyNames",
    "items",
    "contains",
    "not",
    "if",
    "then",
    "else",
)
#: Keywords whose value is a list of schemas.
_LIST_KEYWORDS = ("allOf", "anyOf", "oneOf", "prefixItems")
#: Keywords whose value maps names to schemas.
_MAP_KEYWORDS = ("properties", "$defs", "dependentSchemas")
#: Keywords that take a plain value.
_VALUE_KEYWORDS = (
    "$schema",
    "$comment",
    "$ref",
    "title",
    "description",
    "default",
    "examples",
    "deprecated",
    "readOnly",
    "writeOnly",
    "type",
    "enum",
    "const",
    "multipleOf",
    "maximum",
    "exclusiveMaximum",
    "minimum",
    "exclusiveMinimum",
    "maxLength",
    "minLength",
    "maxItems",
    "minItems",
    "uniqueItems",
    "maxContains",
    "minContains",
    "maxProperties",
    "minProperties",
    "required",
    "dependentRequired",
    # An annotation: no format checker runs.
    "format",
)
#: Keywords whose value (``enum``: each value) the data is compared with:
#: they may hold strings, numbers, booleans and null only, so a comparison
#: doesn't walk a structure.
_COMPARED_KEYWORDS = ("enum", "const")
KEYWORDS = frozenset(
    (*_SCHEMA_KEYWORDS, *_LIST_KEYWORDS, *_MAP_KEYWORDS, *_VALUE_KEYWORDS)
)
SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"


class SchemaLimits(NamedTuple):
    """What ``schema_problems`` allows a schema: its file's size in bytes, how deep it nests,
    its subschemas with each ``$ref`` expanded, and keywords beyond ``KEYWORDS``."""

    max_bytes: int
    max_depth: int
    max_nodes: int
    keywords: frozenset = frozenset()


#: A plugin object kind's ``dataSchema``. The document store has its own
#: (``documents.schemas``).
KIND_SCHEMA_LIMITS = SchemaLimits(SCHEMA_MAX_BYTES, SCHEMA_MAX_DEPTH, SCHEMA_MAX_NODES)

LAYERS = (TableObject.LAYER_MAP, TableObject.LAYER_OBJECTS, TableObject.LAYER_TOKENS)


def _depth(value, limit):
    """Whether ``value`` nests deeper than ``limit``, without recursion."""
    stack = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > limit:
            return True
        if isinstance(node, dict):
            stack.extend((child, depth + 1) for child in node.values())
        elif isinstance(node, list):
            stack.extend((child, depth + 1) for child in node)
    return False


def _is_scalar(value):
    return value is None or isinstance(value, (str, int, float, bool))


def _subschemas(node):
    """The ``(keyword, schema)`` pairs directly below the schema ``node``."""
    for keyword in _SCHEMA_KEYWORDS:
        if keyword in node:
            yield keyword, node[keyword]
    for keyword in _LIST_KEYWORDS:
        for child in (
            node.get(keyword, ()) if isinstance(node.get(keyword), list) else ()
        ):
            yield keyword, child
    for keyword in _MAP_KEYWORDS:
        children = node.get(keyword)
        if isinstance(children, dict):
            for child in children.values():
                yield keyword, child


def schema_problems(schema, size=None, limits=KIND_SCHEMA_LIMITS):
    """What keeps ``schema`` (a parsed ``dataSchema``) from being used, as
    texts; empty when it passes. ``size`` is its file's size in bytes,
    ``limits`` the ``SchemaLimits`` it must keep."""
    if size is None:
        size = len(json.dumps(schema, separators=(",", ":")).encode())
    if size > limits.max_bytes:
        return [_("it is larger than %(size)s KB") % {"size": limits.max_bytes // 1024}]
    if _depth(schema, limits.max_depth):
        return [_("it nests deeper than %(depth)s") % {"depth": limits.max_depth}]
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        return [_("no JSON Schema (%(error)s)") % {"error": error.message}]
    if not isinstance(schema, dict):
        return []
    if schema.get("$schema", SCHEMA_DIALECT) != SCHEMA_DIALECT:
        return [_("it is no draft 2020-12 schema")]
    problems = set()
    defs = schema.get("$defs") if isinstance(schema.get("$defs"), dict) else {}
    # Every schema node once, with the root's $defs entry it lies in ("" for
    # the rest).
    nodes = []
    stack = [(schema, ""), *((child, name) for name, child in defs.items())]
    while stack:
        node, owner = stack.pop()
        if not isinstance(node, dict):
            continue
        nodes.append((node, owner))
        for keyword in node:
            if keyword not in KEYWORDS and keyword not in limits.keywords:
                problems.add(
                    _("the keyword %(keyword)s is not allowed") % {"keyword": keyword}
                )
        for keyword in _COMPARED_KEYWORDS:
            if keyword in node and not all(
                _is_scalar(value)
                for value in (
                    node[keyword]
                    if keyword == "enum" and isinstance(node[keyword], list)
                    else (node[keyword],)
                )
            ):
                problems.add(
                    _("%(keyword)s may hold strings, numbers, booleans and null only")
                    % {"keyword": keyword}
                )
        if node.get("uniqueItems") is True and not (
            isinstance(node.get("maxItems"), int)
            and node["maxItems"] <= UNIQUE_MAX_ITEMS
        ):
            problems.add(
                _("uniqueItems needs maxItems of at most %(max)s")
                % {"max": UNIQUE_MAX_ITEMS}
            )
        for keyword, child in _subschemas(node):
            if not (node is schema and keyword == "$defs"):
                stack.append((child, owner))
    # $ref: only to the root or an entry of the root's $defs, and no cycles.
    refs = {}
    for node, owner in nodes:
        ref = node.get("$ref")
        if ref is None:
            continue
        if ref == "#":
            target = ""
        elif ref.startswith("#/$defs/") and ref.removeprefix("#/$defs/") in defs:
            target = ref.removeprefix("#/$defs/")
        else:
            problems.add(
                _("$ref %(ref)s points outside the schema's $defs") % {"ref": ref}
            )
            continue
        refs.setdefault(owner, []).append(target)
    if problems:
        return sorted(problems)
    if _expanded_nodes(schema, defs, refs, limits.max_nodes) is None:
        return [
            _(
                "it has more than %(max)s subschemas, counting each $ref, or a $ref cycle"
            )
            % {"max": limits.max_nodes}
        ]
    return []


def _expanded_nodes(schema, defs, refs, max_nodes=SCHEMA_MAX_NODES):
    """The number of subschemas of ``schema`` with each ``$ref`` counted as
    its target's, or None past ``max_nodes`` or on a ``$ref`` cycle."""
    sizes = {}
    visiting = set()

    def own_nodes(root, skip_defs):
        count = 0
        stack = [root]
        while stack:
            node = stack.pop()
            if not isinstance(node, dict):
                count += 1
                continue
            count += 1
            for keyword, child in _subschemas(node):
                if skip_defs and keyword == "$defs" and node is root:
                    continue
                stack.append(child)
        return count

    def size(owner):
        if owner in sizes:
            return sizes[owner]
        if owner in visiting:
            return None
        visiting.add(owner)
        root = schema if owner == "" else defs[owner]
        total = own_nodes(root, skip_defs=owner == "")
        for target in refs.get(owner, ()):
            inner = size(target)
            if inner is None:
                return None
            total += inner
            if total > max_nodes:
                return None
        visiting.discard(owner)
        sizes[owner] = total
        return total if total <= max_nodes else None

    return size("")


# ------------------------------------------------------- the checking budget


class OutOfBudget(Exception):
    """A check of data ran out of its budget (``first_error``)."""


_OutOfBudget = OutOfBudget


#: The steps the current check has left, a one-item list; None outside
#: ``check_data`` (no limit).
_left = contextvars.ContextVar("plugin_kinds_left", default=None)


class _Str(str):
    __slots__ = ()

    def __repr__(self):
        return "'…'"


class _List(list):
    #: ``nodes``: the values in it, nested ones and itself included.
    __slots__ = ("nodes",)

    def __repr__(self):
        return "[…]"


class _Dict(dict):
    __slots__ = ("nodes",)

    def __repr__(self):
        return "{…}"


def _cheap(data, max_depth=None):
    """A copy of ``data`` (parsed JSON) whose strings, lists and objects
    print as ``…``; each list and object knows the number of values in it,
    nested ones and itself included (``nodes``). Each value copied costs a
    step (``_charge``). ProtocolError for a whole number past
    ``MAX_SAFE_INTEGER`` or data nested deeper than ``max_depth`` (default
    ``protocol.MAX_DATA_DEPTH``)."""
    from taflor_server.protocol import (
        MAX_DATA_DEPTH,
        PAYLOAD_TOO_LARGE,
        ProtocolError,
    )

    if max_depth is None:
        max_depth = MAX_DATA_DEPTH

    def copy(value, depth):
        kind = type(value)
        if kind is str:
            return _Str(value), 1
        if kind is dict or kind is list:
            if depth > max_depth:
                raise ProtocolError(
                    _("data is nested too deeply"), code=PAYLOAD_TOO_LARGE
                )
            _charge(len(value))
            nodes = 1
            if kind is dict:
                result = _Dict()
                for key, item in value.items():
                    result[_Str(key)], count = copy(item, depth + 1)
                    nodes += count
            else:
                result = _List()
                append = result.append
                for item in value:
                    item, count = copy(item, depth + 1)
                    append(item)
                    nodes += count
            result.nodes = nodes
            return result, nodes
        if kind is int and not -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER:
            raise ProtocolError(
                _("data holds a whole number outside -%(max)s to %(max)s")
                % {"max": MAX_SAFE_INTEGER}
            )
        return value, 1

    return copy(data, 0)[0]


#: What a step of ``CHECK_BUDGET`` is made of, each about a microsecond:
#: one keyword applied to one value (or one value of it walked: the keys
#: ``additionalProperties`` looks at, the values of ``enum``) is a step; one
#: subschema applied to a value (``items``, ``anyOf``) is ``DESCEND_STEPS``,
#: one ``$ref`` followed ``REF_STEPS`` and one error found (also one that an
#: ``anyOf`` then drops) ``ERROR_STEPS``.
DESCEND_STEPS = 8
REF_STEPS = 24
ERROR_STEPS = 12


def _length(value):
    return len(value) if isinstance(value, (list, dict)) else 0


def _cost(keyword, value, instance):
    """The steps one ``keyword`` of a schema costs on ``instance``, its
    errors left out: what it walks and the subschemas it applies."""
    if keyword in ("items", "propertyNames", "contains"):
        return 1 + DESCEND_STEPS * _length(instance)
    if keyword in ("properties", "dependentSchemas"):
        # Each name of the schema is looked up in the value, present or not.
        return (
            1 + _length(value) + DESCEND_STEPS * min(_length(value), _length(instance))
        )
    if keyword == "prefixItems":
        return 1 + DESCEND_STEPS * min(_length(value), _length(instance))
    if keyword in ("allOf", "anyOf", "oneOf"):
        return 1 + DESCEND_STEPS * _length(value)
    if keyword in ("not", "if", "then", "else"):
        return 1 + DESCEND_STEPS
    if keyword == "$ref":
        return REF_STEPS
    if keyword == "additionalProperties":
        return 1 + (DESCEND_STEPS + 1) * _length(instance)
    return 1 + _length(instance) + _length(value)


def _charge(steps):
    left = _left.get()
    if left is not None:
        left[0] -= steps
        if left[0] < 0:
            raise _OutOfBudget


def _counted(keyword, function):
    def counted(validator, value, instance, schema):
        _charge(_cost(keyword, value, instance))
        for error in function(validator, value, instance, schema) or ():
            _charge(ERROR_STEPS)
            yield error

    return counted


def _scalar_key(value):
    """``value`` (a string, number, boolean or null) as JSON Schema compares
    it: ``1`` equals ``1.0``, ``true`` doesn't equal ``1``."""
    return (type(value) is bool, value)


def _unique_items(validator, unique, instance, schema):
    """``uniqueItems``: an array of strings, numbers, booleans and null by a
    set; another one as jsonschema does it, each item compared with each,
    which costs the array's values once per item."""
    if not (unique and validator.is_type(instance, "array")) or len(instance) < 2:
        return
    if all(_is_scalar(item) for item in instance):
        if len({_scalar_key(item) for item in instance}) == len(instance):
            return
    else:
        _charge((len(instance) - 1) * getattr(instance, "nodes", len(instance)))
        yield from _UNIQUE_ITEMS(validator, unique, instance, schema)
        return
    yield ValidationError(f"{instance!r} has non-unique elements")


_UNIQUE_ITEMS = Draft202012Validator.VALIDATORS["uniqueItems"]


#: Draft 2020-12 with every keyword counted against ``CHECK_BUDGET``.
_CountedValidator = validators.extend(
    Draft202012Validator,
    {
        keyword: _counted(keyword, function)
        for keyword, function in {
            **Draft202012Validator.VALIDATORS,
            "uniqueItems": _unique_items,
        }.items()
    },
)


class KindSpec:
    """One plugin object kind (§7.7) as the server enforces it. A server extension's kind
    (``registry.object_kinds``) may have a ``clean(patch, obj)`` of its own, which runs before
    the schema check (``clean_new``, ``check_update``)."""

    def __init__(self, kind, plugin, spec, schema, clean=None):
        self.kind = kind
        self.clean = clean
        self.plugin = plugin
        self.layer = spec.get("layer", TableObject.LAYER_OBJECTS)
        self.unit = spec.get("unit", "px")
        self.min_size = spec.get("minSize")
        self.max_size = spec.get("maxSize")
        self.fixed_size = bool(spec.get("fixedSize", False))
        carried = spec.get("carriedByMaps", False)
        #: None (not carried), "token" (by its centre, sized to the new
        #: grid) or "measure" (scaled with the map).
        self.carried = (
            "measure"
            if isinstance(carried, dict) and carried.get("keepsSize")
            else ("token" if carried else None)
        )
        defaults = spec.get("defaults", {})
        self.default_width = defaults.get("width")
        self.default_height = defaults.get("height")
        self.default_data = defaults.get("data", {})
        fields = spec.get("playerFields", {})
        self.player_create = bool(fields.get("create", False))
        self.player_update = tuple(fields.get("update", ()))
        self.schema = schema

    def __repr__(self):
        return f"KindSpec({self.kind!r})"

    @cached_property
    def validator(self):
        return _CountedValidator(self.schema)

    @cached_property
    def player_object_fields(self):
        """The top-level fields players may change (``playerFields.update``),
        ``data`` when they may change any of it. Only fields a player may
        change on any object count (``protocol.UPDATE_FIELDS``): hidden,
        locked, layer and controllers stay with the GM whatever the
        manifest says."""
        from taflor_server.protocol import UPDATE_FIELDS

        fields = {
            ("data" if path.startswith("data.") else path)
            for path in self.player_update
        }
        return tuple(field for field in UPDATE_FIELDS if field in fields)

    @cached_property
    def player_data_paths(self):
        """The paths into ``data`` players may change, as tuples of keys;
        ``()`` when they may change all of it."""
        if "data" in self.player_update:
            return ((),)
        return tuple(
            tuple(path.split(".")[1:])
            for path in self.player_update
            if path.startswith("data.")
        )


def is_base_kind(kind):
    """Whether ``kind`` (``<plugin>:<name>``) is a base plugin's, which keeps
    its own server code (``TableObject.BUNDLED_KINDS``): its ``dataSchema``
    isn't run here, so it isn't bounded either."""
    return kind in TableObject.BUNDLED_KINDS


def from_manifest(plugin, manifest, read):
    """``{kind: KindSpec}`` of the plugin ``plugin``'s manifest, the base
    kinds left out. ``read(path)`` gives a file's bytes or None. A kind whose
    ``dataSchema`` is missing or out of bounds is left out, and logged."""
    found = {}
    for name, spec in manifest.get("contributes", {}).get("objectKinds", {}).items():
        kind = f"{plugin}:{name}"
        if is_base_kind(kind) or not isinstance(spec, dict):
            continue
        path = spec.get("dataSchema")
        raw = read(posixpath.normpath(path)) if isinstance(path, str) else None
        problems = [_("its dataSchema is missing")] if raw is None else []
        schema = None
        if raw is not None:
            try:
                schema = json.loads(raw)
            except ValueError:
                problems = [_("its dataSchema is no JSON")]
            else:
                problems = schema_problems(schema, size=len(raw))
        if problems:
            logger.warning("object kind %s left out: %s", kind, "; ".join(problems))
            continue
        found[kind] = KindSpec(kind, plugin, spec, schema)
    return found


def bundled_kinds():
    """``{kind: KindSpec}`` of the bundled plugins' kinds, the base kinds
    left out; once per bundle (``bundled.derived``)."""

    def compute():
        found = {}
        for plugin in bundled.plugins():
            folder = plugin.folder.resolve()

            def read(path, folder=folder):
                file = (folder / path).resolve()
                if not file.is_relative_to(folder) or not file.is_file():
                    return None
                return file.read_bytes()

            found.update(from_manifest(plugin.id, plugin.manifest, read))
        return found

    return bundled.derived("plugin-kinds", compute)


# ---------------------------------------------------------------- enforcing


#: The longest path into data an error names.
PATH_MAX_CHARS = 200

#: Without a gridded map under it, a kind measured in cells takes cells of
#: this size (``operations.TOKEN_SIZE``).
DEFAULT_CELL = 64


def _cell(table, spec, x, y, maps=None):
    """Pixels per unit of ``spec`` at ``x``/``y``."""
    if spec.unit != "cell":
        return 1
    from taflor_server import protocol

    return protocol.grid_cell_at(table, x, y, maps) or DEFAULT_CELL


def _clamped(spec, value, cell):
    if spec.min_size is not None:
        value = max(value, spec.min_size * cell)
    if spec.max_size is not None:
        value = min(value, spec.max_size * cell)
    return value


def counted_validator(schema):
    """A draft 2020-12 validator of ``schema`` that counts its work against the
    budget of ``first_error``."""
    return _CountedValidator(schema)


def first_error(validator, data, *, budget, max_depth=None, spent=None):
    """The first ``ValidationError`` of ``data`` against ``validator``
    (``counted_validator``), or None, within ``budget`` steps: ``OutOfBudget``
    when the check would take more. ``ProtocolError`` for data nested deeper than
    ``max_depth`` or with a whole number past ``MAX_SAFE_INTEGER`` (``_cheap``).
    ``spent``, a list, gets the steps the check took appended."""
    left = [budget]
    token = _left.set(left)
    try:
        checked = _cheap(data, max_depth)
        return next(iter(validator.iter_errors(checked)), None)
    finally:
        _left.reset(token)
        if spent is not None:
            spent.append(budget - max(left[0], 0))


def check_data(spec, data):
    """Refuse ``data`` (the whole data of an object of ``spec``'s kind) that
    doesn't match its ``dataSchema``. ``data.ext``, the plugins' own keys
    (§5.3), is left out: the data-key policies check it."""
    from taflor_server.data_policies import EXT
    from taflor_server.protocol import PAYLOAD_TOO_LARGE, ProtocolError

    try:
        error = first_error(
            spec.validator,
            {key: value for key, value in data.items() if key != EXT},
            budget=CHECK_BUDGET,
        )
    except OutOfBudget:
        raise ProtocolError(
            _("data of the kind %(kind)s is too large to check") % {"kind": spec.kind},
            code=PAYLOAD_TOO_LARGE,
        ) from None
    if error is not None:
        path = error.json_path
        if len(path) > PATH_MAX_CHARS:
            path = path[: PATH_MAX_CHARS - 1] + "…"
        raise ProtocolError(
            _("data doesn't match the kind %(kind)s at %(path)s")
            % {"kind": spec.kind, "path": path}
        )


def check_layer(spec, patch):
    """Refuse a layer other than the kind's."""
    from taflor_server.protocol import ProtocolError

    if "layer" in patch and patch["layer"] != spec.layer:
        raise ProtocolError(
            _("objects of the kind %(kind)s lie on the %(layer)s layer")
            % {"kind": spec.kind, "layer": spec.layer}
        )


def _cleaned(spec, patch, obj, checked):
    """``patch`` after the kind's ``clean``. The data it gets has passed the
    schema (``checked``, the whole data checked), so a cleaner reads the types
    its schema promises and a wrong type is refused before it runs. When the
    cleaner changes the data, the data is checked again. A cleaner may change
    the data in place, also deep inside, so the comparison is with a copy
    taken before it runs."""
    before = copy.deepcopy(checked)
    patch = spec.clean(patch, obj)
    if "data" in patch:
        after = (
            {**(obj.data or {}), **patch["data"]} if obj is not None else patch["data"]
        )
        if after != before:
            check_data(spec, after)
    return patch


def clean_new(spec, patch):
    """A new object's cleaned ``patch`` checked for ``spec``: its layer, and
    its data with the kind's default data under it, checked against the
    schema, then the kind's ``clean``."""
    check_layer(spec, patch)
    patch["layer"] = spec.layer
    patch["data"] = {**spec.default_data, **patch.get("data", {})}
    check_data(spec, patch["data"])
    if spec.clean is not None:
        patch = _cleaned(spec, patch, None, patch["data"])
    return patch


def complete_new(table, spec, patch, maps=None):
    """A new object's size: the kind's default size where the patch names
    none, the fixed size of a ``fixedSize`` kind, clamped to the kind's
    limits, in pixels (a ``cell`` kind's in the cells under ``x``/``y``)."""
    cell = _cell(table, spec, patch.get("x", 0.0), patch.get("y", 0.0), maps)
    for side, default in (
        ("width", spec.default_width),
        ("height", spec.default_height),
    ):
        if default is not None and (spec.fixed_size or side not in patch):
            patch[side] = default * cell
        if side in patch:
            patch[side] = _clamped(spec, patch[side], cell)
    return patch


def check_update(table, spec, obj, patch):
    """A change of an object of ``spec``'s kind: the layer stays the kind's,
    a ``fixedSize`` kind keeps its size, a new size is clamped to the
    kind's limits, the data after the change must match the schema, and then
    the kind's ``clean`` runs."""
    from taflor_server.protocol import ProtocolError

    check_layer(spec, patch)
    if spec.fixed_size and any(
        side in patch and patch[side] != getattr(obj, side)
        for side in ("width", "height")
    ):
        raise ProtocolError(
            _("objects of the kind %(kind)s keep their size") % {"kind": spec.kind}
        )
    if "width" in patch or "height" in patch:
        cell = _cell(table, spec, patch.get("x", obj.x), patch.get("y", obj.y))
        for side in ("width", "height"):
            if side in patch:
                patch[side] = _clamped(spec, patch[side], cell)
    checked = None
    if "data" in patch:
        # As ``protocol.set_fields`` merges it.
        checked = {**(obj.data or {}), **patch["data"]}
        check_data(spec, checked)
    if spec.clean is not None:
        patch = _cleaned(spec, patch, obj, checked)
    return patch


def _without(data, paths):
    """A copy of ``data`` without the values at ``paths`` (tuples of keys)."""
    data = json.loads(json.dumps(data))
    for path in paths:
        node = data
        for key in path[:-1]:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, dict):
            node.pop(path[-1], None)
    return data


def check_player_data(spec, before, after):
    """Refuse a player's change of ``data`` (``before`` and ``after`` the
    change) outside the paths ``playerFields.update`` names."""
    from taflor_server.protocol import ROLE_DENIED, ProtocolError

    paths = spec.player_data_paths
    if ((),) == paths or before == after:
        return
    if _without(before, paths) != _without(after, paths):
        raise ProtocolError(_("only the game master may do this"), code=ROLE_DENIED)
