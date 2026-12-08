# Conformance scenarios

A scenario describes one behaviour of the table protocol that every server and host has to show
(SPEC §13.2): a table set up with seats and objects, then messages sent and the messages each seat
must, or must never, receive. Runners play the scenarios against a server: in process against
`taflor_server`, over the network against any server started with `TABLE_CONFORMANCE=1`, and in
process against `OfflineSync`. The two in-process runners exist (see "Runners" below); the
network runner comes with 1.x (SPEC §14.5).

Files live in `conformance/v<PROTOCOL_VERSION>/<capability>/<scenario>.yaml` and validate against
the JSON Schema `https://taflor.org/schemas/conformance/v3/scenario.json`. A server claims a
capability only if it passes every scenario in that capability's folder.

## Example

```yaml
scenario: object-move            # = the file name
title: A player moves the token they control; others may not
capability: core                 # = the folder name
protocol: 3
spec: ["§5.3", "§6.7"]           # optional: what it checks
fixture:
  seats:
    gm: {role: gm}
    alice: {role: player}
    bob: {role: player}
  objects:
    - {ref: mira, kind: token, name: Mira, x: 100, y: 100, controlled_by: ["@alice"]}
steps:
  - send:
      from: alice
      message: {type: object.update, id: "@mira", patch: {x: 160, y: 120}}
  - expect:
      to: all
      message: {type: object.upserted, object: {id: "@mira", x: 160}}
  - send:
      from: bob
      message: {type: object.update, id: "@mira", patch: {x: 0, y: 0}}
  - expect:
      to: bob
      message: {type: error, code: "@*"}
  - never:
      to: all
      message: {type: object.upserted, object: {id: "@mira", x: 0}}
```

## Fixture

- `table` (optional): `name`, `capabilities` (default: the capabilities the server under test
  gives a table by default) and `settings`.
