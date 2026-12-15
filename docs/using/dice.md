---
id: dice
summary: Rolls from character sheets and the dice log's roll field, the dice log, dice lying on the table, and the dice skins and effects each person chooses.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Dice { #dice }

Taflor has two kinds of dice. The server rolls what comes from a character's sheet or is typed
into the dice log. Everyone sees these rolls, and the game's [dice log](../glossary.md#dice-log)
keeps them. Dice on the table are objects like a token: you place them, roll them and turn them
to a value by hand, and nothing keeps a record of them.

## Rolls from a sheet { #rolls }

A character's sheet has buttons for its rolls. On the standalone server these are the initiative
and 1d20 plus the initiative bonus ([Characters](characters.md#sheet)). A game
[system](../glossary.md#system) can bring sheets with rolls of its own.

The server rolls the dice, so nobody can change a result. Everyone at the game's tables sees the
dice tumble onto the table, in the dice skin and with the effects of the person who rolled, and
then the result, with the dice highest first. The roll goes into the dice log.

On the standalone server, a roll is a number of dice of one size plus or minus a number, such as
`1d20+3`, and it may keep the highest dice, explode or count successes ([Typing a
roll](#roll-field)). A single d20 that shows 20 is a critical, one that shows 1 a fumble, and both
stand out in the dice log. A system can have dice rules of its own.

## The dice log { #dice-log }

*Dice log* in the bar opens the game's roll history, newest first. Each entry shows who rolled,
what was rolled, each die and the total. A critical carries a tag. *Older rolls* loads further
back.

![The dice log with rolls from character sheets](img/dice-log.png)

While the dice log is closed, the button counts the rolls that came in since you last looked,
for example "Dice log: 3 new rolls".

The dice log belongs to the game, so it shows the rolls of all its tables and is still there after
a reload.

## Typing a roll { #roll-field }

The dice log has a field at its bottom to type a roll into. Press ++t++ on the table to open the
dice log with the cursor in the field, and ++esc++ to close it again. The standalone server has
the field. A site that embeds Taflor decides whether its tables have it.

Type the dice and, after them, what the roll is for, then press ++enter++ or click *Roll*:

- `2d6+1 Go aggro` rolls two six-sided dice plus 1, with "Go aggro" as its label.
- `d20` rolls one twenty-sided die.
- `2d6 + 1` with spaces is the same roll as `2d6+1`.

Like a roll from a sheet, everyone sees it and it goes into the dice log. A roll the game can't
read doesn't go out. The field says so, and *?* next to it shows how the game writes its rolls.
On the standalone server, and with a game [system](../glossary.md#system) that reads the same
notation, that can be more than plus and minus:

- `4d6kh3` keeps the three highest dice.
- `2d6!` rolls a die again when it shows its highest face, and adds it.
- `6d10>=8` counts the dice that show 8 or more.

A system's own rolls are buttons above the field, such as *Act*. A click rolls one. To add a
number to it, type its name with `@` and the number, such as `@act+1`.

Your last ten typed rolls are buttons above the field too. A click puts one back in the field, a
double click rolls it again. Your browser keeps them for each game, so they are still there
tomorrow on the same device.

When you select one token of your own character, the field says "For" and the character's name,
and the roll is that character's: the dice land on the token, and the dice log names the
character. Tick *Roll as myself* to roll as yourself instead. The game master can roll this way
for any character, NPC or foe.

When the game rolls real dice for everything, the field gives way to a line that says so. Roll
your own dice and tell the table the result. A game rolls real dice for everything, for
initiative only or not at all. On the standalone server the instance admin sets this per game,
as `"manual_rolls": "all"` or `"initiative"` in the game's *Settings* in the
[Django admin](../hosting/management-screens.md#admin). A game system can also ask for real
dice.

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
