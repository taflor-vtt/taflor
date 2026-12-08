---
id: dice
summary: Rolls from character sheets and the dice log, dice lying on the table, and the dice skins and effects each person chooses.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Dice { #dice }

Taflor has two kinds of dice. Rolls from a character's sheet are rolled by the server, shown to
everyone and kept in the game's [dice log](../glossary.md#dice-log). Dice on the table are objects
like a token: you place them, roll them and turn them to a value by hand, and nothing keeps a
record of them.

## Rolls from a sheet { #rolls }

A character's sheet has buttons for its rolls. On the standalone server these are the initiative
and 1d20 plus the initiative bonus ([Characters](characters.md#sheet)). A game
[system](../glossary.md#system) can bring sheets with rolls of its own.

The server rolls the dice, so nobody can change a result. Everyone at the game's tables sees the
dice tumble onto the table, in the dice skin and with the effects of the person who rolled, and
then the result. The roll goes into the dice log.

On the standalone server, a roll is a number of dice of one size plus or minus a number, such as
`1d20+3`. A single d20 that shows 20 is a critical, one that shows 1 a fumble, and both stand out
in the dice log. A system can have its own dice rules, such as exploding dice or keeping the
highest.

## The dice log { #dice-log }

*Dice log* in the bar opens the game's roll history, newest first. Each entry shows who rolled,
what was rolled, each die and the total. A critical carries a tag. *Older rolls* loads further
back.

![The dice log with rolls from character sheets](img/dice-log.png)

While the dice log is closed, the button counts the rolls that came in since you last looked,
for example "Dice log: 3 new rolls".

The dice log belongs to the game, so it shows the rolls of all its tables and is still there after
a reload.

## Dice on the table { #table-dice }

Dice on the table are for games that like to roll by hand, or to track a value in play, such as a
countdown.

![The dice bag](img/dice-bag.png)

1. Click *Add*, then *Dice*. The dice bag opens, with a d4, d6, d8, d10, d12 and d20.
2. Drag a die onto the table, or click it to put it in the middle of your view. The bag stays open
   for more.

A new die shows its highest value. To roll it:

- point at the die and press ++r++, or
- choose *Roll* in its context menu or in the inspector, or
- throw it: drag it and let go while still moving fast. It flies on and lands rolled.

To set a value, point at the die and type the number, or choose *Set value…* in its context menu.
With several dice selected, *Roll* rolls them all.

Players place and roll dice by default. The game master can change that in the *Players* tab of
the settings ([What players may do](player-permissions.md)). A player rolls the dice they placed
and those the game master gives them.

## Dice skins and effects { #dice-settings }

Each person chooses how their dice look, and everyone sees their rolls that way. *Settings* and
the tab *Dice* hold the choices:

![Settings, tab Dice](img/dice-settings.png)

- *Dice skin*: the look of your dice, from light and dark through wood, metal and gems to galaxy
  and neon, in families such as *Classic*, *Gems*, *Metal* and *Arcane*. *Find a skin* searches
  them by name.
- *Effects*: what happens on the table for special results. For *A 1*, *A die explodes*, *Extra
  die*, *Critical* and *Mega critical* you choose an effect, such as *Glow*, *Shockwave* or
  *Confetti*, and preview it with the button next to it. Which of these results occur depends on
  the game's dice rules.
- *Effects in my player colour* tints your effects in your colour: darker for a 1, brighter for
  criticals.
- *Reduce effects on this device* shows rolls without the effects, for you only.

A die you place on the table takes your dice skin. The inspector can change it later.
