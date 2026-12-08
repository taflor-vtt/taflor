---
id: integrating-dice
summary: The dice system of the walkthrough, D20System. What a host's dice system takes over, parse, evaluate with the core's rng, the classes the tray marks, and initiative after the token source's provider.
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# A dice system { #dice }

`dice_system(table)` returns the game's dice rules. Without one, the core rolls standard
expressions itself: `NdS` and `NdS±M`, summed, with no classes. With one, the system rolls every
roll of the table, the dice tray's included, so it has to take what the tray sends. The characters
app's `D20System` rolls the same standard expressions as the core and adds two rules, to show what
a system can add without a client plugin.

## What standalone games notice { #changes }

The characters host is the standalone default, so every standalone game without a system, or
with `standard`, rolls with this system. A game of another system plugin rolls by that plugin's
declarative dice (`super().dice_system(table)`). Two things differ from the core's own dice:

- A single d20 that shows 20 is marked as a critical in the dice tray and the dice log, one that
  shows 1 as a failure. That holds in games where a low roll is good (roll-under) too.
- The combat tracker's *Roll initiative* rolls 1d20 for a token without an initiative of its own,
  where the core asks for the value. A game that rolls real dice still enters initiative by hand.

## The system { #system }

```python
--8<-- "dice.py:system"
```

`CharactersHost.dice_system` returns the one instance, `DICE`, and the sheet's rolls go through it
too, so a roll from the sheet and one from the tray follow the same rules.

`parse(expression)` returns a plan of the system's own type, here `Plan`. `ValueError` means the
system can't roll it, and the roller gets an error. The regular expression takes exactly what the
core's standard rolls take: an optional count of up to 100 dice (`d20` is one die), `d`, `D`, `w`
or `W`, 2 to 9999 sides, an optional `+M` or `-M` of up to four digits, and spaces anywhere. A
second term, `2d6+1d4`, is refused as the core refuses it.

`evaluate(plan, context, rng)` draws only with `rng`. `context` holds what the roll's sender put
in it and, under `taflor`, the actor and token the server checked. Everything but `taflor` comes
from the player's browser, so this system reads nothing from it. The core passes Python's `random` module,
the sheet a `random.SystemRandom()`, and a test a seeded `random.Random`, so the test knows the
faces. The result's `classes` describe the
whole roll. The tray and the log mark `megacrit`, `crit`, `success` and `fail` already, which is
why this system needs no client plugin and sends no `ext`. `detail["modifier"]` shows in the roll's
line.

## Initiative { #initiative }

The core asks two parties how a token rolls initiative, in this order:

1. the token source's provider, through `initiative(table, ref)`, which fills in the record's
   `initiative` ([Token sources](token-sources.md#initiative))
2. the dice system, through `initiative(record, token)`, which sees that record and decides.

`D20System.initiative` keeps a character's spec, 1d20 plus the bonus, and gives every other token a
plain 1d20, a foe drawn as a plain token say. A system that returns `None` leaves it to the
record, and a token with neither gets its initiative entered by hand. Before the core rolls, it
checks the host's `manual_rolls`: in a game that rolls initiative with real dice, it rolls
nothing.

## More { #more }

[Dice beyond the spec](../extending/dice.md) covers what this example leaves out: the `ext` data a
system sends to its own client plugin, the browser's half, and a Powered by the Apocalypse system as
a second example. The [dice reference](../extending/reference/host.md#dice) has the contract of each member.
