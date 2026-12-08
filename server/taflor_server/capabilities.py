"""The capability catalogue (SPEC §6.4): what a table may offer, and what each
capability gates.

A table's capabilities come from the host (``TableHost.table_capabilities``).
A table without a capability refuses the client messages it gates with the
error code ``capability.missing``, and refuses to create objects of the kinds
it gates. ``CATALOGUE`` is ``capabilities.json`` of ``@taflor/protocol``
(``taflor_protocol.capabilities()``).
Server extensions add theirs through ``registry.capabilities``, named ``<id>.<name>`` (§9.3),
which calls ``register``.
"""

import re
from dataclasses import dataclass

import taflor_protocol

#: The error code of a refusal for a missing capability (§6.3).
MISSING = "capability.missing"

#: The socket's keepalive (``presence.ping``, answered with ``presence.pong``):
#: transport, which the catalogue doesn't gate (a test checks that), so a table without ``presence``
#: stays among the open tables (``presence.tables_with_people``) and keeps
#: getting pushes such as ``looks``. ``presence`` gates what members see of
#: each other: ``state.presence`` and the ``presence`` broadcasts.
TRANSPORT = frozenset({"presence.ping", "presence.pong"})

#: An extension's capability: ``<extension id>.<name>`` (§2.7, §9.3).
EXTENSION_NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{1,31}\.[a-z0-9][a-z0-9-]{0,31}")


@dataclass(frozen=True)
class Capability:
    """One catalogue entry. ``gates`` are message types, ``x.*`` for every
    message of a prefix; client messages among them are refused without the
    capability, server messages are not sent. ``kinds`` are the object kinds
    a table without it does not create."""

    name: str
    gates: tuple[str, ...] = ()
    kinds: tuple[str, ...] = ()
    since: str = "1.0.0"

    def gates_message(self, message_type):
        return any(
            message_type.startswith(gate[:-1])
            if gate.endswith(".*")
            else message_type == gate
            for gate in self.gates
        )


#: The core's catalogue, read from ``@taflor/protocol`` (``taflor_protocol``).
CATALOGUE = tuple(
    Capability(
        entry["name"],
        gates=tuple(entry["gates"]),
        kinds=tuple(entry.get("kinds", ())),
        since=entry["since"],
    )
    for entry in taflor_protocol.capabilities().values()
)

_registry = {capability.name: capability for capability in CATALOGUE}

#: The names of the core's catalogue, in its order.
NAMES = tuple(capability.name for capability in CATALOGUE)


def register(capability):
    """Add a server extension's capability (``<id>.<name>``) to the catalogue."""
    if not EXTENSION_NAME_RE.fullmatch(capability.name):
        raise ValueError(
            f"an extension's capability is <id>.<name>: {capability.name!r}"
        )
    known = _registry.get(capability.name)
    if known is not None and known != capability:
        raise ValueError(f"capability {capability.name!r} is registered already")
    _registry[capability.name] = capability


def unregister(name):
    """Take back an extension's capability ``name`` (it failed, or a test is done)."""
    if name not in NAMES:
        _registry.pop(name, None)


def known():
    """Every capability of the catalogue, the extensions' included."""
    return tuple(_registry.values())


def for_message(message_type):
    """The capability a message needs, or None (always for ``TRANSPORT``)."""
    if message_type in TRANSPORT:
        return None
    return next(
        (
            capability.name
            for capability in _registry.values()
            if capability.gates_message(message_type)
        ),
        None,
    )


def for_kind(kind):
    """The capability objects of ``kind`` need, or None."""
    return next(
        (
            capability.name
            for capability in _registry.values()
            if kind in capability.kinds
        ),
        None,
    )


def missing_for_message(message_type, offered):
    """The capability ``message_type`` needs that ``offered`` lacks, or None."""
    needed = for_message(message_type)
    return needed if needed is not None and needed not in offered else None


def missing_for_kind(kind, offered):
    """The capability ``kind`` needs that ``offered`` lacks, or None."""
    needed = for_kind(kind)
    return needed if needed is not None and needed not in offered else None
