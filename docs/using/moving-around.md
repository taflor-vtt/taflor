---
id: moving-around
summary: Panning and zooming with mouse, keyboard and touch, saved views, the start view, and bringing the players' view to a place.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Moving around { #moving-around }

The [table](../glossary.md#table) has no edges: maps, tokens and notes can lie anywhere on it.
Your browser shows one part of it, your view, and you move the view without changing anything for
the others. This page describes how to move it, how to keep places you return to, and how the
game master shows everyone the same place.

## Panning and zooming { #pan-and-zoom }

With a mouse or a touchpad:

- The mouse wheel zooms in and out around the pointer. With ++shift++ it pans.
- Hold ++space++ and drag, or drag with the middle mouse button, to pan. Dragging with the left
  button selects instead: on the empty table it draws a selection box
  ([The table](the-table.md#selecting)), on an object it moves the object.

With the keyboard:

- The arrow keys, ++w++ ++a++ ++s++ ++d++ or ++h++ ++j++ ++k++ ++l++ pan. With ++shift++ they pan
  faster.
- ++plus++ and ++minus++ zoom in and out.
- ++home++ shows everything on the table.

On a touch screen, one finger on the empty table pans, and two fingers pinch to zoom.

The zoom controls at the right of the bar do the same: *Zoom out*, *Zoom in*, and the percentage
between them, which shows everything when clicked.

On a phone, showing everything stops at 50 %, or where the table fills the screen, and centres
on the tokens. Pan or zoom out to see the rest. A table without a
[start view](#start-view) opens the same way.

## Saved views { #saved-views }

A [saved view](../glossary.md#saved-view) is a place on the table at a zoom, which you store and
return to with one click. Each person keeps their own saved views, up to 24 per table. Viewers
have none.

![Saved views with the start view](img/moving-saved-views.png)

*Saved views* in the bar opens the list:

- *Save the current view* stores what you see now. Give it a name, or keep the one offered.
- Click a view to go there.
- *Rename* and *Delete* change a view. *Delete* asks for a second click.

Below your views, the section *Markers* lists the markers placed with *Show in navigation*
([Measuring and drawing](measuring-and-drawing.md#markers)). A click shows the marker.

## The start view { #start-view }

The start view is where everyone's view is when they open the table. Without one, the table opens
showing everything on it.

The game master sets it in the *Saved views* list:

- *Use this view as the start view* takes what the game master sees now.
- The star next to a saved view makes that view the start view.
- The row *Start view* at the top replaces it with the current view, or removes it.

Setting the start view moves nobody's view. It counts the next time someone opens the table.
Players use the same row to go back to the start view. A viewer's *Saved views* button goes
straight there.

## Finding your token { #my-token }

Players have a card with their character at the top left of the table: portrait, name and
health. Its *Go to my token* moves the view to your token. With
more than one token on the table, each click shows the next one.

## Showing everyone a place { #bring-view }

The game master can move the players' views to the place the game master sees:

- *Bring players' view here* in the context menu of the empty table or of an object. The players'
  views glide to the game master's view, centred on that spot. A message confirms it with "The
  players now see your view".
- Holding ++shift++ while pinging with the mouse pings and brings the players' views to the ping
  at the same time ([Measuring and drawing](measuring-and-drawing.md#pings)).

A player can move away again at once. Taflor doesn't keep the players' views locked to the game
master's.

*Gather party tokens here* in the context menu of the empty table moves the players' tokens to
that spot instead.
Locked tokens stay where they are.
