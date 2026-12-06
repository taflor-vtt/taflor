---
type: "table"
title: "Ruins"
description: "Virtual table of the game <game>, 6 objects."
resource: "<table-url>"
editable: true
fields: {"name": "The table's name, up to 80 characters.", "background_color": "The table's colour, like #1b1d22.", "grid_defaults": "The grid new battlemaps get, changed key by key: size (px, 8 to 1000), color (#rrggbb), opacity (0 to 1), unit (m or ft) and amount (the distance of one cell). size is also the cell of the table grid positions are given in.", "pattern": "The cloth pattern, changed key by key: enabled (true/false), key (cloth-patterns:grain, cloth-patterns:linen, cloth-patterns:marble, cloth-patterns:planks, cloth-patterns:flagstones, cloth-patterns:cobbles, cloth-patterns:hex, cloth-patterns:argyle, cloth-patterns:scales, cloth-patterns:damask, cloth-patterns:stars, cloth-patterns:topo, cloth-patterns:circuit, image), color (#rrggbb, or null to follow the background), opacity (0 to 1), scale (0.25 to 4).", "effect": "The animated effect, changed key by key: kind (none, effects-magic:glow, effects-magic:embers, effects-magic:leaves, effects-magic:fireflies, effects-magic:starfield, effects-water:ocean, effects-water:ocean-storm, effects-weather:rain, effects-weather:thunderstorm, effects-weather:snow, effects-weather:fog, effects-weather:sandstorm, effects-wonders:aurora, effects-wonders:blossoms, effects-wonders:underwater, effects-wonders:arcane, effects-wonders:hologram, sea-pack:seagulls, sea-pack:bioluminescence, sea-pack:shallows, sea-pack:tradewinds), layer (below, above the objects), intensity (0.1 to 1).", "start_view": "Where the table opens: {x, y, scale} (the world px in the middle of the screen, zoom 0.1 to 6), {col, row, scale} (the centre of that cell of the table grid) or null to show everything.", "cursors": "true shares everyone's mouse pointer at the table, false not."}
objects: "/tables/<table>/objects/index.md"
background_color: "#1b1d22"
pattern: {"enabled": false, "key": "cloth-patterns:linen", "color": null, "opacity": 0.3, "scale": 1.0}
grid_defaults: {"size": 64, "color": "#000000", "opacity": 0.4, "unit": "m", "amount": 1}
effect: {"kind": "none", "layer": "below", "intensity": 0.6}
cursors: true
player_permissions: {"measure:measure": {"create": true, "shape": true, "color": true, "label": true}, "note": {"create": false, "text": false, "style": false, "font": false, "size": false, "color": false, "align": false}, "paths:path": {"create": false, "shape": true, "style": true, "color": true, "width": true, "spacing": true, "opacity": true, "markers": true, "label": true, "motion": true}, "dice:die": {"create": true, "value": true, "skin": true}, "ping": true, "edit_all": false}
---

# Ruins

## Settings

* Background colour: #1b1d22
* Cloth pattern: off
* Animated effect: none
* Start view: none, the table opens showing everything
* Ghost cursors: on

## Grid

Positions are cells of the table grid: 64 px cells, cell 0,0 at x 0, y 0, counted from an object's top-left corner. New battlemaps get a grid of 64 px = 1 m. A battlemap has its own grid; an object lying on one also shows its cell there.

## Objects

Bottom to top: the map layer, the objects layer, the tokens layer; inside a layer by stacking order. Then the GM info (headings and texts only the game master sees, pinned to a point), top to bottom. A die reads like "dice:die, d20 showing 17, skin dice-skins:bronze": its type, the value it shows and its skin, then its place.

A die lies on the table and shows a value until someone sets or rolls it; it has 4, 6, 8, 10, 12, 20 sides and is for values the group tracks in play, such as counters, countdowns or the rounds left. Place one by writing {"kind": "dice:die", "sides": 6, "value": 3, "position": ...} to the table's object list: sides (default 6), value a whole number from 1 to its sides (default its highest), skin one of the dice skins the list names (default your own). On its document, write "data": {"value": n} to set it and "roll": true to roll it: the server draws the value and open tables show the die tumble; it is no campaign roll and never explodes. The game master sets and rolls every die. A player sets and rolls only unlocked dice they see: those they control (they placed it, or the game master gave it to them on the table) while the table's "player_permissions" has "dice:die": {"value": true}, and every one while "edit_all" is true, whatever "dice:die" says.

### Map layer (1)

* [Crypt](/tables/<table>/objects/<object-1>.md) - map, cell 0,0 (x 0, y 0), 700×490 px, grid 70 px = 1.5 m, fog of war on, fog-styles:plain, 9 m, 0 % explored, locked

### Objects layer (3)

* [Letter](/tables/<table>/objects/<object-2>.md) - note, cell -7,0 (x -400, y 0), 360×120 px, hidden
* [d20 die](/tables/<table>/objects/<object-3>.md) - dice:die, d20 showing 17, skin dice-skins:bronze, cell 12,0 (x 800, y 0), 64×64 px
* [Relic](/tables/<table>/objects/<object-4>.md) - gone:thing, cell -4,-4 (x -200, y -200), 50×50 px

### Tokens layer (1)

* [Hero](/tables/<table>/objects/<object-5>.md) - token, character Player character, cell 2,3 (x 140, y 210), 70×70 px, on map Crypt cell 2,3

### GM info (1)

* [Secret door](/tables/<table>/objects/<object-6>.md) - gminfo:gminfo, icon secret, cell 5,1 (x 334, y 104), 32×32 px, on map Crypt cell 4,1, hidden
