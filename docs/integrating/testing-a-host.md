---
id: testing-a-host
summary: Testing a host's class, providers and table behaviour with taflor_server.testing, socket tests without an event loop, FakeHost for code that needs no host, and the protocol conformance suite.
kind: how-to
since: 0.6.0
applies_to: pre-release
---

# Testing a host { #testing-a-host }

A host's tests check what Taflor can't check for it: that `role_for` gives the right people the
right role, that its providers resolve its records, and that a change on the table reaches the
host's records and back. `taflor_server.testing` has the helpers for that. The characters app's
tests in `server/taflor_server/standalone/characters/tests/` use all of them and are the worked
example of this page.

## Fixtures { #fixtures }

`taflor_server.testing.fixtures` creates Taflor's records without going through the table:

| helper | creates |
|---|---|
| `make_user(username, **fields)` | a user |
| `make_game(key=None, **fields)` | a game |
| `make_object(table, **fields)` | an object on a table, such as `kind="token"` with a `source` |
| `make_table(seats, objects, game=..., host=...)` | a game, a table, the users of `seats` and the objects, with the seats given to a `FakeHost` |

A host with its own membership models creates the game and its members its own way, then a table
with `Table.objects.create(game=game, name=...)` and objects with `make_object`.

## Tests against your host { #host }

Run the tests with your host class, so they ask the real `role_for` and the real providers:

```python
from django.test import TestCase, override_settings

from taflor_server.testing.fixtures import make_object
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until


@override_settings(TABLE_HOST="campaigns.table_host.CampaignHost")
class TokenSyncTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.campaign = make_campaign(gm=self.gm, players=[self.player])
        self.table = Table.objects.create(game=self.campaign.game, name="Cellar")
        self.hero = make_character(self.campaign, owner=self.player, health=10)
        self.token = make_object(self.table, kind="token", source=self.hero.ref)

    def test_the_gm_changes_health_on_the_table(self):
        gm = self.join(self.gm)
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.token.pk),
                "patch": {"data": {"health": {"value": 6, "max": 10}}},
            }
        )
        receive_until(gm, lambda message: message["type"] == "object.upserted")
        self.hero.refresh_from_db()
        self.assertEqual(self.hero.health, 6)
```

`make_campaign` and `make_character` stand for the host's own factories.

## Socket tests { #sockets }

`TableSocketTestMixin` gives a `TestCase` real table sockets without an event loop:

- `self.join(user)` opens a socket for the user on `self.table` (or the table you pass), connects
  it and reads its `state` message.
- `socket.send_json_to(message)` sends a message as the client would. `socket.receive_json_from()`
  reads the next one, and `receive_until(socket, predicate)` reads until a message matches.
- What one socket's message broadcasts reaches the other sockets in order before a test reads them.
- At the end of each test the mixin checks that every message the sockets got matched the
  protocol's schema, so a host whose `extend_object` breaks the message shape fails here.

The sockets share the test's database transaction, so `setUpTestData` and a plain `TestCase` work.
Routing, the origin check and real concurrency need Channels' `WebsocketCommunicator` on a
`TransactionTestCase` instead.

## What to test { #what }

- `role_for` for a game master, a player, a viewer, a member of another game and an anonymous
  visitor. A denied visitor must get nothing of the table ([A denied visitor's
  page](../extending/reference/host.md#denied-page)).
- Each provider: `resolve` of an existing, a deleted and a foreign record, and the picker's entries
  for a game master and a player.
- Changes in both directions: a token change through `apply_token_patch`, and a change of the
  host's record through `api.sync_source` reaching an open socket.
- What players must not see: a hidden key of a data-key policy, `meta` that only the game master
  gets.

## FakeHost { #fakehost }

`taflor_server.testing.fakehost.FakeHost` is a host without any game models. Seats, capabilities
and a token source provider (`FakeProvider`) live in memory. Use it for server extensions and
other code that runs inside Taflor and needs some host, not yours:

```python
@override_settings(TABLE_HOST="taflor_server.testing.fakehost.FakeHost")
class ClockTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        fixture = make_table(seats={"gm": "gm", "ann": "player"})
        self.table, self.gm = fixture.table, fixture.users["gm"]
```

`FakeHost.calls` counts the host calls, so a test can check that moving a token never asks the
host.

## The conformance suite { #conformance }

The protocol's conformance scenarios in `protocol/conformance/` describe how any Taflor server
answers the table client. Taflor's own tests run them against `FakeHost` and `StandaloneHost`
with `taflor_server.testing.conformance.run_scenario`. Most of what they check is the core, which
is the same in every host, but roles, capabilities and policies come from the host. To run them
against your host, give `run_scenario` a `seat` function that seats a user the way your host does,
as `taflor_server/standalone/tests/test_conformance.py` does with a membership:

```python
def seat(table, user, role):
    Membership.objects.create(game=table.game, user=user, role=role)

run_scenario(self.sockets, scenario, seat=seat)
```

A host that changes the message shape through `extend_object` is also covered by the schema
check of the socket tests above.

## The test runner { #runner }

Taflor's test runner, `taflor_server.testing.runner.TaflorTestRunner`, clones every test database
from one migrated template, which makes repeated runs faster. A host may set it as its
`TEST_RUNNER`. It needs PostgreSQL, as Taflor does.
