"""The registries of the server extensions (SPEC §9.3): ``object_kinds``, ``object_shape``,
``data_policies``, ``capabilities``, ``doc_kinds``, ``messages``, ``token_providers``,
``library_providers``, ``dice_systems`` and ``auth_methods``. The listeners are signals
(``hooks``). An extension reaches
them as ``api.registry`` (§9.4) and registers in its ``AppConfig.ready``::

    from taflor_server import api

    registry = api.registry
    registry.object_kinds.register(
        "pbta:clock", {"defaults": {"data": {"segments": 4}}}, schema=CLOCK, extension="pbta"
    )
    registry.object_shape.register(clock_meta, extension="pbta")

Every entry belongs to the extension named by ``extension``, its descriptor's ``id``:

- An extension that isn't active (``extensions``, incompatible or failed) registers nothing.
  Its ``ready`` still runs, since Django loads every app in ``INSTALLED_APPS``, so the
  registries ignore what it registers, and log that.
- A name registered already, by another extension or by the core, is a conflict, and so is a
  name outside the extension's namespace. The extension that registers it fails: everything it
  registered goes again, and the dashboard shows the reason. The server still starts.
- An ``extension`` that names no extension at all raises ``LookupError``: there is nothing to
  mark failed, and the mistake shows at the first start.
- An extension whose descriptor names a ``plugin`` is enabled only in the games that use that
  plugin (``extensions.enabled_ids``). Its object kinds, shapes, data-key policies and
  providers apply only there, and its dice system in the games of that system. The capabilities, document kinds and authentication methods
  are catalogues, and are the same everywhere.

A table's token source and library providers are the host's followed by those of the
extensions enabled for its game (``token_providers_for``, ``library_providers_for``). A system
plugin's extension may bring the Python form of its dice (``dice_systems``), which
``DefaultHost.dice_system`` gives for the games of that system.
"""

import json
import logging
import re
from pathlib import Path

import taflor_protocol

from taflor_server import extensions, plugin_messages
from taflor_server.capabilities import Capability
from taflor_server.host import DataKeyPolicy

logger = logging.getLogger(__name__)

Message = plugin_messages.Message

__all__ = [
    "Capability",
    "DataKeyPolicy",
    "Message",
    "auth_methods",
    "capabilities",
    "data_policies",
    "dice_systems",
    "doc_kinds",
    "library_providers",
    "library_providers_for",
    "messages",
    "object_kinds",
    "object_shape",
    "token_providers",
    "token_providers_for",
]

#: A short name (``common/v1.json`` ``$defs/shortName``): the part after ``<id>:`` or ``<id>.``.
SHORT_NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


def _owner(extension):
    """The extension ``extension`` (an id), whatever its status. ``LookupError`` if there is
    none."""
    found = next(
        (ext for ext in extensions.all_extensions() if ext.id == extension), None
    )
    if found is None:
        raise LookupError(f"there is no server extension {extension!r}")
    return found


def _prefixes(ext):
    """The prefixes the names of ``ext`` may have: its id, and its plugin's (the server half of
    the plugin's own kinds)."""
    return {ext.id, ext.plugin} - {None}


class Registry:
    """The entries of one registry, each owned by an extension: ``{name: (extension id,
    value)}``. The subclasses check what is registered and add the entries."""

    #: The registry's name in §9.3 and in the reasons.
    name = ""

    def __init__(self):
        self._entries = {}

    def __len__(self):
        return len(self._entries)

    def _accepts(self, extension):
        """The active extension ``extension`` that registers, or None when it isn't active."""
        ext = _owner(extension)
        if not ext.active:
            logger.info(
                "%s: the server extension %s is %s, its entries are left out",
                self.name,
                ext.id,
                ext.status,
            )
            return None
        return ext

    def _refuse(self, ext, reason):
        """``ext`` registered something it may not: it fails, and all it registered goes."""
        logger.error("The server extension %s fails: %s: %s", ext.id, self.name, reason)
        extensions.fail_later(ext, f"{self.name}: {reason}")
        drop(ext.id)

    def _taken(self, name):
        """Who has ``name`` already: an extension id, ``"the core"``, or None."""
        entry = self._entries.get(name)
        return entry[0] if entry is not None else None

    def _add(self, ext, entries):
        """Add ``{name: value}`` of ``ext`` unless one of the names is taken. All or nothing.
        Returns whether they were added."""
        for name in entries:
            owner = self._taken(name)
            if owner is not None:
                self._refuse(ext, f"{name} is registered by {owner} already")
                return False
        for name, value in entries.items():
            self._entries[name] = (ext.id, value)
            self._added(name, value)
        return True

    def _added(self, name, value):
        """After an entry is added: for registries that hand it on."""

    def _removed(self, name, value):
        """After an entry is dropped."""

    def drop(self, extension):
        """Take back every entry of ``extension`` (an id)."""
        for name, (owner, value) in list(self._entries.items()):
            if owner == extension:
                del self._entries[name]
                self._removed(name, value)

    def owner(self, name):
        """The id of the extension that registered ``name``, or None."""
        return self._taken(name) if self._taken(name) != CORE else None

    def entries(self, enabled=None):
        """``{name: value}`` of the extensions in ``enabled`` (ids), of all with None."""
        return {
            name: value
            for name, (owner, value) in self._entries.items()
            if owner != CORE and (enabled is None or owner in enabled)
        }


