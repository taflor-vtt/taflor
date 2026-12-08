"""The in-process conformance runner (SPEC §13.2, ``protocol/conformance/FORMAT.md``).

``run_scenario(sockets, scenario)`` builds the scenario's fixture on the
host ``TABLE_HOST`` names (the test host ``FakeHost``, or ``StandaloneHost``
with a ``seat`` function), connects its seats through ``TableSockets`` and
plays its steps against the real ``TableConsumer``. A failing step raises
``AssertionError`` naming the scenario, the step and what the seat got; a
scenario that breaks the format raises ``ScenarioError``.

The sockets deliver every broadcast before a step reads an inbox, so the
runner needs no timeouts: an ``expect`` looks at what has arrived, and
"settling" is delivering what is queued. The sockets also check every
message a seat gets against ``server-message.json`` (``TableSocketTestMixin``
asserts that at the end of the test); the runner checks every ``send``
against ``client-message.json``.

Fixture details of this runner:

- Seats are given their role by ``seat(table, user, role)``: the host's own
  ``seat`` (``FakeHost``) unless the caller passes one.
- A table without ``capabilities`` gets the host's defaults
  (``TableHost.table_capabilities``), and ``docs`` with a ``system``.
- ``policies`` replace the host's policies (``TableHost.policies``) for the
  scenario (FORMAT.md, Fixture).
- ``messages`` are the namespaced messages the game's plugins declare
  (``plugin_messages.declared``) for the scenario, each schema given inline.
- ``denied`` seats are users without a seat at a game that is not public.
  An ``anonymous`` viewer makes the game public, so a scenario can't have
  both.
- A fixture object takes ``protocol.CREATE_DEFAULTS`` for its kind, then the
  fields given; ``controlled_by`` names seats. A map's ``explored`` areas
  become its ``fog_explored``, and once every object is there
  ``fog.refresh_fogged`` puts the objects in unexplored fog into it.
- ``system`` adds the ``conformance`` system plugin
  (``taflor_protocol.conformance_system_dir()``) to the game's lock for the
  scenario. ``documents`` are created through the store as the game master
  does, their per-seat levels through ``documents.access.set_access``.
- ``combat`` is stored as given. Equal initiatives keep the fixture's order
  (``Combatant.tiebreak``).
"""

import contextlib
import copy
import hashlib
import json
from dataclasses import dataclass, field
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from taflor_protocol import PROTOCOL_VERSION, conformance_system_dir, validator

from taflor_server import bundled, fog, locks, plugin_messages, protocol, table_settings
from taflor_server.documents import access as document_access
from taflor_server.documents import fanout, schemas, store
from taflor_server.host import (
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    DataKeyPolicy,
    get_host,
)
from taflor_server.models import Combat, Combatant, Table, TableObject
from taflor_server.testing.fixtures import make_game, make_object, make_user

SCENARIO = validator("conformance/v3/scenario.json")
CLIENT_MESSAGE = validator("protocol/v3/client-message.json")

#: The fixture's roles and the host's.
ROLES = {"gm": ROLE_GM, "player": ROLE_PLAYER, "viewer": ROLE_VIEWER}

#: How much of a seat's inbox a failure shows: messages, characters each.
SHOWN = 12
LINE = 400

#: The system plugin of the scenarios' documents (``fixture.system``).
SYSTEM = "conformance"


def system_member():
    """The ``conformance`` system plugin as a member of a game's lock,
    installed for the instance from the protocol package's folder."""
    folder = conformance_system_dir()
    manifest = json.loads((folder / "table-plugin.json").read_text())
    return locks.Member(
        id=manifest["id"],
        version=manifest["version"],
        kind=manifest["kind"],
        manifest=manifest,
        scope=locks.SCOPE_INSTANCE,
        tier="content",
        sha256=hashlib.sha256(json.dumps(manifest).encode()).hexdigest(),
        folder=folder,
        base=f"/plugins/{manifest['id']}/{manifest['version']}/",
    )


class ScenarioError(Exception):
    """The scenario breaks the format (FORMAT.md): a bug of the scenario,
    not of the server."""


