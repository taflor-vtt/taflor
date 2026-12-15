---
id: measuring-and-drawing
summary: The ruler, measurements that stay on the table, paths, markers and pings.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Measuring and drawing { #measuring-and-drawing }

This page covers the tools for pointing things out on the table: the ruler for a quick distance,
measurements that stay, such as the area of a spell, paths for routes and tracks, markers for
places and effects, and pings to draw everyone's eyes to a spot. Distances use the grid of the
[battlemap](battlemaps.md) you measure on.

## The ruler { #ruler }

1. Click *Ruler* in the bar, or press ++m++.
2. Drag from the start to the end. The line shows the distance at its end, in the battlemap's unit,
   for example "4.5 m".
3. Let go. The line fades after a moment.

![The ruler while it is dragged, showing 12.5 m](img/measuring-ruler.png)

Everyone at the table sees your ruler live, with your name, in your colour. ++shift++ while
dragging snaps the end to the middle of a cell. A right click or ++esc++ cancels a measurement, a
second ++esc++ turns the ruler off.

To keep a line, click *Keep as measurement* before it fades, or hold ++alt++ when you let go. It
then becomes a measurement ([below](#measurements)).

The ruler measures the distance in a straight line. Without a battlemap with a grid under the
start, it shows no number.

While you drag a token over a battlemap, a dashed line and the distance follow it, for you only.

## Measurements { #measurements }

A measurement is a shape that stays on the table, such as the reach of a spell or the area of an
explosion.

1. Click *Add*, then *Measurement*.
2. In the bar that appears, choose the shape: *Line*, *Circle*, *Cone* or *Rectangle*.
3. Choose the *Colour*, and for a cone its *Angle*.
4. Move and resize the shape on the table. Its labels show its size in the battlemap's unit.

A measurement on a battlemap moves with the map. Players may create measurements, and change and
delete their own, unless the game master switches that off ([What players may
do](player-permissions.md)).

## Paths { #paths }

A path is a line along points: a route on a map, tracks in the snow, a river or a red string
between clues.

![A selected path with its bar](img/measuring-path-bar.png)

1. Click *Add*, then *Path*.
2. Click to add points. Dragging while you click bends the path into a curve, ++alt++ and a click
   makes a sharp corner.
3. Finish with ++enter++ or a double click. ++backspace++ removes the last point, ++esc++
   cancels.

The bar of a selected path sets its look:

- *Style*: the drawing along the path, such as *Footprints*, *Paw prints*, *River*, *Rope*,
  *Old map route*, *Red string* or *Lightning*.
- *Colour*, *Width* and *Spacing*.
- *Start* and *End*: a marker at either end, such as an arrow.
- *Label*: a text along the path.
- *Smooth curve*: rounds the path through its points. When it is off, the path has straight corners.
- *Motion* and *Motion speed*: an animation along the path, such as *Step by step*, *Draw
  itself* or *Marching*.

*Edit nodes*, in the bar or the context menu, lets you move, add and remove the path's points.

By default only the game master draws paths, but the game master can allow it for players.

## Markers { #markers }

A marker is a small sign on the table: a pin, a target, a treasure chest, fire or a magic circle.

![The marker styles of the group Position](img/measuring-markers.png)

1. Click *Add*, then *Marker…*, or right-click the empty table and choose *Place a marker here…*.
2. Choose a group: *Position* for signs such as *Pin*, *Banner* or *Waypoint*, *Effect* for
   animated ones such as *Fire*, *Mist* or *Portal*.
3. Choose the style. The marker is placed, named after its style. You can rename it in the
   [inspector](the-table.md#inspector).

Everyone but viewers can place markers. With *Show in navigation* on, the marker is listed under
*Markers* in everyone's *Saved views*, so a click takes them there ([Moving
around](moving-around.md#saved-views)).

## Pings { #pings }

A ping is a short signal at a spot that everyone sees, with your name.

- With a mouse, hold the left button still for half a second. A ring fills under the pointer,
  then the ping goes out.
- On a touch screen, tap twice quickly.

When the spot is outside someone's view, an arrow at the edge of their screen points to it. Each
person chooses the look of their pings, such as *Ripple*, *Beacon*, *Compass rose* or *Falling
feather*, under *Settings* and *Appearance* ([Your settings](settings.md)).

The game master can ping with ++shift++ held to bring the players' views to the ping as well
([Moving around](moving-around.md#bring-view)). The game master can also switch pings off for
players.
