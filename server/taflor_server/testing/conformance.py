"""The in-process conformance runner (SPEC §13.2, ``protocol/conformance/FORMAT.md``).

``run_scenario(sockets, scenario)`` builds the scenario's fixture on the
test host (``FakeHost``), connects its seats through ``TableSockets`` and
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

- A table without ``capabilities`` gets the host's defaults
  (``FakeHost.table_capabilities``).
- ``policies`` replace the policies of the host's token source provider for
  the test (FORMAT.md, Fixture).
- ``denied`` seats are users without a seat at a game that is not public.
  An ``anonymous`` viewer makes the game public, so a scenario can't have
  both.
- A fixture object takes ``protocol.CREATE_DEFAULTS`` for its kind, then the
  fields given; ``controlled_by`` names seats.
"""

import copy
import json
from dataclasses import dataclass, field
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from taflor_protocol import PROTOCOL_VERSION, validator

from taflor_server import protocol, table_settings
from taflor_server.host import (
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    DataKeyPolicy,
    get_host,
)
from taflor_server.models import Table
from taflor_server.testing.fixtures import make_game, make_object, make_user

SCENARIO = validator("conformance/v3/scenario.json")
CLIENT_MESSAGE = validator("protocol/v3/client-message.json")

#: The fixture's roles and the host's.
ROLES = {"gm": ROLE_GM, "player": ROLE_PLAYER, "viewer": ROLE_VIEWER}

#: How much of a seat's inbox a failure shows: messages, characters each.
SHOWN = 12
LINE = 400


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


def run_scenario(sockets, scenario, name=None):
    """Play ``scenario`` (a dict, FORMAT.md) on ``sockets`` (``TableSockets``)."""
    Run(sockets, scenario, name).play()


class Run:
    def __init__(self, sockets, scenario, name=None):
        errors = [f"{e.json_path}: {e.message}" for e in SCENARIO.iter_errors(scenario)]
        if errors:
            raise ScenarioError("; ".join(errors))
        if scenario["protocol"] != PROTOCOL_VERSION:
            raise ScenarioError(f"protocol {scenario['protocol']} is not this server's")
        self.sockets = sockets
        self.scenario = scenario
        self.name = name or f"{scenario['capability']}/{scenario['scenario']}"
        self.seats = {}
        self.refs = {}
        self.bound = {}
        self.nevers = []
        self.since_send = {}
        self.step = None

    # The fixture

    def play(self):
        host = get_host()
        fixture = self.scenario["fixture"]
        policies = [DataKeyPolicy(**policy) for policy in fixture.get("policies", ())]
        with mock.patch.object(host.provider, "policies", lambda: list(policies)):
            self.build(host, fixture)
            self.connect()
            for number, step in enumerate(self.scenario["steps"], 1):
                self.step = number
                ((kind, body),) = step.items()
                getattr(self, f"step_{kind.replace('Close', '_close')}")(body)
            self.step = "end"
            self.settle()

    def build(self, host, fixture):
        seats = fixture["seats"]
        anonymous = any(seat.get("anonymous") for seat in seats.values())
        if anonymous and any(seat["role"] == "denied" for seat in seats.values()):
            raise ScenarioError(
                "an anonymous viewer makes the game public: no denied seat"
            )
        table_spec = fixture.get("table", {})
        game = make_game(public_view=anonymous)
        self.table = Table.objects.create(
            game=game, name=table_spec.get("name", "Conformance")
        )
        if "settings" in table_spec:
            cleaned = table_settings.clean_table_patch(
                self.table, {"settings": table_spec["settings"]}
            )
            table_settings.apply_table_patch(self.table, cleaned)
        if "capabilities" in table_spec:
            host.capabilities[self.table.pk] = set(table_spec["capabilities"])
        for ref, spec in seats.items():
            if spec.get("anonymous"):
                user = AnonymousUser()
            else:
                user = make_user(f"conformance-{ref}")
                if spec["role"] in ROLES:
                    host.seat(self.table, user, ROLES[spec["role"]])
            seat = Seat(
                ref,
                user,
                spec.get("connect", True),
                spec.get("protocol", self.scenario["protocol"]),
            )
            self.seats[ref] = seat
            self.refs[ref] = seat.user_id
        for spec in fixture.get("objects", ()):
            spec = dict(spec)
            ref = spec.pop("ref")
            if ref in self.refs:
                raise ScenarioError(f"the ref {ref} names a seat and an object")
            fields = {**protocol.CREATE_DEFAULTS.get(spec["kind"], {}), **spec}
            fields["controlled_by"] = [
                self.seat_of(who, "controlled_by")
                for who in fields.get("controlled_by", ())
            ]
            obj = make_object(self.table, **fields)
            self.refs[ref] = str(obj.pk)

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