#: The owner of a name the core has (``Registry._taken``).
CORE = "the core"


class ObjectKinds(Registry):
    """``object_kinds``: the server half of an object kind ``<id>:<name>`` (§5.2, §7.7).

    ``register(kind, spec=None, *, schema, clean=None, extension)``:

    - ``spec`` has the fields of a plugin manifest's ``contributes.objectKinds`` entry
      (``kindSpec`` in ``manifest/v2.json``) but ``dataSchema``: ``layer``, ``unit``,
      ``minSize``, ``maxSize``, ``fixedSize``, ``carriedByMaps``, ``defaults`` (``width``,
      ``height``, ``data``) and ``playerFields`` (``create``, ``update``).
    - ``schema`` is the JSON Schema of the objects' ``data`` (draft 2020-12), with the bounds
      of a plugin's ``dataSchema`` (``plugin_kinds.schema_problems``).
    - ``clean(patch, obj)``, if given, runs after the defaults are filled in and after the
      schema check, on a new object's values (``obj`` None) and on every change, so it reads the
      types the schema promises. It returns the patch, and refuses with ``api.ProtocolError``.
      Data it changes is checked again.

    ``<id>`` is the extension's id, or the plugin its descriptor names: then this is the server
    half of the plugin's own kind, and on the server it takes the place of the plugin manifest's
    entry. A base kind (``TableObject.BUNDLED_KINDS``) keeps the core's code.
    """

    name = "object_kinds"

    def register(self, kind, spec=None, *, schema, clean=None, extension):
        from taflor_server import plugin_kinds
        from taflor_server.models import TableObject

        ext = self._accepts(extension)
        if ext is None:
            return None
        prefix, colon, short = (
            kind.partition(":") if isinstance(kind, str) else ("", "", "")
        )
        if (
            not colon
            or prefix not in _prefixes(ext)
            or not SHORT_NAME_RE.fullmatch(short)
        ):
            names = " or ".join(f"{p}:<name>" for p in sorted(_prefixes(ext)))
            return self._refuse(
                ext, f"{kind!r} is no kind of its own, those are {names}"
            )
        if kind in TableObject.BUNDLED_KINDS:
            return self._refuse(ext, f"{kind} is a base plugin's kind")
        spec = {} if spec is None else spec
        problems = _kind_spec_problems(spec)
        if problems:
            return self._refuse(ext, f"{kind}: {'; '.join(problems)}")
        problems = plugin_kinds.schema_problems(schema)
        if problems:
            return self._refuse(ext, f"{kind}: its schema: {'; '.join(problems)}")
        if clean is not None and not callable(clean):
            return self._refuse(ext, f"{kind}: clean is not callable")
        found = plugin_kinds.KindSpec(kind, prefix, spec, schema, clean=clean)
        return found if self._add(ext, {kind: found}) else None

    def spec(self, kind, lock):
        """The ``KindSpec`` of ``kind`` if an extension enabled with ``lock`` registered it."""
        entry = self._entries.get(kind)
        if entry is None or entry[0] not in extensions.enabled_ids(lock):
            return None
        return entry[1]


def _kind_spec_problems(spec):
    """What is wrong with ``spec`` as a manifest's ``kindSpec`` without its ``dataSchema``."""
    if not isinstance(spec, dict):
        return ["the spec is no dict"]
    if "dataSchema" in spec:
        return ["give the schema as schema, not as dataSchema"]
    validator = _kind_spec_validator()
    errors = sorted(
        validator.iter_errors({**spec, "dataSchema": "data.json"}),
        key=lambda error: list(error.absolute_path),
    )
    return [
        f"{'.'.join(str(part) for part in error.absolute_path) or 'spec'}: {error.message}"
        for error in errors
    ]