@dataclass(frozen=True)
class Closed:
    """The server closed the seat's socket, with ``code``."""

    code: int


@dataclass
class Seat:
    ref: str
    user: object
    connect: bool
    #: The ``?v=`` it connects with.
    protocol: int = PROTOCOL_VERSION
    socket: object = None
    accepted: bool = False
    closed: bool = False
    #: Whether it is at the table: accepted and still open once every seat
    #: connected (``to: all``).
    joined: bool = False
    #: What the seat got, in order: messages (dicts) and ``Closed``.
    inbox: list = field(default_factory=list)
    #: Where the next ``expect`` starts looking.
    cursor: int = 0

    @property
    def user_id(self):
        return self.user.pk if self.user.is_authenticated else None


# -- the matcher ---------------------------------------------------------------


_ABSENT = "@absent"


def match(pattern, value, refs, bound=None):
    """The bindings after matching ``value`` against the FORMAT.md
    ``pattern``, or ``None`` if it doesn't match. ``refs`` maps refs to
    their values (seats, fixture objects); ``bound`` are the values earlier
    steps bound with ``@=name``."""
    return _match(pattern, value, refs, dict(bound or {}))


def _match(pattern, value, refs, bound):
    if isinstance(pattern, str) and pattern.startswith("@"):
        return _special(pattern, value, refs, bound)
    if isinstance(pattern, dict):
        if pattern and all(key.startswith("@") for key in pattern):
            return _operators(pattern, value, refs, bound)
        if not isinstance(value, dict):
            return None
        for key, sub in pattern.items():
            if sub == _ABSENT:
                if key in value:
                    return None
                continue
            if key not in value:
                return None
            bound = _match(sub, value[key], refs, bound)
            if bound is None:
                return None
        return bound
    if isinstance(pattern, list):
        if not isinstance(value, list) or len(value) != len(pattern):
            return None
        for sub, item in zip(pattern, value, strict=True):
            bound = _match(sub, item, refs, bound)
            if bound is None:
                return None
        return bound
    return bound if _equal(pattern, value) else None


def _special(pattern, value, refs, bound):
    if pattern.startswith("@@"):
        return bound if value == pattern[1:] else None
    if pattern == "@*":
        return bound
    if pattern == _ABSENT:
        raise ScenarioError("@absent only stands as the value of an object key")
    if pattern.startswith("@="):
        name = pattern[2:]
        if name in refs:
            raise ScenarioError(_rebinding(name))
        if name in bound:
            return bound if _equal(bound[name], value) else None
        return {**bound, name: value}
    return bound if _equal(resolve(pattern[1:], refs, bound), value) else None


def _operators(pattern, value, refs, bound):
    if not isinstance(value, list):
        return None
    for operator, patterns in pattern.items():
        if not isinstance(patterns, list):
            raise ScenarioError(f"{operator} takes a list of patterns")
        if operator == "@contains":
            bound = _contains(patterns, value, refs, bound, used=frozenset())
        elif operator == "@excludes":
            hit = any(
                _match(sub, item, refs, bound) is not None
                for sub in patterns
                for item in value
            )
            bound = None if hit else bound
        else:
            raise ScenarioError(f"unknown array operator {operator}")
        if bound is None:
            return None
    return bound


def _contains(patterns, items, refs, bound, used):
    """A different item for every pattern, in any order (backtracking)."""
    if not patterns:
        return bound
    first, rest = patterns[0], patterns[1:]
    for index, item in enumerate(items):
        if index in used:
            continue
        after = _match(first, item, refs, bound)
        if after is not None:
            done = _contains(rest, items, refs, after, used | {index})
            if done is not None:
                return done
    return None


def _equal(expected, value):
    if isinstance(expected, bool) or isinstance(value, bool):
        return type(expected) is type(value) and expected == value
    if isinstance(expected, int | float) and isinstance(value, int | float):
        return expected == value
    return type(expected) is type(value) and expected == value


def _rebinding(name):
    return f"a binding must not reuse a seat or object ref: @={name}"