- `seats`: the users at the table by ref. `role` is `gm`, `player`, `viewer` or `denied`.
  `anonymous: true` (viewers only) gives a visitor without a user id. `protocol` is the `?v=` the
  seat connects with (default: the scenario's `protocol`). `connect: false` keeps the seat off
  the table; it is there for its user id only. The ref `all` is reserved.
- `policies`: data-key policies (SPEC §5.3) the table has, as a host or plugin would declare them.
  They replace every policy the host's providers declare: the table has exactly the scenario's
  policies and the core's (none when the fixture has no `policies`).
- `messages`: namespaced messages (SPEC §6.6) the game's plugins declare, each with its `type`
  (`x.<id>.<name>`), `mode`, `to`, `roles`, `rate` and the payload's JSON Schema inline as
  `schema`. They replace every message the game's plugins and extensions declare, and their
  `<id>` counts as enabled.
- `objects`: objects on the table before the first step, each with a `ref` and a `kind` (bare for a
  core kind, `<plugin>:<name>` for a plugin's, such as `dice:die`). Fields not given take the kind's
  defaults. `"@alice"` stands for the user id of seat `alice`.
- `explored` (on a map-layer object): what of the map's fog of war is explored. `all`, or a list of
  areas `{x, y, radius}` in world px: every sample of the map's mask whose centre lies within the
  radius of the point. Without it nothing is explored. The fog itself is the map's `data` as usual
  (`grid` and `fog.enabled`). Once every object is there, the objects in unexplored fog are in the
  fog (SPEC §6.7), and the runner explores nothing more: the fixture says what is explored.
- `system`: `conformance`, the game system of `conformance/system/` (below), which the documents
  belong to. A table of a game with it has the capability `docs` by default.
- `documents`: documents of the game (SPEC §5.5) before the first step, created as the game master
  creates them: `ref`, `type`, `subtype`, `name`, and optionally `data` (over the subtype's
  starting data), `owner` (a seat, `"@alice"`), `default_access` and `access` (levels 0 to 3: none,
  limited, observer, owner; `access` by seat ref, `{bob: 1}`, for seats at the table, not
  `denied` ones) and `parent` (an earlier document of the fixture, `"@rook"`, which the new one is
  embedded in and takes its access from). `data` is taken as given: refs in it stay strings. A
  document the store refuses is an error of the scenario. Needs `system`.
- `combat`: a running combat (capability `combat`): `combatants` in join order, each a `token`
  (`"@goblin"`, a fixture object of kind `token`) with an optional `initiative`, and optionally
  `round` (default 1), `started` (default false) and `active` (the token whose turn it is). Of two
  combatants with the same initiative the earlier one in the list goes first.

Before the first step every seat with `connect` true connects, in the order given. The messages it
receives from then on, `state` included, go into its inbox.

### The conformance system

`conformance/system/` is a system plugin (`table-plugin.json`, kind `system`, id `conformance`)
that exists for the scenarios' documents. Its types:

| type | subtype | data |
|---|---|---|
| `actor` | `character` | `health` `{value, max}` (starting data 10 of 10, mirrored to a token's health), `look` (shown to limited readers), `notes`. Players may create one |
| `actor` | `npc` | open |
| `item` | `gear` | open |
| `plugin-state` | `notes` | open |

It has standard dice. `taflor_protocol.conformance_system_dir()` and `conformanceSystemDir` of
`index.js` give its folder.

## Steps

Each step is an object with exactly one key.

| step | fields | meaning |
|---|---|---|
| `send` | `from`, `message` | the seat sends the message |
| `expect` | `to`, `message` | each seat in `to` receives a message that matches |
| `never` | `to`, `message` | no seat in `to` receives a matching message from the last `send` before this step to the end of the scenario (from connecting when there is none). Refs in the pattern resolve with the values bound before this step; a name only a later step binds is an error of the scenario |
| `expectClose` | `to`, `code` | the server closes each seat's socket with this close code |

`to` is a seat ref, a list of refs, or `all`: every seat at the table, that is every seat whose
socket is still open once all seats have connected. A seat the server closes while connecting (a
`denied` seat with 4403, a seat with another `protocol` with 4426) and a seat with
`connect: false` are not among them; name such a seat to check what it got.

**Ordering per recipient.** Every seat's inbox is read in order. An `expect` looks at the messages
after the one the seat's previous `expect` matched and takes the first that matches; messages it
skips over are fine. So two `expect`s for one seat must come in the order the seat receives the
messages, while the order between seats is free. A runner waits for a matching message up to its
timeout, then fails the step.

**Settling.** Before the scenario ends, the runner waits until no message has arrived for its
settle time, then checks every `never`.

## Matcher

A `message` in `expect` and `never` is a pattern:

- Objects match partially: every key in the pattern must match, other keys of the message are
  ignored.
- Arrays match element by element and must have the same length. For other checks use the
  operators below.
- Numbers match by value (`1` matches `1.0`). Booleans are not numbers: `true` doesn't match `1`,
  `false` doesn't match `0`. Other scalars must be equal.
- Strings starting with `@` are special:

| pattern | matches |
|---|---|
| `"@alice"` | the value the ref stands for: a seat's user id, a fixture object's id, or a bound value |
| `"@=name"` | any value, and binds it to `name` (the first match wins); later steps use `"@name"`. `name` must not be a seat or fixture object ref: that is an error of the scenario |
| `"@*"` | any value, the key must be present |
| `"@absent"` | the key must be missing (only as the value of an object key) |
| `"@@text"` | the literal string `@text` |

- An object whose keys all start with `@` is a set of array operators, all of which must hold:

| operator | matches an array that |
|---|---|
| `{"@contains": [p, …]}` | has, for every pattern `p`, a different element matching it, in any order |
| `{"@excludes": [p, …]}` | has no element matching any of the patterns |

Refs in `send` messages are replaced by their values before sending. A ref that is not defined by
the fixture or bound by an earlier step is an error of the scenario, and so is a binding that
reuses a seat or object ref (`"@=alice"` with a seat `alice`): the runners report both as
`ScenarioError` when the step comes up, before any message is matched. A name an earlier step bound
may be bound again; it then compares like `"@name"`.

## Schema checks

Frames that are no message at all are not scenarios: a text that is not JSON gets `json.invalid`,
JSON that is not an object `payload.invalid` (SPEC §6.3). The server's socket tests check them, and
the offline client never sees such a frame.

Every `send` message, with its refs replaced, MUST validate against
`protocol/v3/client-message.json`; the package's tests check that. Patterns are partial, so the
runner validates every message a seat actually receives against
`protocol/v3/server-message.json` instead.

## Runners

### In-process Python (`taflor_server`)

`taflor_server.testing.conformance.run_scenario(sockets, scenario, seat=None)` plays a scenario
against the real `TableConsumer` through the in-thread sockets of `taflor_server.testing.sockets`,
on the host `TABLE_HOST` names. `seat(table, user, role)` gives a seat its role; without it the
runner takes the host's own `seat`, which the test host (`FakeHost`) has. Two test modules run
every scenario of `taflor_protocol.scenarios()` as one test of the server suite each, named after
it (`test_core__object_move`), so a failing scenario fails the suite:

- `taflor_server/tests/test_conformance.py` on the test host (`FakeHost`),
- `taflor_server/standalone/tests/test_conformance.py` on the standalone host (`StandaloneHost`),
  where a seat is a membership of the table's game.

```
cd server && uv run python manage.py test taflor_server.tests.test_conformance \
    taflor_server.standalone.tests.test_conformance
```

- The sockets deliver every broadcast before a step reads an inbox, so the runner has no
  timeouts, and settling means delivering what is queued.
- Every `send` is checked against `client-message.json` (a send that fails is a bug of the
  scenario, `ScenarioError`), every message a seat gets against `server-message.json`.
- `policies` (Fixture) replace the host's data-key policies (`TableHost.policies`).
- `messages` (Fixture) replace the declared messages (`plugin_messages.declared`).
- A table without `capabilities` has the host's (`TableHost.table_capabilities`), and `docs` with
  a `system`.
- A `denied` seat is a user without a seat at a game that isn't public. An `anonymous` viewer
  makes the game public, so a scenario can't have both.
- A fixture object takes the server's create defaults for its kind (`protocol.CREATE_DEFAULTS`),
  then the fields given. A map's `explored` areas become its stored mask, and then
  `fog.refresh_fogged` puts what lies in unexplored fog into it.
- `system` puts the conformance system into the game's lock, installed for the instance, for the
  length of the scenario. Documents are created through the document store, their per-seat
  levels set with `documents.access.set_access`. Their changes go out at once, not every 250 ms.
- A `combat` is stored as given.
- A failure names the scenario, the step and the seat, and shows the seat's inbox after its last
  `expect`.
- Scenarios a host doesn't pass yet go into `KNOWN_FAILURES` in its test module, with a
  reason. They run as expected failures, so one that starts passing fails the suite until it is
  taken off the list.

### In-process JS (`OfflineSync`)

`conformance.js` of this package (`@taflor/protocol/conformance.js`, Node) is the JavaScript
runner: `loadScenarios()`, `runScenario(scenario, target, options)` with the matcher above, and
the validators `clientMessageValidator()` and `serverMessageValidator()`. A target is the
authority under test behind four methods (the module's doc): `users(seats)`, `open(fixture,
{deliver, close})`, `send(seat, message)` and optionally `shut()`. A network target or a
P2P authority can implement the same four.

`server/taflor_server/tests/js/test_conformance_offline.mjs` plays every scenario against
`OfflineSync`, the client's in-memory authority, as one node test each in the client unit of
`scripts/check.sh` (it needs this package's node packages, `npm ci` in protocol/):

```
cd protocol && npm ci && cd ../server/taflor_server/tests && node --test js/test_conformance_offline.mjs
```

- `OfflineSync` is one user's table: every seat gets its own, with its `me`, over one shared table
  (objects, fog, settings, showcase and combat), and a change reaches every seat shaped for it, as
  the server's broadcasts do. Wire messages become the `Sync` calls a `SyncClient` would make. A
  message `OfflineSync` has no call for gets `type.unknown`. What the server sends to everyone but
  the sender (previews, pings, cursors, view pulls) goes through `OfflineSync._share`, which the
  target delivers to the other seats by role. A `combat` reaches every seat as that seat's own
  snapshot. The seats connect one after another: each `state` lists the seats so far in its
  `presence`, and the seats already there get the new list, as on a server.
- A map's `explored` areas become the explored fog it comes with (`fog`), and every seat's
  `state` waits until it is read. So do the steps, as on a server. A `combat` is the combat seed, with equal initiatives in the
  fixture's order. `OfflineSync` has no data-key policies and no document store, so a scenario
  with `policies`, `system` or `documents` fails there unless it is in `SERVER_ONLY` or its
  capability is one `OfflineSync` doesn't offer. The fixture's `messages` go to `OfflineSync`,
  each payload checked against its schema with ajv, as a page checks its plugins' schemas.
- Messages arrive asynchronously, so an `expect` waits up to its timeout (2 s), and settling waits
  until no message has arrived for 50 ms.
- Sends are checked against `client-message.json` (a failing send is a `ScenarioError`), received
  messages against `server-message.json`. `SHAPE_GAPS` in the test lists the required fields
  `OfflineSync` doesn't send yet (none at the moment). Any other divergence fails the scenario,
  and a listed gap that no scenario meets any more fails the test run, so the list can't go stale.
- `SERVER_ONLY` in the test lists the scenarios that can't run offline, with the reason, and they
  are skipped: `core/gm-only-key` (no data-key policies offline), `core/protocol-mismatch` (no
  `?v=` handshake, no socket to close), `core/unset-frames` (no users' preferences offline, so
  nothing says who chose no token frame), `players/controlled-by-members` (no user without a
  seat offline) and `presence/ping-pong` (the keepalive belongs to the socket, and there is none
  offline). The list must name scenarios that exist. The scenarios of a capability `OfflineSync`
  doesn't offer (`OFFLINE_CAPABILITIES`: not `docs`) are skipped as well. `dice/roll` runs offline:
  `OfflineSync.roll` rolls `NdS±M` like the core without a dice system.
- A scenario passes in every runner whose target claims its capability, and a `SERVER_ONLY`
  entry counts as not claimed. `OFFLINE_GAPS` in the test lists the scenarios `OfflineSync` or the
  target fails although they claim the capability, with what goes wrong: bugs to fix. They still
  run and must fail with a `ConformanceFailure`, so a fixed one fails its test until it leaves the
  list, and a crash of the target doesn't count. The list is empty, and 1.0 needs it so.
- `protocol/tests/conformance.test.js` checks the runner itself against a scripted target.

Consumer tests that predate the runner and play the same steps may stay when they check more
than the scenario (what the table saved, for example): `TableSettingsScenarioTests`
(`core/table-settings`) and `test_hidden_object_is_unknown_to_players` (`core/hidden-unknown`).
The same holds for the tests the scenarios of `core`, `players`, `fog`, `gminfo` and `paths` were
ported from (`test_consumer_scenarios`, `test_permissions`, `test_fog_players`, `test_gminfo` and
`test_paths`): they also check the database, the throttles and the exact messages.