_validator = None


def _kind_spec_validator():
    global _validator
    if _validator is None:
        base = taflor_protocol.validator("manifest/v2.json")
        _validator = base.evolve(
            schema={
                "$ref": f"{taflor_protocol.BASE_URI}manifest/v2.json#/$defs/kindSpec"
            }
        )
    return _validator


class ObjectShape(Registry):
    """``object_shape``: what an extension adds to the objects' shape (§6.5), under
    ``meta.<id>``.

    ``register(function, *, extension)``, one function per extension: ``function(obj, for_gm)``
    returns a dict (empty or None for nothing), for the game master or for players. It must not
    give players what they may not see. The answer is cached with the host's ``meta``
    (``shaping``) and forgotten when ``api.object_changed`` or ``api.sync_source`` is called
    for the object. A function that raises leaves its part out, and is logged.
    """

    name = "object_shape"

    def register(self, function, *, extension):
        ext = self._accepts(extension)
        if ext is None:
            return None
        if not callable(function):
            return self._refuse(ext, "the shape is not callable")
        return function if self._add(ext, {ext.id: function}) else None

    def meta(self, obj, for_gm, enabled):
        """``{extension id: dict}`` for ``obj`` from the extensions in ``enabled``, the empty
        ones left out."""
        found = {}
        for extension, (owner, function) in self._entries.items():
            if owner not in enabled:
                continue
            try:
                extra = function(obj, for_gm)
            # An extension's bug must not break the shapes every client gets.
            except Exception:  # noqa: BLE001
                logger.exception("object_shape of the server extension %s", extension)
                continue
            if extra:
                found[extension] = dict(extra)
        return found


class DataPolicies(Registry):
    """``data_policies``: the data-key policies (§5.3) of an extension's kinds, and of keys it
    adds to other kinds.

    ``register(*policies, extension)`` takes ``DataKeyPolicy`` objects. A key the core has a
    policy for (``data_policies.CORE_POLICIES``) or another extension registered is a conflict,
    and so is ``ext`` (the plugins' namespace). The policies decide writes after the host's
    providers', and before the core's.
    """

    name = "data_policies"

    def register(self, *policies, extension):
        from taflor_server import data_policies

        ext = self._accepts(extension)
        if ext is None:
            return None
        entries = {}
        for policy in policies:
            if not isinstance(policy, DataKeyPolicy):
                return self._refuse(ext, f"not a DataKeyPolicy: {policy!r}")
            if policy.key == data_policies.EXT:
                return self._refuse(ext, "data.ext belongs to the plugins (§5.3)")
            name = (policy.kind, policy.key)
            if name in entries:
                return self._refuse(ext, f"{policy.kind}.{policy.key} is given twice")
            entries[name] = policy
        return policies if self._add(ext, entries) else None

    def _taken(self, name):
        from taflor_server import data_policies

        if name in data_policies.core_names():
            return CORE
        return super()._taken(name)

    def policies(self, enabled):
        """The policies of the extensions in ``enabled``, in registration order."""
        return tuple(self.entries(enabled).values()) if self._entries else ()


class Capabilities(Registry):
    """``capabilities``: named capabilities (§6.4) of the catalogue, ``<id>.<name>``.

    ``register(capability, *, extension)`` takes a ``Capability``. Its ``gates`` (message types)
    and ``kinds`` should be the extension's own. Whether a table offers it is the host's
    ``table_capabilities``.
    """

    name = "capabilities"

    def register(self, capability, *, extension):
        from taflor_server import capabilities

        ext = self._accepts(extension)
        if ext is None:
            return None
        if not isinstance(capability, Capability):
            return self._refuse(ext, f"not a Capability: {capability!r}")
        prefix, dot, short = capability.name.partition(".")
        if (
            not dot
            or prefix not in _prefixes(ext)
            or not SHORT_NAME_RE.fullmatch(short)
        ):
            names = " or ".join(f"{p}.<name>" for p in sorted(_prefixes(ext)))
            return self._refuse(
                ext,
                f"{capability.name!r} is no capability of its own, those are {names}",
            )
        if capability.name in capabilities.NAMES:
            return self._refuse(ext, f"{capability.name} is the core's")
        return capability if self._add(ext, {capability.name: capability}) else None

    def _added(self, name, value):
        from taflor_server import capabilities

        capabilities.register(value)

    def _removed(self, name, value):
        from taflor_server import capabilities

        capabilities.unregister(name)


