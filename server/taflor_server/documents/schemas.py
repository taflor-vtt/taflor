"""The schemas documents are validated with (SPEC §5.5, §7.3).

A plugin declares its document types in its manifest's ``types``::

    "types": {"actor": {"character": {"schema": "schemas/character.json",
                                       "schemaVersion": 2, "playerCreatable": true}}}

Only a plugin of kind ``system`` declares types other than ``plugin-state``, and only the
game's system (``Game.system``) is used for them. Any plugin may declare
``types["plugin-state"][<name>]`` for its own state. Either way the plugin must be on in the
game's lock: a document of a plugin the game doesn't have takes no writes.

``entry`` finds what the manifest declares for a ``(system, type, subtype)``. The schema file
is read and compiled once per plugin version (an installed version's files never change) and
then kept in this process. It has limits of its own (``SCHEMA_LIMITS``: 256 KiB, 8,192
subschemas with each ``$ref`` expanded) and the same keyword rules as an object kind's
``dataSchema`` (``plugin_kinds.schema_problems``), plus the marker ``x-taflor-limited: true``
on a property of the root schema, which a reader with level ``limited`` sees.

A subtype's starting data (``Entry.initial_data``) is its ``initialData``, or else what the
schema's ``default`` values give (``schema_defaults``): a new document starts with it, under
the data its creator sends (``store.create``). ``creatable`` lists the subtypes a role may
create in a game, for the table's "New …" entries.

``validate`` checks a document's data within ``CHECK_BUDGET`` steps, as an object kind's data
is checked (``plugin_kinds.first_error``), so a schema built to be slow costs at most about
50 ms per write before it is refused with ``payload.too_large``.
"""

import copy
import json
import logging
import posixpath
import threading
from dataclasses import dataclass, field
from pathlib import Path

from django.utils.translation import gettext as _

from taflor_server import bundled, plugin_kinds
from taflor_server.documents import errors
from taflor_server.protocol import PAYLOAD_TOO_LARGE, ProtocolError

logger = logging.getLogger(__name__)

PLUGIN_STATE = "plugin-state"
SYSTEM_KIND = "system"
#: The marker of a property a reader with level ``limited`` sees.
LIMITED = "x-taflor-limited"
SCHEMA_LIMITS = plugin_kinds.SchemaLimits(
    max_bytes=256 * 1024, max_depth=32, max_nodes=8_192, keywords=frozenset({LIMITED})
)
#: The most work one validation of a document may take, in the steps of
#: ``plugin_kinds`` (about a microsecond each, up to 1.7 in the slowest cases measured).
CHECK_BUDGET = 30_000
#: The longest JSON Pointer a refusal names.
PATH_MAX_CHARS = 200


@dataclass(frozen=True)
class Entry:
    """What a plugin's manifest declares for one ``(type, subtype)``, compiled."""

    system: str
    plugin_version: str
    type: str
    subtype: str
    schema_version: int
    player_creatable: bool
    validator: object
    #: The keys of ``data`` a reader with level ``limited`` sees.
    limited_keys: frozenset = frozenset()
    token: dict = field(default_factory=dict)
    #: What a new document starts with (``initialData``, else the schema's defaults).
    initial_data: dict = field(default_factory=dict)
    #: ``{lang: text}``: what the table calls a document of the subtype (``title``).
    title: dict = field(default_factory=dict)


#: How deep ``schema_defaults`` follows a schema, and how many ``$ref`` it resolves.
DEFAULTS_DEPTH = 32
DEFAULTS_REFS = 256
_MISSING = object()


def schema_defaults(schema):
    """The data the ``default`` values of ``schema`` give: the root's ``default`` if it is an
    object, else per property of an object schema its ``default``, or what its own
    properties give (nested objects), following ``$ref`` within the schema. A property
    without a default is left out; ``{}`` when nothing has one."""
    refs = [0]

    def resolve(node):
        while isinstance(node, dict) and isinstance(node.get("$ref"), str):
            ref = node["$ref"]
            refs[0] += 1
            if not ref.startswith("#/") or refs[0] > DEFAULTS_REFS:
                return None
            target = schema
            for token in ref[2:].split("/"):
                token = token.replace("~1", "/").replace("~0", "~")
                target = target.get(token) if isinstance(target, dict) else None
            if "default" in node:
                return node
            node = target
        return node if isinstance(node, dict) else None

    def walk(node, depth):
        node = resolve(node)
        if node is None or depth > DEFAULTS_DEPTH:
            return _MISSING
        if "default" in node:
            return copy.deepcopy(node["default"])
        properties = node.get("properties")
        if not isinstance(properties, dict):
            return _MISSING
        found = {}
        for name, child in properties.items():
            value = walk(child, depth + 1)
            if value is not _MISSING:
                found[name] = value
        return found if found else _MISSING

    found = walk(schema, 0)
    return found if isinstance(found, dict) else {}


