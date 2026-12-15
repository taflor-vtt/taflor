---
id: characters
summary: "The characters of a game on the standalone server: player characters and NPCs, creating and editing them, the mini sheet, and who sees what."
kind: how-to
since: 0.9.0
applies_to: pre-release
---

# Characters { #characters }

A game on the standalone server has a list of [characters](../glossary.md#character). A character
with a player is that player's character. A character without one is an
[NPC](../glossary.md#npc), played by the game master. On the table, a character appears as a
[token](tokens.md) that shows its picture and health.

The characters of the standalone server are deliberately simple: a name, a picture, health, an
initiative bonus and a condition. A game whose [system](../glossary.md#system) brings its own
character sheets uses those instead ([A system's characters](#system-characters)). A site
that has Taflor built in may bring its own characters too.

## A system's characters { #system-characters }

In a game whose system has its own character sheets, *Characters* in the bar at the top of the
table opens a drawer with the system's characters instead of the characters page:

- The game master sees all of them. A player sees their own, marked *yours*, and the ones the game
  master shared with them.
- *New Character*, or a similar button of the system, creates a character you own and opens its
  sheet. The new character is named after the button, for example "Character (new)", and you give
  it its name on its sheet.
- A click on a character opens its sheet.
- The game master puts a character's token on the table with the button beside it. A player asks
  the game master for that.

*Add* offers the same *New …* entries. When a character gets a new name, its tokens take it too.
A token numbered after the old name keeps its number. The game master gives others access to a
character on its sheet.

## Who sees what { #visibility }

| role | sees | may change |
|---|---|---|
| game master | every character and NPC | all of them |
| player | the player characters, not the NPCs | their own characters |
| viewer | no characters | nothing |

## The characters page { #list }

On the [game page](games.md#game-page), *Characters* opens the list. Each character is a card
with its picture (or its initial), its name and whose it is: *Your character*, *NPC* or "Played
by" and the player's name. On the cards of characters you may change, a bar shows the health, and
the initiative bonus and the condition show below it. *Sheet* opens the character's
[mini sheet](#sheet), *Edit* its form.

The game master sees two groups, *Player characters* and *NPCs*. With more than six NPCs, a search
field above them filters the cards by name. A player sees *Your characters* and *The party*, the
other players' characters, with name and picture only.

![The characters of a game](img/characters-list.png)

## Creating a character { #new }

1. On the characters page, click *New character* (*New character or NPC* for the game master).
2. Fill in the form:
    - *Name*, up to 80 characters.
    - *Picture*, a JPEG, PNG, GIF or WebP file, optional. The token shows it.
    - *Maximum health*, from 1 to 999. A new character starts with full health.
    - *Initiative bonus*, from −20 to +20, which is added to the character's initiative roll
      ([Combat](combat.md)).
    - *Played by*, for the game master only: a player of the game, or *The game master (NPC)*.
3. Click *Create character*.

A player's character always belongs to that player. The game master can create characters for
the players, and can give a character to another player or turn it into an NPC later by changing
*Played by*. The character's tokens on the tables follow the change.

## Editing and deleting { #edit }

*Edit* opens the same form with *Save*, the picture and *Open the sheet* beside it. *Remove the
picture* under the picture field takes the picture off when you save. *Delete this character*,
beside the form, asks once more before it deletes. The character's tokens stay on the tables as
they are, without a character behind them.

## The mini sheet { #sheet }

The mini sheet is a small page for one character. It opens next to the table: with *Open
character sheet* in the token's context menu, a double click on the token, or the portrait on your
character's card at the top left of the table ([Moving around](moving-around.md#my-token)). It
also opens on its own from *Sheet* on the characters page.

![A player's table with the mini sheet of their character open](img/characters-sheet.png)

| part | does |
|---|---|
| *Health* | −1 and +1 change the current health. The token's health bar changes with it |
| *Condition* | a short text, at most 40 characters, such as "Poisoned". *Save* stores it, and the token shows it |
| *Rolls* | rolls the character's initiative, or 1d20 plus the initiative bonus. The field below them rolls what you type, such as 2d6+1 or 4d6kh3 ([Dice](dice.md)). Every roll appears in the [dice log](dice.md#dice-log) |
| *Edit character* | opens the form in a new browser tab |

After a roll, the sheet shows its total at the top, with the dice and the ones a "kh" or "kl"
dropped struck out. A natural 20 or 1 on a single d20 is marked.

Changing health or the condition on the token changes the character too, so the sheet and every
token of the character always show the same values.

An initiative roll from the sheet enters the result into a running combat, for each of the
character's tokens that has no initiative yet ([Combat](combat.md)).

The rolls hide when the game rolls with real dice instead, which the game master sets per game
([Managing a game](managing-a-game.md#real-dice)). With real dice for initiative only, the sheet
offers the 1d20 roll and the roll field.