class DocKinds(Registry):
    """``doc_kinds``: what the table documents (OD-3, ``api.docs``) know about an extension's
    kind.

    ``register(entry, *, creator=None, extension)`` takes an ``api.docs.KindDoc`` for one of
    the extension's kinds (``<id>:<name>``, as for ``object_kinds``) and, if objects of the kind
    may be created through the documents, an ``api.docs.Creator`` subclass for the same kind.
    """

    name = "doc_kinds"

    def register(self, entry, *, creator=None, extension):
        from taflor_server import docs

        ext = self._accepts(extension)
        if ext is None:
            return None
        if not isinstance(entry, docs.KindDoc):
            return self._refuse(ext, f"not a KindDoc: {entry!r}")
        prefix, colon, short = entry.kind.partition(":")
        if (
            not colon
            or prefix not in _prefixes(ext)
            or not SHORT_NAME_RE.fullmatch(short)
        ):
            return self._refuse(ext, f"{entry.kind!r} is no kind of its own")
        if creator is not None and (
            not isinstance(creator, type)
            or not issubclass(creator, docs.Creator)
            or creator.kind != entry.kind
        ):
            return self._refuse(
                ext, f"{entry.kind}: the creator is no Creator of the kind"
            )
        return entry if self._add(ext, {entry.kind: (entry, creator)}) else None

    def _taken(self, name):
        from taflor_server import docs

        if name not in self._entries and (
            docs.kind_doc(name) is not None or docs.creator(name) is not None
        ):
            return CORE
        return super()._taken(name)

    def _added(self, name, value):
        from taflor_server import docs

        entry, creator = value
        docs.register_kind(entry)
        if creator is not None:
            docs.register_creator(creator)

    def _removed(self, name, value):
        from taflor_server import docs

        entry, creator = value
        docs.unregister_kind(entry.kind)
        if creator is not None:
            docs.unregister_creator(entry.kind)


class Providers(Registry):
    """``token_providers`` and ``library_providers``: providers (§8.4, §8.6) with an ``id``.

    ``register(provider, *, extension)`` takes a ``TokenSourceProvider`` or a
    ``LibraryProvider`` (``api.host``'s protocols). Ids are unique among the extensions, and a
    provider whose id the host's list of a table has already is left out of that table's list
    and logged once: the host's never gives way.
    """

    #: The methods a provider must have.
    methods = ()

    def __init__(self, name, methods):
        super().__init__()
        self.name = name
        self.methods = methods
        self._shadowed = set()

    def register(self, provider, *, extension):
        ext = self._accepts(extension)
        if ext is None:
            return None
        provider_id = getattr(provider, "id", None)
        if not isinstance(provider_id, str) or not provider_id:
            return self._refuse(ext, f"the provider {provider!r} has no id")
        missing = [m for m in self.methods if not callable(getattr(provider, m, None))]
        if missing:
            return self._refuse(
                ext, f"the provider {provider_id} lacks {', '.join(missing)}"
            )
        return provider if self._add(ext, {provider_id: provider}) else None

    def for_table(self, table, host_providers):
        """``host_providers`` (the host's list for ``table``) followed by the providers of the
        extensions enabled for its game, without those whose id the host's list has."""
        if not self._entries:
            return list(host_providers)
        merged = list(host_providers)
        taken = {getattr(provider, "id", None) for provider in merged}
        for provider_id, provider in self.entries(
            extensions.enabled_for_table(table)
        ).items():
            if provider_id in taken:
                if provider_id not in self._shadowed:
                    self._shadowed.add(provider_id)
                    logger.warning(
                        "%s: the host has a provider %s already, the server extension "
                        "%s's is left out",
                        self.name,
                        provider_id,
                        self.owner(provider_id),
                    )
                continue
            merged.append(provider)
        return merged