def check_bindings(pattern, refs):
    """Raise ``ScenarioError`` for an ``@=name`` in ``pattern`` whose name
    is a seat or fixture object ref (FORMAT.md, "Matcher")."""
    if isinstance(pattern, dict):
        for sub in pattern.values():
            check_bindings(sub, refs)
    elif isinstance(pattern, list):
        for sub in pattern:
            check_bindings(sub, refs)
    elif isinstance(pattern, str) and pattern.startswith("@=") and pattern[2:] in refs:
        raise ScenarioError(_rebinding(pattern[2:]))


def resolve(ref, refs, bound):
    """The value of ``@ref``: a bound value, a seat's user id or a fixture
    object's id."""
    if ref in bound:
        return bound[ref]
    if ref in refs:
        return refs[ref]
    raise ScenarioError(f"@{ref} is neither a fixture ref nor bound by an earlier step")


def substitute(message, refs, bound):
    """``message`` with its refs replaced by their values, for ``send``."""
    if isinstance(message, dict):
        return {key: substitute(value, refs, bound) for key, value in message.items()}
    if isinstance(message, list):
        return [substitute(value, refs, bound) for value in message]
    if isinstance(message, str) and message.startswith("@"):
        if message.startswith("@@"):
            return message[1:]
        if message[1:2] in ("=", "*") or message == _ABSENT:
            raise ScenarioError(f"{message} is a pattern, not a value to send")
        return resolve(message[1:], refs, bound)
    return message


# -- the runner ----------------------------------------------------------------


def run_scenario(sockets, scenario, name=None, seat=None):
    """Play ``scenario`` (a dict, FORMAT.md) on ``sockets`` (``TableSockets``).

    ``seat(table, user, role)`` gives a fixture seat its role at the table
    (``ROLE_GM``, ``ROLE_PLAYER`` or ``ROLE_VIEWER``); without it the host's
    own ``seat``, which the test host has."""
    Run(sockets, scenario, name, seat).play()


