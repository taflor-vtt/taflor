"""Tables for tests without game models (SPEC §13.3).

``make_table(seats={"gm": "gm", "ann": "player"}, objects=[{"kind": "token"}])``
creates a game, a table, the users named in ``seats`` (or takes ``User``
objects), seats them on the host (a ``FakeHost``) and creates the objects.
"""

import itertools
from dataclasses import dataclass, field

from django.contrib.auth import get_user_model

from taflor_server.host import SourceRef, get_host
from taflor_server.models import Game, Table, TableObject

_numbers = itertools.count(1)


@dataclass
class TableFixture:
    game: Game
    table: Table
    #: ``{username: User}`` of the seated users.
    users: dict = field(default_factory=dict)
    objects: list = field(default_factory=list)

    def __getitem__(self, username):
        return self.users[username]


def make_user(username, **fields):
    """The user ``username``, created (without a usable password) if missing."""
    User = get_user_model()
    user = User.objects.filter(username=username).first()
    if user is None:
        user = User(username=username, **fields)
        user.set_unusable_password()
        user.save()
    return user


def make_game(key=None, **fields):
    number = next(_numbers)
    fields.setdefault("name", f"Game {number}")
    return Game.objects.create(key=key or f"game-{number}", **fields)


def make_object(table, **fields):
    """A ``TableObject`` on ``table``. ``controlled_by`` takes users,
    ``source`` a ``SourceRef`` or its dict."""
    controlled_by = fields.pop("controlled_by", ())
    source = fields.pop("source", None)
    if isinstance(source, SourceRef):
        source = source.as_dict()
    fields.setdefault("kind", TableObject.KIND_IMAGE)
    if fields["kind"] == TableObject.KIND_TOKEN:
        fields.setdefault("layer", TableObject.LAYER_TOKENS)
    obj = TableObject.objects.create(table=table, source=source, **fields)
    if controlled_by:
        obj.controlled_by.set(controlled_by)
    return obj


def make_table(seats=None, objects=(), *, game=None, host=None, **table_fields):
    """A table with seated users and objects; see the module docstring.

    ``seats`` maps usernames (or users) to roles. Objects are dicts of
    ``make_object`` fields; ``controlled_by`` may name seated users by
    username. ``host`` defaults to ``get_host()``; seats need a host with
    ``seat()`` (``FakeHost``).
    """
    game = game or make_game()
    table_fields.setdefault("name", "Table")
    table = Table.objects.create(game=game, **table_fields)
    host = host or get_host()
    users = {}
    for who, role in (seats or {}).items():
        user = make_user(who) if isinstance(who, str) else who
        users[user.get_username()] = user
        host.seat(table, user, role)
    created = []
    for spec in objects:
        spec = dict(spec)
        spec["controlled_by"] = [
            users[who] if isinstance(who, str) else who
            for who in spec.get("controlled_by", ())
        ]
        created.append(make_object(table, **spec))
    return TableFixture(game=game, table=table, users=users, objects=created)