class DiceSystems(Registry):
    """``dice_systems``: the Python form of a system plugin's dice (§8.5).

    ``register(system, *, extension)`` takes a ``DiceSystem`` (``id``, ``spec``, ``parse``,
    ``evaluate``, ``initiative``) from an extension whose descriptor names a plugin of kind
    ``system``, one per plugin. ``DefaultHost.dice_system`` gives it, in place of the plugin's
    declarative ``dice``, for a game whose ``system`` is that plugin
    (``dice_spec.game_system``). A host that overrides ``dice_system`` keeps its own. Since a
    game has one system, there is no second provider for its dice.

    A bundled plugin of another kind is refused here. For an installed plugin the kind is only
    known in a game's lock: there a plugin of another kind is never the game's system, so its
    extension's dice system is not used.
    """

    name = "dice_systems"
    methods = ("parse", "evaluate", "initiative")

    def register(self, system, *, extension):
        from taflor_server import bundled

        ext = self._accepts(extension)
        if ext is None:
            return None
        if ext.plugin is None:
            return self._refuse(
                ext,
                "a dice system belongs to a system plugin, and the descriptor names none",
            )
        plugin = next((p for p in bundled.plugins() if p.id == ext.plugin), None)
        if plugin is not None and plugin.kind != "system":
            return self._refuse(
                ext,
                f"a dice system belongs to a system plugin, and {ext.plugin} is of kind "
                f"{plugin.kind}",
            )
        missing = [m for m in self.methods if not callable(getattr(system, m, None))]
        if not isinstance(getattr(system, "id", None), str) or missing:
            return self._refuse(ext, f"{system!r} is no DiceSystem")
        return system if self._add(ext, {ext.plugin: system}) else None

    def of_plugin(self, plugin_id):
        """The dice system an active extension of ``plugin_id`` brings, or None."""
        if not self._entries:
            return None
        return self.entries().get(plugin_id)


#: The prefixes of the host's own login methods (§4.2): no extension's method takes them, even an
#: extension with such an id, so ``oidc:<name>`` always means an OIDC provider.
RESERVED_METHOD_PREFIXES = frozenset(
    {"oidc", "password", "game-account", "host-session"}
)


class AuthMethods(Registry):
    """``auth_methods``: login methods (§4.2) an extension adds, ``<id>:<name>``.

    ``register(method, *, extension)`` takes an object with ``id`` and ``label``, and the rest
    of the ``AuthMethod`` interface of §4.2. This is the slot only: the login pages take their
    methods from the instance's authentication, which reads ``methods()``.
    """

    name = "auth_methods"

    def register(self, method, *, extension):
        ext = self._accepts(extension)
        if ext is None:
            return None
        method_id = getattr(method, "id", None)
        prefix, colon, short = (
            method_id.partition(":") if isinstance(method_id, str) else ("", "", "")
        )
        if (
            not colon
            or prefix not in _prefixes(ext)
            or prefix in RESERVED_METHOD_PREFIXES
            or not SHORT_NAME_RE.fullmatch(short)
        ):
            return self._refuse(ext, f"{method_id!r} is no method id of its own")
        if not isinstance(getattr(method, "label", None), str):
            return self._refuse(ext, f"the method {method_id} has no label")
        return method if self._add(ext, {method_id: method}) else None

    def methods(self):
        """``{id: method}`` of the active extensions' methods, in registration order."""
        return self.entries()


