---
id: extending-dice
summary: "Dice beyond the declarative spec: a host's DiceSystem in Python with RollResult and its ext data, the roll log, the browser's dice.classify and dice.summary providers, and the diceSystems registry for pages without a server."
kind: how-to
since: 0.3.0
applies_to: pre-release
---

# Dice beyond the spec { #extending-dice }

A [system's](../glossary.md#system) dice spec covers dice terms, modifiers, keeping, exploding,
counting successes and classes by range ([Systems](systems.md#dice-spec)). A game whose rules need
more splits the work in two:

- On the server, a `DiceSystem` in Python, which a [host](../glossary.md#host) provides, draws
  every number and returns a `RollResult`. Its `ext` carries the system's own data to the browser.
- In the browser, a client plugin reads the results: `dice.classify` marks single dice, and
  `dice.summary` writes the line under the total.

The browser never decides a roll. It shows what the server rolled.

The example is a Powered-by-the-Apocalypse move: `2d6+1 Go aggro` rolls two six-sided dice plus
one, and the tray says "Go aggro: weak hit, at a cost". Both halves are in `docs/examples/`, and
Taflor's tests run them (`server/taflor_server/tests/test_docs_generated.py`,
`server/taflor_server/tests/js/test_docs_examples.mjs`). The declarative `pbta-system` plays the
same game without this code, except for the move's name in the summary line.

## On the server: a dice system { #dice-system }

The server never runs plugin code. A host that keeps its own rules, or rolls what the spec can't
say, returns a Python `DiceSystem` from `TableHost.dice_system(table)`, from its own code or from a
server extension ([Host interface](reference/host.md#dice)). Without one, `DefaultHost` rolls a
game by the dice spec of its system plugin, and without that the core rolls standard expressions
itself.

```python
--8<-- "systems/pbta_dice.py"
```

The protocol, in `taflor_server.host`:

| member | what |
|---|---|
| `id` | the system's id. It also keys its data in `RollResult.ext` |
| `spec` | the declarative spec the browser gets (`{}` when there is none) |
| `parse(expression)` | a plan of your own, or `ValueError` for input it can't roll |
| `evaluate(plan, context, rng)` | a `RollResult`. Draw with `rng` (`randint`, `random`), never with a generator of your own |
| `initiative(record, token)` | an `InitiativeSpec` (`expression`, `tiebreak`), or `None` to have the tracker ask for it |

The [dice log](../glossary.md#dice-log)'s roll field (since 0.12.0, where the host switches it
on) splits what a player types before it sends it: `2d6+1 Go aggro` reaches `parse` as `2d6+1`,
and "Go aggro" becomes the roll's label, which the tray and the dice log show as its header. So
this example's `move` stays empty for a typed roll. It still gets the move from a sheet that sends
it in the expression. The field can't check a roll against your own `DiceSystem`: it sends what
was typed, and your `ValueError` shows in the field as "this cannot be rolled".

`context` is the roll's context as the sender gave it, plus `context["taflor"] = {"actor",
"token"}`, which the server checked. Every other key comes from the player's browser, so check it:
a minimum a player sends is only the player's claim.

`RollResult` has `expression`, `dice` (each a `DieFace` with `sides`, `value`, `exploded` and
`rerolled`), `total` (`None` when a roll has no sum), `classes`, `detail`, `ext` and `summary`:

- `classes` classify the whole roll. The tray and the log mark `megacrit`, `crit`, `success` and
  `fail`, the first of them that matches in that order, and pass other names on.
- `detail` is the system's breakdown. `detail["modifier"]` shows in the roll's line.
- `ext` is the system's own data for its client plugin, a JSON object keyed by system ids, such
  as `{"pbta": {"move": "Go aggro"}}`. It may be at most 4,096 bytes encoded and 16 levels
  deep, and anything else is refused with `ValueError`. It goes with the roll in `dice.rolled` and
  into the roll log. Players get `ext` as `null` for a roll on a token hidden from them, because a
  system's data can tell whose roll it was. Rolls from older servers have no `ext`, so read it as
  `{}`.
- `summary` is the line under the total in every language you have, such as `{"en": "Weak hit",
  "de": "Teilerfolg"}`. `en` is required. It is `None` by default, so a host system shows no line
  unless it sets one or its client plugin's `dice.summary` gives one. The core collapses the
  whitespace and cuts each text to 200 characters, and anything else (no `en`, a blank text) is
  refused with `ValueError`. It goes with the roll and into the roll log, to every reader, and the
  browser shows it in the reader's language when `dice.summary` gives no line. A declarative spec
  sets it to its first matching class label. Since 0.11.

### The roll log { #roll-log }

The host keeps the log, if it wants one: `TableHost.roll_log(table)` returns it, or `None` for no
log. A host without a log of its own can return the core's, `api.rolls.record_log()`, as the
standalone server does.

The core gives every roll a `roll_id` and a server time `at`, and calls `RollLog.record(game,
table, user, actor, result, visibility, entry)` with the log entry: the fields of `dice.rolled`
that the dice log shows, as the game master gets them, `ext` included. Store `entry` as it is,
with `entry["ext"]`, the checked copy, and never the raw `result.ext`. `RollLog.history(game, user,
cursor, limit)` returns `{"records": [entry, ...], "cursor": <the next older page> or None}`,
newest first, and the core shapes each entry for its reader.

Rolls made outside the table, on a sheet or another page of the host, reach it through
`api.broadcast_roll(...)`, with `record=True` to log them like table rolls.

## In the browser: reading the results { #client }

A system's client plugin explains a result through two providers, exclusive slots of the
[hook](../glossary.md#hook) catalogue:

```js
--8<-- "plugins/pbta-moves/main.js"
```

- `dice.classify(die, roll)` returns the classes of one die, for its chip in the tray and the dice
  log. `die` and `roll` are frozen copies, and `roll.ext` is there. The roll's own classes come
  only from the server.
- `dice.summary(roll)` returns the line under the total on the tray's card and in the dice log, or
  `null`. It is asked when the roll is shown, so it can use the reader's language. It is plain
  text, never HTML, cut to 200 characters. When it returns `null` or throws, the roll's own
  `summary` shows, if it has one.

Both run for every roll shown, so keep them cheap and pure, without network or state. A provider
slot holds one provider: a second plugin that provides `dice.summary` fails to start and is rolled
back, with both plugins named.

A system whose classes carry labels needs no `dice.summary`: the first labelled class is that line.

## Rolling without a server { #dice-systems-registry }

The pages without a server, such as the development harness, the sandbox and the website's demo,
roll in the browser. A client plugin may register a system in the `diceSystems` registry, a def
with `parse`, `evaluate` and `initiative`. Without one, the page rolls by the dice spec with the
same interpreter as the server (`static/table/js/diceSpec.js`), with the plain spec of `standard`.
Both interpreters run the test vectors of `protocol/conformance/dice/v1.json`.

`parse(expression)` returns a plan or throws, `evaluate(plan, context, random)` returns a
`RollResult` of the server's shape, and `initiative(record)` an `InitiativeSpec` or `null`. Real
tables always roll on the server.

A page rolls with `standard:standard` unless its config names another entry. A host's sandbox does
that with `dice_system`, such as `"my-dice:pool"` for a system its plugin `my-dice` registers (since
1.7.0, [The sandbox](../integrating/preview-pages.md#offline-pages-sandbox)). Every roll of the page
then goes through that system: the bar's roll, the dice log's field and initiative. An id that no
plugin has registered yet rolls as `standard` until it does.