class Run:
    def __init__(self, sockets, scenario, name=None, seat=None):
        errors = [f"{e.json_path}: {e.message}" for e in SCENARIO.iter_errors(scenario)]
        if errors:
            raise ScenarioError("; ".join(errors))
        if scenario["protocol"] != PROTOCOL_VERSION:
            raise ScenarioError(f"protocol {scenario['protocol']} is not this server's")
        self.sockets = sockets
        self.seat_user = seat
        self.scenario = scenario
        self.name = name or f"{scenario['capability']}/{scenario['scenario']}"
        self.seats = {}
        self.refs = {}
        self.bound = {}
        self.nevers = []
        self.since_send = {}
        self.step = None

    # The fixture

    @staticmethod
    def messages_of(fixture):
        """``{type: MessageSpec}`` of the fixture's ``messages``."""
        found = {}
        for entry in fixture.get("messages", ()):
            owner, name = entry["type"].split(".")[1:]
            read = {"schema.json": json.dumps(entry["schema"]).encode()}.get
            spec = plugin_messages.spec_of(
                owner,
                {**entry, "name": name, "schema": "schema.json"},
                read,
            )
            if spec is None:
                raise ScenarioError(f"the message {entry['type']} can't be used")
            found[spec.type] = spec
        return found

    def play(self):
        host = get_host()
        if self.seat_user is None:
            self.seat_user = getattr(host, "seat", None)
            if self.seat_user is None:
                raise ScenarioError(
                    f"{type(host).__name__} has no seat(): pass run_scenario a seat function"
                )
        fixture = self.scenario["fixture"]
        policies = [DataKeyPolicy(**policy) for policy in fixture.get("policies", ())]
        messages = self.messages_of(fixture)
        with contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(host, "policies", lambda table: list(policies))
            )
            stack.enter_context(
                mock.patch.object(plugin_messages, "declared", lambda lock: messages)
            )
            stack.enter_context(
                mock.patch.object(
                    host,
                    "table_capabilities",
                    self.capabilities_of(host.table_capabilities, fixture),
                )
            )
            if "system" in fixture:
                stack.enter_context(
                    mock.patch.object(locks, "resolve", self.lock_of(locks.resolve))
                )
                stack.callback(schemas.forget)
            # Documents go out at once, not held back by a timer.
            stack.enter_context(mock.patch.object(fanout.coalescer, "interval", 0))
            self.build(host, fixture)
            self.connect()
            for number, step in enumerate(self.scenario["steps"], 1):
                self.step = number
                ((kind, body),) = step.items()
                getattr(self, f"step_{kind.replace('Close', '_close')}")(body)
            self.step = "end"
            self.settle()

    def capabilities_of(self, original, fixture):
        """``table_capabilities`` for the scenario: the fixture's, else the
        host's and ``docs`` with a ``system``. Other tables keep theirs."""
        given = fixture.get("table", {}).get("capabilities")

        def capabilities(table):
            if table.pk != self.table_pk:
                return original(table)
            if given is not None:
                return set(given)
            found = set(original(table))
            if "system" in fixture:
                found.add("docs")
            return found

        return capabilities

    @property
    def table_pk(self):
        table = getattr(self, "table", None)
        return table.pk if table is not None else None

    def lock_of(self, original):
        """``locks.resolve`` with the ``conformance`` system in the scenario
        game's lock, after the plugins it has anyway."""
        member = system_member()

        def resolve(game):
            lock = original(game)
            if getattr(game, "pk", None) != self.game.pk:
                return lock
            members = lock.members
            if members is None:
                members = [
                    locks.Member(
                        plugin.id, plugin.version, plugin.kind, plugin.manifest
                    )
                    for plugin in bundled.plugins()
                ]
            return locks.Lock(
                members=[*members, member], drops=lock.drops, game_pk=game.pk
            )

        return resolve

    def build(self, host, fixture):
        seats = fixture["seats"]
        anonymous = any(seat.get("anonymous") for seat in seats.values())
        if anonymous and any(seat["role"] == "denied" for seat in seats.values()):
            raise ScenarioError(
                "an anonymous viewer makes the game public: no denied seat"
            )
        table_spec = fixture.get("table", {})
        self.game = make_game(public_view=anonymous, system=fixture.get("system", ""))
        self.table = Table.objects.create(
            game=self.game, name=table_spec.get("name", "Conformance")
        )
        if "settings" in table_spec:
            cleaned = table_settings.clean_table_patch(
                self.table, {"settings": table_spec["settings"]}
            )
            table_settings.apply_table_patch(self.table, cleaned)
        for ref, spec in seats.items():
            if spec.get("anonymous"):
                user = AnonymousUser()
            else:
                user = make_user(f"conformance-{ref}")
                if spec["role"] in ROLES:
                    self.seat_user(self.table, user, ROLES[spec["role"]])
            seat = Seat(
                ref,
                user,
                spec.get("connect", True),
                spec.get("protocol", self.scenario["protocol"]),
            )
            self.seats[ref] = seat
            self.refs[ref] = seat.user_id
        self.objects = {}
        for spec in fixture.get("objects", ()):
            spec = dict(spec)
            ref = spec.pop("ref")
            if ref in self.refs:
                raise ScenarioError(f"the ref {ref} names a seat and an object")
            explored = spec.pop("explored", None)
            fields = {**protocol.CREATE_DEFAULTS.get(spec["kind"], {}), **spec}
            fields["controlled_by"] = [
                self.seat_of(who, "controlled_by")
                for who in fields.get("controlled_by", ())
            ]
            obj = make_object(self.table, **fields)
            if explored is not None:
                self.explore(obj, ref, explored)
            self.refs[ref] = str(obj.pk)
            self.objects[ref] = obj
        fog.refresh_fogged(self.table)
        self.build_documents(host, fixture.get("documents", ()))
        if "combat" in fixture:
            self.build_combat(fixture["combat"])

    def explore(self, obj, ref, explored):
        """Store the ``explored`` areas of the map ``obj`` as its fog."""
        if obj.layer != TableObject.LAYER_MAP:
            raise ScenarioError(f"{ref}: only a map-layer object has explored fog")
        mask = fog.Mask.for_box(obj.width, obj.height)
        if explored == "all":
            mask.bits = (1 << mask.cols * mask.rows) - 1
        else:
            for area in explored:
                point = (area["x"], area["y"])
                mask.reveal(obj, point, point, area["radius"])
        obj.fog_explored = mask.encode()
        obj.save(update_fields=["fog_explored"])

    def build_documents(self, host, specs):
        """The fixture's documents, created as the game master creates them.
        Per-seat levels go only to the table's members, as the store's own
        access message does (``documents.socket``)."""
        members = [member.user_id for member in host.members(self.table)]
        documents = {}
        for spec in specs:
            ref = spec["ref"]
            if ref in self.refs:
                raise ScenarioError(
                    f"the ref {ref} names a document and a seat or object"
                )
            fields = {}
            if "owner" in spec:
                fields["owner"] = self.seat_of(spec["owner"], f"{ref}.owner").pk
            if "default_access" in spec:
                fields["default_access"] = spec["default_access"]
            if "parent" in spec:
                parent = documents.get(spec["parent"][1:])
                if parent is None:
                    raise ScenarioError(
                        f"{ref}.parent: {spec['parent']} is no earlier document"
                    )
                fields["parent"] = parent.pk
            try:
                document = store.create(
                    self.game,
                    None,
                    ROLE_GM,
                    system=SYSTEM,
                    type=spec["type"],
                    subtype=spec["subtype"],
                    name=spec["name"],
                    data=spec.get("data", {}),
                    **fields,
                )
                if spec.get("access"):
                    users = {
                        self.seat_of(f"@{seat}", f"{ref}.access").pk: level
                        for seat, level in spec["access"].items()
                    }
                    document_access.set_access(
                        self.game,
                        None,
                        ROLE_GM,
                        document.pk,
                        members=members,
                        users=users,
                    )
            except protocol.ProtocolError as error:
                raise ScenarioError(f"document {ref}: {error}") from error
            documents[ref] = document
            self.refs[ref] = str(document.pk)

    def build_combat(self, spec):
        """The fixture's combat, stored as given."""
        combat = Combat.objects.create(
            table=self.table,
            round=spec.get("round", 1),
            started=spec.get("started", False),
        )
        tokens = {}
        count = len(spec["combatants"])
        for index, entry in enumerate(spec["combatants"]):
            token = self.object_of(entry["token"], "combat")
            if token.kind != TableObject.KIND_TOKEN:
                raise ScenarioError(f"combat: {entry['token']} is no token")
            tokens[token.pk] = Combatant.objects.create(
                combat=combat,
                token=token,
                initiative=entry.get("initiative"),
                # The earlier of two equal initiatives goes first.
                tiebreak=count - index,
            )
        if "active" in spec:
            active = tokens.get(self.object_of(spec["active"], "combat.active").pk)
            if active is None:
                raise ScenarioError("combat.active: the token is no combatant")
            combat.active = active
            combat.save(update_fields=["active"])

    def object_of(self, value, where):
        if not (isinstance(value, str) and value.startswith("@")):
            raise ScenarioError(f"{where} names objects as '@ref', not {value!r}")
        obj = self.objects.get(value[1:])
        if obj is None:
            raise ScenarioError(f"{where}: {value} is no fixture object")
        return obj

    def seat_of(self, value, where):
        if not (isinstance(value, str) and value.startswith("@")):
            raise ScenarioError(f"{where} names seats as '@ref', not {value!r}")
        seat = self.seats.get(value[1:])
        if seat is None or not seat.user.is_authenticated:
            raise ScenarioError(f"{where}: {value} is no seat with a user")
        return seat.user

    def connect(self):
        for seat in self.seats.values():
            if not seat.connect:
                continue
            socket = self.sockets.open(
                self.table, seat.user, query_string=f"v={seat.protocol}".encode()
            )
            socket.keep_presence = socket.keep_protocol = True
            seat.socket = socket
            socket._call(
                socket.consumer.websocket_connect, {"type": "websocket.connect"}
            )
            self.drain(seat)
        self.drain_all()
        for seat in self.seats.values():
            seat.joined = seat.accepted and not seat.closed
        self.since_send = {ref: 0 for ref in self.seats}

    def drain(self, seat):
        """Move what the seat's socket got into its inbox."""
        if seat.socket is None:
            return
        self.sockets.deliver()
        while seat.socket.output:
            output = seat.socket.output.popleft()
            if output["type"] == "websocket.accept":
                seat.accepted = True
            elif output["type"] == "websocket.close":
                seat.closed = True
                seat.inbox.append(Closed(output.get("code", 1000)))
            elif output["type"] == "websocket.send":
                seat.inbox.append(json.loads(output["text"]))

    def drain_all(self):
        for seat in self.seats.values():
            self.drain(seat)

    def recipients(self, to):
        if to == "all":
            return [seat for seat in self.seats.values() if seat.joined]
        refs = [to] if isinstance(to, str) else to
        unknown = [ref for ref in refs if ref not in self.seats]
        if unknown:
            raise ScenarioError(f"no seat {', '.join(unknown)}")
        return [self.seats[ref] for ref in refs]

    # The steps

    def step_send(self, body):
        seat = self.recipients(body["from"])[0]
        if seat.socket is None or not seat.accepted or seat.closed:
            self.fail(f"{seat.ref} has no open socket to send from")
        message = substitute(copy.deepcopy(body["message"]), self.refs, self.bound)
        errors = [
            f"{e.json_path}: {e.message}" for e in CLIENT_MESSAGE.iter_errors(message)
        ]
        if errors:
            raise ScenarioError(
                f"step {self.step}: the send is no client message: {errors}"
            )
        self.drain_all()
        self.since_send = {ref: len(seat.inbox) for ref, seat in self.seats.items()}
        seat.socket.send_json_to(message)

    def step_expect(self, body):
        check_bindings(body["message"], self.refs)
        self.drain_all()
        for seat in self.recipients(body["to"]):
            for index in range(seat.cursor, len(seat.inbox)):
                got = seat.inbox[index]
                if isinstance(got, Closed):
                    continue
                bound = match(body["message"], got, self.refs, self.bound)
                if bound is not None:
                    self.bound = bound
                    seat.cursor = index + 1
                    break
            else:
                self.fail(
                    f"{seat.ref} got no message matching {body['message']}",
                    seat,
                )

    def step_expect_close(self, body):
        self.drain_all()
        for seat in self.recipients(body["to"]):
            for index in range(seat.cursor, len(seat.inbox)):
                got = seat.inbox[index]
                if isinstance(got, Closed):
                    if got.code != body["code"]:
                        self.fail(
                            f"{seat.ref} was closed with {got.code}, not {body['code']}",
                            seat,
                        )
                    seat.cursor = index + 1
                    break
            else:
                self.fail(f"{seat.ref} was not closed (expected {body['code']})", seat)

    def step_never(self, body):
        check_bindings(body["message"], self.refs)
        # Its refs resolve with what is bound now, not with later steps' values.
        self.nevers.append((self.step, body, dict(self.since_send), dict(self.bound)))

    def settle(self):
        self.drain_all()
        for number, body, since, bound in self.nevers:
            self.step = number
            for seat in self.recipients(body["to"]):
                for got in seat.inbox[since.get(seat.ref, 0) :]:
                    if isinstance(got, Closed):
                        continue
                    if match(body["message"], got, self.refs, bound) is not None:
                        self.fail(f"{seat.ref} got {got}, which must never arrive")

    def fail(self, what, seat=None):
        lines = [f"{self.name}, step {self.step}: {what}"]
        if seat is not None:
            shown = seat.inbox[seat.cursor : seat.cursor + SHOWN]
            lines.append(
                f"{seat.ref}'s inbox after its last expect ({len(shown)} shown):"
            )
            lines += [f"  {str(got)[:LINE]}" for got in shown] or ["  (nothing)"]
        raise AssertionError("\n".join(lines))
