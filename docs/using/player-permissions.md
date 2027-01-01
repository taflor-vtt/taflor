---
id: player-permissions
summary: What players may create and change on a table, hidden and locked objects, giving objects to players, and letting everyone edit.
kind: how-to
since: 0.2.0
applies_to: pre-release
---

# What players may do { #player-permissions }

The game master decides what players may do on each table. By default players move their own
tokens, roll dice, measure and ping, and the game master does the rest. This page describes the
switches for that, and the three ways to keep an object from players: hiding, locking and fog of
war. All of it is the game master's.

## The Players tab { #players-tab }

*Settings* and the tab *Players* list what players may do on this table. The switches apply to
the objects a player controls: what they create themselves and what the game master gives them.

| kind | *May create* | *May change* | default |
|---|---|---|---|
| Measurements | place measurements | shape, colour and more of their own | on |
| Notes | write notes | text, paper, font, size, alignment, ink | off |
| Paths | draw paths | shape, style, colour, width, markers, label, motion | create off, changing their own on |
| Dice | place dice | *Value (set and roll)* and *Skin* of their dice | on |

Below the kinds, *Pings* switches pinging on or off for players.

The list *Game master only* names what players never add, whatever the switches say: *Images,
audio and video*, *Battlemaps*, *Tokens* and *3D objects*.

Players always move, resize and rotate the objects they control. They delete their own notes,
paths and dice while they may create them, and their measurements at any time.

## Giving an object to a player { #controlled-by }

*Controlled by* in the [inspector](the-table.md#inspector) gives an object to one or more players.
They can then move it, and change it as far as the Players tab allows. The tokens of a player's own
character are theirs without this ([Tokens](tokens.md#control)).

## Everyone may edit { #edit-all }

*Everyone may edit*, under *Shared editing* in the Players tab, opens the table to the players for
a session of shared work, such as drawing a map together. Players then move, change, copy and
delete everything they can see, and create notes, measurements and paths freely.

Some things stay with the game master even then: hiding, locking, layers and *Controlled by*,
uploads, the library and battlemaps. Players still don't see what is hidden, and locked objects
stay locked.

## Hiding { #hidden }

*Hide from players* in the context menu, or *Hidden from players* in the inspector, hides an object
from players and viewers. The game master still sees it, dimmed and with a mark. A hidden object
never reaches the players' browsers, so nothing in the page gives it away. *Show to players*
reveals it, and it appears on every screen at once.

Hiding an object later doesn't take back what the players' browsers already received, such as the
address of an image's file. Tick *Hide from players* when you [upload](images-and-media.md#upload) a
secret file, and the players get nothing of it until you show it.

Hiding works for every kind of object. [GM info](notes.md#gm-info) is always hidden.

## Locking { #locked }

*Lock* in the context menu, or *Locked* in the inspector, keeps an object where it is, so it isn't
moved or resized by accident while you work around it. Only the game master locks and unlocks.
Lock battlemaps and backgrounds once they are set up.

## Fog of war { #fog }

On a battlemap with [fog of war](fog-of-war.md), what only the game master controls is hidden
while it lies in the unexplored part, and appears once the players have explored it. What a
player controls is never hidden ([Fog of war](fog-of-war.md#hiding)).
