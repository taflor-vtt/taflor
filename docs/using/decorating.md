---
id: decorating
summary: The table cloth and its pattern, animated effects over the table and over images, image frames, and 3D objects.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Decorating the table { #decorating }

The game master sets the mood of a table: the cloth under everything, an animated effect such as
rain or fog, frames and effects on single images, and 3D objects such as candles and lamps.
Everyone at the table sees the same decoration. Each person can switch moving effects off on their
own device ([Your settings](settings.md#performance)).

## The table cloth { #cloth }

The cloth is the surface under all objects. The game master sets it in *Settings*, tab *Table*,
under *Table cloth*:

- *Colour* fills the whole table.
- *Image…* uploads a picture that fills the screen behind everything, like a backdrop. *Remove
  image* takes it away.

Under *Pattern*, *Show a pattern* lays a repeated pattern over the colour. It is fixed to the
table, so it moves and zooms with the objects:

- *Pattern*: *Paper grain*, *Linen*, *Marble*, *Wood planks*, *Flagstones*, *Cobblestones*, *Hex
  grid*, *Argyle*, *Scales*, *Damask*, *Stars*, *Contour lines* or *Circuit board*. *Own image*
  repeats the uploaded cloth image as the pattern instead.
- *Colour* of the pattern, or *Match the cloth*, which takes a lighter or darker shade of the
  cloth's colour.
- *Opacity* and *Scale*.

## Animated effect over the table { #effect }

*Animated effect* in the tab *Table* plays an effect over the whole table:

| group | effects |
|---|---|
| Weather | *Rain*, *Thunderstorm*, *Snowfall*, *Fog*, *Sandstorm* |
| Nature | *Falling leaves*, *Fireflies*, *Cherry blossoms* |
| Water | *Ocean (calm)*, *Ocean (stormy)*, *Under water*, *Glowing sea*, *Sunlit shallows* |
| Sky | *Starfield*, *Aurora*, *Seagulls*, *Trade winds* |
| Magic and fire | *Mystic glow*, *Embers and ash*, *Arcane vortex* |
| Technology | *Holographic grid* |

*Layer* puts the effect *Below the objects* or *Above everything*. *Intensity* sets how strong it
is.

## Effects and frames on images { #images }

A selected image has its own *Animated effect* and *Frame* in the [inspector](the-table.md#inspector).
The effect plays over this image only, for example rain on one map while the rest of the table
stays dry. The frame lies over or around the image, such as *Carved wood*, and suits handouts and
portraits. Battlemaps take both as well.

## 3D objects { #objects }

*Add* and *Objects* opens a drawer of 3D objects, such as a candle or a lamp. Drag one onto the
table. On a battlemap it takes its real size in the map's cells. Objects that give light, such as
candles, light up the table around them. *Turn light off* and *Turn light on* in the context menu
switch it. You can throw objects like dice.

The instance admin decides which 3D objects there are. A new standalone instance has none, so
the drawer says that an administrator adds them to the server. For the admin it links the
management screen *3D objects*, where they import and switch them on
([Management screens](../hosting/management-screens.md#props)). *Credits* in the context menu,
and the tab *Credits* in the settings, name the authors and licences of the objects in use.

Only the game master places 3D objects.
