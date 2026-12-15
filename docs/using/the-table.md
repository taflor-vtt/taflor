---
id: the-table
summary: "The table screen: the bar at the bottom, the Add menu, selecting, the context menu, the inspector, the settings and the connection."
kind: explanation
since: 0.1.0
applies_to: pre-release
---

# The table { #the-table }

A [table](../glossary.md#table) is the shared surface a game plays on. Everyone at it sees the
same [objects](../glossary.md#object) in the same places, and every change shows on all screens at
once. This page names the parts of the table screen. The pages after it describe what you do with
them.

![A table with a battlemap, tokens, a note and dice, seen by the game master](img/table-overview.png)

The table fills the whole browser window. Most of the screen is the surface itself, which you
can pan and zoom without limit ([Moving around](moving-around.md)). The controls sit in a bar at
the bottom, and the panel for a selected object opens on the right.

## The bar at the bottom { #bar }

| control | does | who |
|---|---|---|
| connection status | shows whether the table is connected ([below](#connection)) | everyone |
| presence dots | show who is at the table right now ([below](#presence)) | everyone |
| *Add* | opens the Add menu ([below](#add-menu)) | game master and players |
| *Settings* | opens the settings ([below](#settings)) | everyone |
| *Dice log* | opens the game's roll history ([Dice](dice.md#dice-log)) | everyone |
| box selection | switches what dragging a box selects: tokens only or all objects | game master and players |
| *Saved views* | stored places on the table and the start view ([Moving around](moving-around.md#saved-views)) | everyone |
| *Ruler* | measures distances, key ++m++ ([Measuring and drawing](measuring-and-drawing.md#ruler)) | game master and players |
| *Search GM info* | finds text in the GM info pins, key ++ctrl+k++ ([Notes and GM info](notes.md#gm-info)) | game master |
| zoom | *Zoom out*, the zoom percentage and *Zoom in*. A click on the percentage shows everything | everyone |

On a phone the bar is more compact.

![The table on a phone](img/phone-table.png){ width="300" }

## The Add menu { #add-menu }

*Add* opens a menu of everything you can put on the table, in four groups. The game master sees
all entries, a player those the game master allows ([What players may do](player-permissions.md)).

![The Add menu](img/table-add-menu.png)

| group | entries |
|---|---|
| Pieces | *Tokens* ([Tokens](tokens.md)), *Objects*, the 3D objects ([Decorating the table](decorating.md#objects)), *Dice* ([Dice](dice.md)) |
| Notes & media | *Image, audio or video…* ([Images and media](images-and-media.md)), *Note*, *Text* and *GM info* ([Notes and GM info](notes.md)) |
| Draw & mark | *Marker…*, *Measurement* and *Path* ([Measuring and drawing](measuring-and-drawing.md)) |
| Sources | *From the library* ([Images and media](images-and-media.md#library)) |

You can also drop files onto the table from your computer, or paste them with ++ctrl+v++.

## Selecting objects { #selecting }

Click an object to select it. ++shift++ and a click adds an object to the selection or takes it
out. Dragging a box on the empty table selects what lies inside it: tokens only or all objects,
as the box selection control in the bar says. ++alt++ while dragging switches between the two.

A selected object shows handles to move, resize and rotate it, as far as you may change it.
++delete++ removes the selection, ++ctrl+c++ and ++ctrl+v++ copy and paste it. ++esc++ closes
menus, the ruler and the character panel, and clears the selection, one thing at a time.
[Keyboard, mouse and touch](shortcuts.md) lists every key.

## The context menu { #context-menu }

A right click on an object, or a long press on a touch screen, opens its context menu. The entries
depend on the object and on your role. The game master's menu has, among others:

![The context menu of an NPC token](img/table-context-menu.png)

- *Hide from players* and *Show to players*
- *Lock*, which keeps an object from being moved by accident, and *Unlock*
- *Bring to front*, *Send to back* and *Move to layer* ([layers](../glossary.md#layer))
- arranging several objects in a line, a circle or a grid
- *Bring players' view here* and *Gather party tokens here*
- for tokens: *Show image to everyone*, the combat entries and *Open character sheet*
- *Delete*

A right click on the empty table offers to place a marker, a note, text or GM info at that spot.
Players get the entries for the objects they control.

## The inspector { #inspector }

The panel on the right, headed with the object's name, shows the settings of the selected
objects: the *Name*, *Hidden from players*, *Locked*, the *Layer* and who the object is
*Controlled by*, followed by the settings of its kind, such as a token's look or a note's paper.
With several objects selected it shows what they have in common. Players see the inspector for
their own notes and dice. On a phone the inspector opens as a sheet from the bottom.

![The inspector of a selected token](img/table-inspector.png)

## Settings { #settings }

*Settings* opens a dialog with tabs. Some belong to you, some to the whole table:

![The settings, tab Table](img/table-settings.png)

| tab | changes | who | described in |
|---|---|---|---|
| Dice | your dice skin and roll effects | everyone with an account | [Dice](dice.md#dice-settings) |
| Appearance | your token frame, ping, colour, cursor and movement trail | everyone with an account | [Your settings](settings.md) |
| Table | the table's name, cloth, pattern, animated effect, defaults for new battlemaps and shared cursors | game master | [below](#table-settings) |
| Players | what players may create and change | game master | [What players may do](player-permissions.md) |
| Credits | the authors and licences of the pictures and objects in use, when there are any | everyone | |
| Performance | which effects run on this device | everyone | [Your settings](settings.md#performance) |

### The table's settings { #table-settings }

The *Table* tab is the game master's. *Table name* renames the table for everyone. The other
settings change how the table looks: the cloth colour or image and its pattern, an animated effect
over the whole table, the grid that new battlemaps start with, and whether everyone sees each
other's mouse pointers. [Decorating the table](decorating.md) and [Battlemaps](battlemaps.md)
describe them. A link at the end of the tab opens the game's management page
([Managing a game](managing-a-game.md)).

## Connection { #connection }

The status in the bar says whether your browser is connected to the server:

- *Connected*: changes go out and come in at once.
- *Connection lost – reconnecting…*: the table tries again by itself.
- *Not connected – your changes will be sent on reconnect*: you can keep working, and the changes
  go out when the connection is back.

When the server has been updated to a new release, the table reloads once by itself.

## Presence { #presence }

The dots next to the connection status are the people at the table right now, in their colours.
Pointing at them, or tapping them, opens the list *At the table* with each person's name, role and
connection quality.

## Watching and no access { #modes }

A [viewer](../glossary.md#viewer) sees the table as the players see it, with the badge *View only*
in the bar. Viewers can pan and zoom, and nothing else.

Someone who isn't a member of the game sees the dialog *No access to this table*, with a way to
log in and a way back to their games.