class Messages(Registry):
    """``messages``: namespaced messages ``x.<id>.<name>`` of an extension (§6.6).

    ``register(message_type, handler=None, *, mode="command", roles, schema, to=None,
    rate=None, extension)``:

    - ``message_type`` is ``x.<id>.<name>``, ``<id>`` the extension's id or its plugin.
    - ``mode`` is ``command``, whose ``handler(message)`` gets a ``plugin_messages.Message``
      and is the authority: it runs in one transaction, refuses with ``api.ProtocolError``
      (codes ``x.<id>.<reason>`` for its own reasons) and returns a reply (JSON) or None. Or
      ``relay`` without a handler, to ``to`` (``all``, ``gm`` or ``others``). ``query`` comes
      with 1.x.
    - ``roles`` are the roles that may send it (``gm``, ``player``, ``viewer``), ``schema`` the
      payload's JSON Schema, a dict or a path in the extension's app folder, with the bounds of
      a plugin kind's ``dataSchema``, and ``rate`` ``"<n>/s"`` or ``"<n>/m"`` per socket.

    A message is the game's when the extension is enabled for it (``extensions.enabled_ids``).
    """

    name = "messages"

    def register(
        self,
        message_type,
        handler=None,
        *,
        mode="command",
        roles,
        schema,
        to=None,
        rate=None,
        extension,
    ):
        ext = self._accepts(extension)
        if ext is None:
            return None
        match = (
            plugin_messages.TYPE_RE.fullmatch(message_type)
            if isinstance(message_type, str)
            else None
        )
        if match is None or match[1] not in _prefixes(ext):
            names = " or ".join(f"x.{p}.<name>" for p in sorted(_prefixes(ext)))
            return self._refuse(
                ext, f"{message_type!r} is no message of its own, those are {names}"
            )
        problems = []
        if mode == "query":
            problems.append("query messages come with 1.x")
        elif mode == "command":
            if not callable(handler):
                problems.append("a command needs a handler")
            if to is not None:
                problems.append("to is for relay messages")
        elif mode == "relay":
            if handler is not None:
                problems.append("a relay message has no handler")
            if (to or "all") not in plugin_messages.TARGETS:
                problems.append("to is all, gm or others")
        else:
            problems.append("the mode is command or relay")
        roles = (
            frozenset(roles)
            if isinstance(roles, (list, tuple, set, frozenset))
            else None
        )
        if not roles or not roles <= set(plugin_messages.ROLES):
            problems.append("the roles are gm, player or viewer")
        parsed = plugin_messages.parse_rate(rate)
        if parsed is None:
            problems.append("the rate is '<n>/s' or '<n>/m'")
        schema, schema_problems = self._schema(ext, schema)
        problems += schema_problems
        if problems:
            return self._refuse(ext, f"{message_type}: {'; '.join(problems)}")
        validator, schema_problems = plugin_messages.schema_validator(schema)
        if schema_problems:
            return self._refuse(
                ext, f"{message_type}: its schema: {'; '.join(schema_problems)}"
            )
        spec = plugin_messages.MessageSpec(
            message_type,
            match[1],
            mode,
            roles,
            validator,
            to=(to or "all") if mode == "relay" else None,
            rate=parsed,
            handler=handler,
        )
        return spec if self._add(ext, {message_type: spec}) else None

    @staticmethod
    def _schema(ext, schema):
        """``(schema, problems)``: a dict as it is, a path read from the extension's app."""
        if isinstance(schema, dict):
            return schema, []
        if not isinstance(schema, str):
            return None, ["the schema is a dict or a path"]
        from django.apps import apps

        try:
            folder = Path(apps.get_app_config(ext.app_label).path).resolve()
        except LookupError:
            folder = None
        file = None if folder is None else (folder / schema).resolve()
        if file is None or not file.is_relative_to(folder) or not file.is_file():
            return None, [f"the schema {schema} is no file of the extension"]
        try:
            return json.loads(file.read_bytes()), []
        except ValueError:
            return None, [f"the schema {schema} is no JSON"]

    def spec(self, message_type, lock):
        """The ``MessageSpec`` of ``message_type`` if an extension enabled with ``lock``
        registered it."""
        entry = self._entries.get(message_type)
        if entry is None or entry[0] not in extensions.enabled_ids(lock):
            return None
        return entry[1]


object_kinds = ObjectKinds()
object_shape = ObjectShape()
data_policies = DataPolicies()
capabilities = Capabilities()
doc_kinds = DocKinds()
messages = Messages()
token_providers = Providers(
    "token_providers",
    ("kinds", "list", "resolve", "image", "apply_token_patch", "policies"),
)
library_providers = Providers("library_providers", ("browse", "add", "keep_as", "kept"))
dice_systems = DiceSystems()
auth_methods = AuthMethods()

#: Every registry, for ``drop``.
ALL = (
    object_kinds,
    object_shape,
    data_policies,
    capabilities,
    doc_kinds,
    messages,
    token_providers,
    library_providers,
    dice_systems,
    auth_methods,
)


def token_providers_for(table, host=None):
    """``table``'s token source providers: the host's (``host.token_providers(table)``, the
    configured host without ``host``), then those of the extensions enabled for its game. A
    host that overrides ``token_provider`` or ``resolve`` finds its providers here, with
    ``host=self``, so the extensions' stay in."""
    from taflor_server.host import get_host

    host = host or get_host()
    return token_providers.for_table(table, host.token_providers(table))


def library_providers_for(table, host=None):
    """``table``'s library providers: the host's (``host.library_providers(table)``), then
    those of the extensions enabled for its game, as ``token_providers_for``."""
    from taflor_server.host import get_host

    host = host or get_host()
    return library_providers.for_table(table, host.library_providers(table))


def drop(extension):
    """Take back every entry of ``extension`` (an id) from every registry: it failed."""
    for registry in ALL:
        registry.drop(extension)
