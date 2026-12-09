---
id: tokens
summary: Placing tokens with the token picker, moving them on the grid, who controls them, their size, health, condition, look and frame.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Tokens { #tokens }

A [token](../glossary.md#token) is the piece on the table that stands for a character or an
[NPC](../glossary.md#npc). It shows the character's picture, a health bar and, where the game
uses it, a condition. Players move the tokens they control, and the game master moves all of them.
On the standalone server, tokens come from the game's [characters](characters.md).

## Placing tokens { #placing }

The game master places tokens with the token picker:

![The token picker with the game's characters](img/tokens-picker.png)

1. Click *Add*, then *Tokens*.
2. Find the character: type in *Search…*, or narrow the list by kind, such as player characters
   or NPCs.
3. Drag the character onto the table, or click it to place the token in the middle of your view.

Dropped on a [battlemap](../glossary.md#battlemap), the token fills the cell under the drop
point. A new table already has a token of each player character ([Games](games.md#new-table)).

A game without characters has an empty token picker. On the standalone server it then says where
tokens come from, with links that open in a new tab: *Characters*, the game's characters page,
*Game settings*, where the game's system is chosen, and for the instance's admin *Plugins*. A
search or a filter that finds nothing only says that nothing matches.

The game's NPCs are also in the library, *Add* and *From the library*, where several copies of an
NPC can be placed at once. Copies are numbered, such as "Goblin 1" and "Goblin 2"
([Images and media](images-and-media.md#library)).

## Moving tokens { #moving }

Drag a token to move it. On a battlemap it snaps to the grid: a token of one cell or more lines
up with the grid lines, a smaller one sits in the middle of a cell. While you drag over a
battlemap, a label shows the distance. The token then glides to its new place and leaves a
movement trail, which each person chooses for the tokens they move ([Your settings](settings.md)).

The game master can hold ++alt++ to move a token without snapping. Players always snap.

On a touch screen, a selected token shows four arrows around it. Each tap moves the token one
square.

Moving a battlemap moves the tokens on it, so the scene stays together.

## Who controls a token { #control }

The game master controls every token. A player controls:

- the tokens of their own characters
- the tokens the game master gives them with *Controlled by* in the [inspector](the-table.md#inspector)

A player moves the tokens they control and opens their sheets. The tokens of others they can only look at.

## Size and rotation { #size }

A token's size counts in cells of the battlemap it stands on. A token that covers two by two
cells on one map covers two by two cells on any other map, whatever the other map's cell size.

To resize or rotate a token, select it and click the button *Show token resize and rotation
handles* next to it. ++shift++ while resizing frees the proportions. ++shift++ while rotating
turns in steps of 15 degrees.

## Health and condition { #health }

The health bar under the token shows the character's current and maximum health. The condition,
such as "Poisoned", shows at the token's right edge. Both come from the character and change on
every token of it when they change on the [mini sheet](characters.md#sheet), and the other way
round.

The game master sees a small *NPC* mark on the tokens of NPCs. A game system or a site with Taflor
built in can show more on tokens. Where such a mark is secret, the game master gets a switch
"Players see" with the mark's name in the inspector and the context menu, and sees the mark
dimmed while players don't.

## Look and frame { #look }

The inspector's *Token look* sets the token's *Colour*, the *Width* of its border and its
*Shape*, round or square.

The frame around a token depends on who plays it. Each person chooses a frame for the tokens they
play, under *Settings* and *Appearance* ([Your settings](settings.md)). The tokens the game
master plays, NPCs included, wear the game master's frame. The game master can give a single token
a frame of its own in the inspector.

## Hidden tokens { #hidden }

*Hide from players* in the context menu, or *Hidden from players* in the inspector, hides a token
from players and viewers. The game master still sees it, with a dashed outline. Hidden tokens
reach no player's browser, so nothing in the page gives them away.

## Showing a character's picture { #showcase }

*Show image to everyone* in a token's context menu shows the character's picture large on every
screen ([Images and media](images-and-media.md#showcase)).
