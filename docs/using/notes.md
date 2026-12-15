---
id: notes
summary: Notes on paper, text labels, GM info pins only the game master sees, and handouts for the players.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Notes and GM info { #notes }

The table has three kinds of text. A note is a piece of paper with text that everyone can read.
A text label is the same without the paper, for names on a map or headings. [GM
info](../glossary.md#gm-info) is a pin with text that only the game master sees, for secrets,
reminders and the outline of a session.

## Notes { #notes-on-paper }

1. Click *Add*, then *Note*, or right-click the empty table and choose *Add a note here*. A new
   note appears in the middle of your view, ready for its text.
2. Type the text. Notes understand Markdown: `## Heading`, `**bold**`, `*italic*`, `- list` and
   `> quote`. To change it later, double-click the note.
3. Click beside the note, or press ++esc++, to finish.

A note grows taller when its text needs more room, and you can't make it lower than its text.

![A note with its look in the inspector](img/notes-note.png)

In the [inspector](the-table.md#inspector) you choose the note's look:

- *Paper*: *Sticky note*, *Parchment*, *Tablet*, *School slate*, *Index card*, *Sealed letter*,
  *Typewritten page*, *Hologram*, *Wanted poster* or *Captain's log*.
- *Font*, such as *Handwriting*, *Old style*, *Typewriter* or *Chalk*.
- *Text size*, from *Small* to *Huge*.
- *Alignment*: *Left*, *Centred*, *Right* or *Justified*.

By default only the game master writes notes, but the game master can allow it for players
([What players may do](player-permissions.md)).

## Text labels { #text }

*Add* and *Text* places text without paper, for example the name of a village on a map. Its
*Ink* is *Light*, *Parchment*, *Red*, *Blue*, *Green* or *Black*, so it stays readable on light
and dark maps.

## GM info { #gm-info }

GM info is the game master's notebook on the table. A pin marks a spot, with a heading next to
it. A click on the pin opens a card with the text. Players never see GM info, and it never reaches
their browsers.

![The card of a GM info pin](img/notes-gminfo-card.png)

1. Click *Add*, then *GM info*, or right-click the empty table and choose *Add GM info here*. A
   pin with the heading "GM info" appears, and its form opens.
2. Fill in the *Heading*, choose an *Icon* (*Info*, *Clue*, *Person*, *Secret*, *Creature* or
   *Danger*) and write the *Text (Markdown)*.
3. Click *Save*, or press ++ctrl+enter++. If you close the form of a new pin without saving
   (*Cancel*, ++esc++ or the cross), the pin disappears again.

*Show as a section* makes the GM info the heading of a part of the table, such as a chapter or a
room. Its heading stays readable when you zoom out, and the pins near it fold into it.

Pins keep their size on screen at every zoom. Pins that lie close together group, and a click on
the group lists them.

*Copy as note* on the card puts a hidden note with the same text next to the pin. The game master
can show this note to the players when they find the clue.

The context menu turns a note into GM info and back: *Convert to GM info* and *Convert to note*.

### Finding GM info { #search }

*Search GM info* in the bar, or ++ctrl+k++, searches the headings and texts of all GM info on
the table. Choose *Whole table* or *In view*. Choosing a result flies the view there and opens its
card.

## Handouts { #handouts }

Taflor has no separate handout object. Prepare a handout as a note or an image, hide it with *Hide
from players*, and show it when the players find it. To put an image handout in front of everyone,
show it on the table first, then choose *Show image to everyone* in its context menu or the
inspector ([Showing a picture to everyone](images-and-media.md#showcase)).
