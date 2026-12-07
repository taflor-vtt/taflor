---
id: systems
summary: Dice systems in Taflor 0.3.0 - the server's DiceSystem and RollResult (with ext), the roll log, the browser's diceSystems registry, and the dice.classify and dice.summary providers of a system's client plugin.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Systems and dice { #systems }

A system is a game's rules: entity schemas, sheets, dice and initiative. Full system plugins (kind
`system`, with entity schemas, sheets in frames and a declarative dice spec) arrive with milestone
M3. Since 0.3.0 Taflor has the dice half, on both sides:

- **On the server**, a `DiceSystem` that the host provides draws every number that matters and
  returns a `RollResult`. Its `ext` carries the system's own data to the browser.
- **In the browser**, a system's client plugin reads the results: `dice.classify` marks single
  dice, `dice.summary` writes one line under the total. The `diceSystems` registry rolls for pages
  without a server.

The running example is a Powered-by-the-Apocalypse system: `2d6+1 Go aggro` rolls two six-sided
dice plus one, and the tray says "Go aggro: weak hit, at a cost". Both halves are in
`docs/examples/` and are run by tests (`server/taflor_server/tests/test_docs_generated.py`,
`server/taflor_server/tests/js/test_docs_examples.mjs`).

## On the server: a dice system { #dice-system }

The server never runs plugin code. A system plugin's manifest may describe its dice as data
(`dice`, SPEC §8.5), and `DefaultHost.dice_system` rolls a game by that spec when `Game.system` is
the id of a plugin of kind `system` in the game's lock. The bundled `standard` is such a plugin,
with the plain spec. Anything the spec can't say is Python that the **host** provides
(`TableHost.dice_system(table)`, see [Host interface](../reference/host.md#dice)), from its own
code or from a server extension. Without either, the core rolls standard expressions itself:
`NdS` and `NdS±M`, summed, nothing explodes, no classes.

```python
--8<-- "systems/pbta_dice.py"
```

The protocol, in `taflor_server.host`:

| member | what |
|---|---|
| `id` | the system's id; it also keys its data in `RollResult.ext` |
| `spec` | the declarative spec the client gets (`{}` when there is none) |
| `parse(expression)` | a plan of your own; `ValueError` for input it can't roll |
| `evaluate(plan, context, rng)` | a `RollResult`; draw with `rng` (`randint`, `random`), never with your own generator |
| `initiative(record, token)` | an `InitiativeSpec` (`expression`, `tiebreak`), or `None`: the tracker asks for it by hand |

`RollResult` has `expression`, `dice` (each `DieFace`: `sides`, `value`, `exploded`, `rerolled`),
`total` (`None` when a roll has no sum), `classes`, `detail` and `ext`:

- **`classes`** classify the whole roll. The tray and the log mark `megacrit`, `crit`, `success`
  and `fail`, the first one that matches in that order; other names are kept and passed on.
- **`detail`** is the system's breakdown; `detail["modifier"]` shows in the roll's line.
- **`ext`** is the system's own data for its client plugin, a JSON object keyed by system ids:
  `{"pbta": {"move": "Go aggro"}}`. At most 4096 bytes encoded and 16 levels deep; anything else
  is refused with `ValueError`. It goes with the roll in `dice.rolled` and in the roll log.
  Players get `ext` as `null` for a roll on a token hidden from them, because a system's data can
  tell whose roll it was. Rolls from older servers have no `ext`; read it as `{}`.

### The roll log { #roll-log }

The host keeps the log, if it wants one (`TableHost.roll_log(table)`, `None` for no log). A host
without a log of its own can return the core's, `api.rolls.record_log()`, as the standalone hosts
do. The core
gives every roll a `roll_id` and a server time `at`, and calls `RollLog.record(game, table, user,
actor, result, visibility, entry)` with the log entry: the fields of `dice.rolled` the dice log
shows, as the GM gets them, `ext` included. **Store `entry` as given**, including `entry["ext"]`
(the checked copy), never the raw `result.ext`. `RollLog.history(game, user, cursor, limit)`
returns `{"records": [entry, ...], "cursor": <the next older page> or None}`, newest first; the
core shapes each entry for its reader.

Rolls made outside the table (a sheet, another page of the host) reach it through
`api.broadcast_roll(...)`, with `record=True` to log them like table rolls.

## In the browser: reading the results { #client }

The browser never decides a roll; it shows the server's. A system's client plugin explains a
result through two providers, exclusive slots of the hook catalogue:

```js
--8<-- "plugins/pbta-moves/main.js"
```

- **`dice.classify(die, roll) → string[]`** gives the classes of one die for its chip in the tray
  and the dice log. `die` and `roll` are frozen copies; `roll.ext` is there. The roll's own
  classes come only from `RollResult.classes` on the server.
- **`dice.summary(roll) → string | null`** gives one line under the total on the tray's card and
  in the dice log. It is asked when the roll is shown, so it is in the reader's language. It is
  plain text, never HTML, cut to 200 characters; a provider that throws shows nothing.

Both run for every shown roll, so keep them cheap and pure: no network, no state.

A provider slot holds one provider. A second plugin that provides `dice.summary` fails to
activate and is rolled back, with both plugins named.

## Rolling without a server { #dice-systems-registry }

The pages without a server (the dev harness, the sandbox, the website's demo) roll in the
browser. A code plugin may register a system in the `diceSystems` registry: a def with `parse`,
`evaluate` and `initiative`. Without one, the page rolls by the declarative spec with the same
interpreter as the server (`static/table/js/diceSpec.js`), with the plain spec of `standard`.
Both interpreters run the vectors of `protocol/conformance/dice/v1.json`.

`parse(expression)` returns a plan or throws, `evaluate(plan, context, random)` returns a
`RollResult` (same shape as the server's), `initiative(record)` an `InitiativeSpec` or `null`.
Real tables always roll on the server.
