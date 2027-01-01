---
id: battlemaps
summary: "Turning an image into a battlemap: the grid, its cell size and distances, snapping, layers, and how tokens move with the map."
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Battlemaps { #battlemaps }

A [battlemap](../glossary.md#battlemap) is an image with a grid over it. Tokens snap to its cells,
the ruler measures in its units, and [fog of war](fog-of-war.md) can cover it. Any image on the
table can become one, and a table can hold several, for example a dungeon and the village above
it. Only the game master sets up battlemaps.

## Making an image a battlemap { #setup }

1. Put the map image on the table ([Images and media](images-and-media.md#upload)).
2. Select it. The panel *Battlemap* opens on the left of the table.
3. Click *Use as battlemap*. The image moves to the map [layer](../glossary.md#layer), below
   everything else, and gets a grid.
4. Fit the grid to the map ([below](#grid)).

## Fitting the grid { #grid }

Most map images have a grid drawn in. Taflor's grid has to match it:

![The Battlemap panel with grid and fog of war settings](img/battlemaps-panel.png)

- *Fit grid to a cell* is the quickest way. Click it, then drag a rectangle over exactly one cell
  of the map. Taflor takes the cell size and the offset from it. ++esc++ cancels.
- *Cell size* sets the size of a cell by hand, in pixels of the image.
- *Offset X* and *Offset Y* shift the grid until its lines lie on the map's lines.

*Show grid* draws the grid lines, in the *Line colour* and *Opacity* you choose. With a grid drawn
into the image, the lines can stay off: the grid still works for snapping and measuring.

*Distance per cell* says how far one cell is in the game, in metres, kilometres, feet or
miles, for example 1.5 m or 5 mi. The ruler and measurements use it. Changing the unit keeps the
number, so 5 km becomes 5 mi.

On a map in kilometres or miles, objects such as a chest would be smaller than a dot. They get the
smallest size, 24 px, and can be resized afterwards. The light of a candle or lamp keeps its real
radius, so it can't be seen there.

## Snapping { #snapping }

With *Snap to grid* on, tokens and other objects dropped on the map line up with its cells
([Tokens](tokens.md#moving)). Switch it off for a map where things should lie freely, such as a
world map. The game master can always hold ++alt++ to place without snapping.

## Moving and resizing the map { #moving }

Everything on the battlemap moves with it: tokens, measurements, paths and 3D objects keep their
place on the map when you move, resize or rotate it. Resizing the map scales its grid, so the
tokens stay in their cells. Notes and images don't move with the map.

A [locked](the-table.md#context-menu) map can't be moved by accident. Lock a map once it is set
up.

## Layers { #layers }

Every object lies on one of three layers:

| layer | for | drawn |
|---|---|---|
| Map | battlemaps and background images | at the bottom |
| Objects | notes, images, measurements, paths, dice and 3D objects | in the middle |
| Tokens | tokens | at the top |

*Move to layer* in the context menu, or *Layer* in the inspector, moves an object to another
layer. Within a layer, *Bring to front* and *Send to back* change the order.

## Several battlemaps { #several }

A table can hold several battlemaps side by side or on top of each other. At any point, the
topmost battlemap with a grid counts. A token dragged from one map to another keeps its size in
cells and takes the new map's cell size.

## Defaults for new battlemaps { #defaults }

The *Table* tab of the settings has a section for the grid that new battlemaps start with: cell
size, line colour, opacity and distance per cell ([The table](the-table.md#table-settings)).
Changing it doesn't change the battlemaps already on the table.

## Removing a battlemap { #remove }

*Remove battlemap* at the end of the section makes the map a plain image again, without grid and
fog of war. It asks for a second click. Tokens stay where they are.