_compiled = {}
_compiled_lock = threading.Lock()


def _members(lock):
    """``(id, version, kind, manifest, folder, cache key)`` of the plugins in ``lock``. A
    lock without a stored value has every bundled plugin."""
    from taflor_server.installs import sources

    folders = {plugin.id: plugin.folder for plugin in bundled.plugins()}
    if lock.members is None:
        for plugin in bundled.plugins():
            yield (
                plugin.id,
                plugin.version,
                plugin.kind,
                plugin.manifest,
                plugin.folder,
                ("bundled", plugin.id, plugin.version, str(plugin.folder)),
            )
        return
    for member in lock.members:
        if member.bundled:
            folder = folders.get(member.id)
            key = ("bundled", member.id, member.version, str(folder))
        else:
            folder = member.folder
            key = (member.scope, member.id, member.version, member.sha256, str(folder))
            if member.dev:
                key = (*key, sources.dev_version(folder))
        yield member.id, member.version, member.kind, member.manifest, folder, key


def _read_schema(folder, path):
    """The parsed schema at ``path`` in ``folder`` and its problems."""
    if folder is None or not isinstance(path, str):
        return None, [_("its schema is missing")]
    folder = Path(folder).resolve()
    file = (folder / posixpath.normpath(path)).resolve()
    if not file.is_relative_to(folder) or not file.is_file():
        return None, [_("its schema is missing")]
    if file.stat().st_size > SCHEMA_LIMITS.max_bytes:
        return None, [
            _("it is larger than %(size)s KB")
            % {"size": SCHEMA_LIMITS.max_bytes // 1024}
        ]
    raw = file.read_bytes()
    try:
        schema = json.loads(raw)
    except ValueError:
        return None, [_("its schema is no JSON")]
    return schema, plugin_kinds.schema_problems(schema, len(raw), SCHEMA_LIMITS)


def limited_keys(schema):
    """The properties of the root schema marked ``x-taflor-limited: true``."""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(properties, dict):
        return frozenset()
    return frozenset(
        name
        for name, child in properties.items()
        if isinstance(child, dict) and child.get(LIMITED) is True
    )


def _compile(key, plugin, version, folder, type_, subtype, declared):
    cache_key = (*key, type_, subtype)
    found = _compiled.get(cache_key)
    if found is not None:
        return found
    schema_version = declared.get("schemaVersion")
    if isinstance(schema_version, bool) or not isinstance(schema_version, int):
        problems = [_("its schemaVersion is no whole number")]
        schema = None
    else:
        schema, problems = _read_schema(folder, declared.get("schema"))
    if problems:
        logger.warning(
            "document type %s %s/%s left out: %s",
            plugin,
            type_,
            subtype,
            "; ".join(problems),
        )
        found = problems
    else:
        token = declared.get("token")
        initial = declared.get("initialData")
        title = declared.get("title")
        found = Entry(
            system=plugin,
            plugin_version=version,
            type=type_,
            subtype=subtype,
            schema_version=schema_version,
            player_creatable=declared.get("playerCreatable") is True,
            validator=plugin_kinds.counted_validator(schema),
            limited_keys=limited_keys(schema),
            token=token if isinstance(token, dict) else {},
            initial_data=initial
            if isinstance(initial, dict)
            else schema_defaults(schema),
            title=title if isinstance(title, dict) else {},
        )
    with _compiled_lock:
        _compiled[cache_key] = found
    return found


def forget():
    """Read every schema again, in this process (tests)."""
    with _compiled_lock:
        _compiled.clear()


def entry(game, lock, system, type_, subtype):
    """The ``Entry`` of ``system``'s ``(type, subtype)`` for ``game`` with its ``lock``
    (``locks.Lock``). ``doc.invalid`` with the reason when the plugin isn't on in the game,
    isn't the game's system, doesn't declare the type or its schema is unusable."""
    found = None
    for plugin, version, kind, manifest, folder, key in _members(lock):
        if plugin == system:
            found = (plugin, version, kind, manifest, folder, key)
            break
    if found is None:
        raise errors.invalid(
            _("%(system)s is not on in this game") % {"system": system}
        )
    plugin, version, kind, manifest, folder, key = found
    if type_ != PLUGIN_STATE and (kind != SYSTEM_KIND or game.system != system):
        raise errors.invalid(
            _("%(system)s is not this game's system") % {"system": system}
        )
    types = manifest.get("types")
    declared = types.get(type_) if isinstance(types, dict) else None
    declared = declared.get(subtype) if isinstance(declared, dict) else None
    if not isinstance(declared, dict):
        raise errors.invalid(
            _("%(system)s declares no documents of the type %(type)s/%(subtype)s")
            % {"system": system, "type": type_, "subtype": subtype}
        )
    compiled = _compile(key, plugin, version, folder, type_, subtype, declared)
    if not isinstance(compiled, Entry):
        raise errors.invalid(
            _(
                "the schema of %(type)s/%(subtype)s in %(system)s is unusable: %(problem)s"
            )
            % {
                "type": type_,
                "subtype": subtype,
                "system": system,
                "problem": compiled[0],
            }
        )
    return compiled


def creatable(game, lock, role):
    """The ``Entry`` of every ``(type, subtype)`` of ``game``'s system that ``role`` may
    create (Q2): every declared one for the GM, the ``playerCreatable`` ones for a player,
    none for anyone else. ``plugin-state`` subtypes and types whose schema is unusable are
    left out. In the manifest's order."""
    from taflor_server.host import ROLE_GM, ROLE_PLAYER

    if role not in (ROLE_GM, ROLE_PLAYER) or not game.system:
        return []
    manifest = next(
        (
            manifest
            for plugin, _version, kind, manifest, _folder, _key in _members(lock)
            if plugin == game.system and kind == SYSTEM_KIND
        ),
        None,
    )
    types = manifest.get("types") if isinstance(manifest, dict) else None
    found = []
    for type_, subtypes in (types or {}).items():
        if type_ == PLUGIN_STATE or not isinstance(subtypes, dict):
            continue
        for subtype in subtypes:
            try:
                compiled = entry(game, lock, game.system, type_, subtype)
            except errors.DocumentError:
                continue
            if role == ROLE_GM or compiled.player_creatable:
                found.append(compiled)
    return found


def validate(entry, data, max_depth, *, budget=None, spent=None):
    """Refuse ``data`` that doesn't match ``entry``'s schema: ``doc.invalid`` with the JSON
    Pointer (from the document, ``/data/…``) of the first value it refuses, or
    ``payload.too_large`` when the check takes more than ``CHECK_BUDGET`` steps. A whole
    number past ``MAX_SAFE_INTEGER`` is ``doc.invalid`` too. ``budget`` instead of
    ``CHECK_BUDGET``, and ``spent`` gets the steps taken (``plugin_kinds.first_error``)."""
    try:
        error = plugin_kinds.first_error(
            entry.validator,
            data,
            budget=CHECK_BUDGET if budget is None else budget,
            max_depth=max_depth,
            spent=spent,
        )
    except plugin_kinds.OutOfBudget:
        raise errors.too_large(_("the document is too large to check")) from None
    except ProtocolError as error:
        # A whole number past MAX_SAFE_INTEGER: data, not size, so doc.invalid.
        if error.code == PAYLOAD_TOO_LARGE:
            raise errors.too_large(str(error)) from None
        raise errors.invalid(str(error), path="/data") from None
    if error is None:
        return
    from taflor_server.documents.patch import pointer_of

    path = pointer_of(["data", *error.absolute_path])
    if len(path) > PATH_MAX_CHARS:
        path = path[: PATH_MAX_CHARS - 1] + "…"
    raise errors.invalid(
        _("the document doesn't match its schema at %(path)s") % {"path": path},
        path=path,
    )
