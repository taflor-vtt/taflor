---
id: integrating-dice
summary: A host's dice system. Extending the declarative dice of the standard system, as the standalone server does, or writing a system of its own, D20System. Parse, evaluate with the core's rng, the classes the tray marks, and initiative after the token source's provider.
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# A dice system { #dice }

`dice_system(table)` returns the game's dice rules. Without one, the core rolls standard
expressions itself: `NdS` and `NdS±M`, summed, with no classes. With one, the system rolls every
roll of the table, the dice tray's included, so it has to take what the tray sends.
`DefaultHost.dice_system` gives the dice of the game's system plugin, and a host overrides it to
change them. There are two ways to do that. The standalone server takes the declarative dice of
the `standard` system and adds two rules. A host with rules of its own writes a whole system, such
as `D20System` further down.

## The standalone server's dice { #standalone }

A game without a system, or with `standard`, rolls by the declarative spec of the bundled
`standard` plugin, so the tray takes `4d6kh3`, `2d6!` and `6d10>=8` like any spec system. The
characters app subclasses `api.SpecSystem` ([Declarative
dice](../extending/reference/server-api.md#spec-dice)) and adds two rules:

```python
--8<-- "dice.py:system"
```

- A single d20 that shows 20 is marked as a critical in the dice tray and the dice log, one that
  shows 1 as a failure. That holds in games where a low roll is good (roll-under) too. A d20 that
  explodes or counts successes gets no mark, since its total is no longer the face.
- The combat tracker's *Roll initiative* rolls 1d20 for a token without an initiative of its own,
  where the `standard` spec asks for the value. A game that rolls real dice still enters
  initiative by hand.

`CharactersHost.dice_system` returns these dice for both games and the plugin's dice for a game of
any other system. Because they are a `SpecSystem`, the roll field checks a roll in the browser
before it is sent (`notation` `spec` in the page config), which a system of its own can't offer.

## A system of your own { #system }

A system that isn't a spec implements the `DiceSystem` protocol itself. The example rolls the same
standard expressions as the core and adds the same two rules as the standalone server. It lives in
`docs/examples/hosts/d20_dice.py`, and the docs' tests roll it:

```python
--8<-- "hosts/d20_dice.py:system"
```

The host hands out one instance for every table:

```python
--8<-- "hosts/d20_dice.py:host"
```

`parse(expression)` returns a plan of the system's own type, here `Plan`. `ValueError` means the
system can't roll it, and the roller gets an error. The regular expression takes exactly what the
core's standard rolls take: an optional count of up to 100 dice (`d20` is one die), `d`, `D`, `w`
or `W`, 2 to 9999 sides, an optional `+M` or `-M` of up to four digits, and spaces anywhere. A
second term, `2d6+1d4`, is refused as the core refuses it.

`evaluate(plan, context, rng)` draws only with `rng`. `context` holds what the roll's sender put
in it and, under `taflor`, the actor and token the server checked. Everything but `taflor` comes
from the player's browser, so this system reads nothing from it. The core passes Python's `random`
module, a sheet may pass a `random.SystemRandom()`, and a test a seeded `random.Random`, so the
test knows the faces. The result's `classes` describe the whole roll. The tray and the log mark
`megacrit`, `crit`, `success` and `fail` already, which is why this system needs no client plugin
and sends no `ext`. `detail["modifier"]` shows in the roll's line.

## Initiative { #initiative }

The core asks two parties how a token rolls initiative, in this order:

1. the token source's provider, through `initiative(table, ref)`, which fills in the record's
   `initiative` ([Token sources](token-sources.md#initiative))
2. the dice system, through `initiative(record, token)`, which sees that record and decides.

Both systems on this page keep a character's spec, 1d20 plus the bonus, and give every other token
a plain 1d20, such as a foe drawn as a plain token. A system that returns `None` leaves it to the
record, and a token with neither gets its initiative entered by hand. Before the core rolls, it
checks the host's `manual_rolls`: in a game that rolls initiative with real dice, it rolls
nothing.

## More { #more }

[Dice beyond the spec](../extending/dice.md) covers what this page leaves out: the `ext` data a
system sends to its own client plugin, the browser's half, and a Powered by the Apocalypse system as
a second example. The [dice reference](../extending/reference/host.md#dice) has the contract of each member.
