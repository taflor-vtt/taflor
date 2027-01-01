---
type: "table object"
title: "Crypt"
description: "map, cell 0,0 (x 0, y 0), 700×490 px, grid 70 px = 1.5 m, fog of war on, fog-styles:plain, 9 m, 0 % explored, locked"
resource: "<table-url>"
editable: true
fields: {"name": "The object's name, up to 120 characters.", "hidden": "true hides it from the players, false reveals it.", "locked": "true keeps players and accidental drags from moving it.", "layer": "map, objects, tokens, bottom to top.", "position": "Moves the object, keeping its size. Where the object goes, by its top-left corner: \"auto\" (default, a free spot near the start view), {\"x\": px, \"y\": px}, {\"col\": c, \"row\": r} (a cell of the table grid), {\"near\": \"<object id>\"} (a free spot next to that object) or {\"on\": \"<map id>\", \"col\": c, \"row\": r} (a cell of that battlemap's grid).", "x": "The top-left corner's x in px (instead of position).", "y": "The top-left corner's y in px (instead of position).", "width": "The width in px.", "height": "The height in px.", "rotation": "The rotation in degrees, clockwise around the centre.", "data": "Changes of the object's data, merged key by key: grid: the battlemap grid, changed key by key: enabled (true/false), size (px), offsetX, offsetY (px), color (a colour like #1a2b3c), opacity (0 to 1), unit (m, km, ft or mi), amount (the distance of one cell), snap (true/false, default true: tokens moved onto the map in play snap to its cells); tokens on the map keep their cells; fog: the battlemap's fog of war, changed key by key: enabled (true/false), range (how far a player character's token reveals, in the grid's unit; default 6 cells), style (fog-styles:plain, fog-styles:fog, fog-styles:clouds, fog-styles:darkness, fog-styles:stars, fog-styles:parchment, fog-styles:ink, fog-styles:frost, fog-styles:arcane, fog-styles:static, sea-pack:seachart, sea-pack:deepwater). While it is on, players see only what their characters' tokens explored, and what the GM alone controls stays hidden from them in unexplored fog; it needs the grid; effect: an animated effect over the image: {kind, intensity} or null; imageFrame: a frame around the image by name, or null", "reset_fog": "true explores the battlemap's fog of war afresh: the explored part is cleared, and only what the player characters' tokens on it see now is explored again. Map layer only.", "remove_battlemap": "true makes the battlemap a plain image again: it moves to the bottom of the objects layer and loses its grid, its fog of war and the explored part; the tokens on it stay where they are."}
table: "/tables/<table>.md"
kind: "map"
layer: "map"
cell: [0, 0]
x: 0.0
y: 0.0
width: 700.0
height: 490.0
rotation: 0.0
z: 1
hidden: false
locked: true
fogged: false
grid: {"size": 70.0, "offset": [0.0, 0.0], "unit": "m", "amount": 1.5, "snap": true}
fog: {"enabled": true, "active": true, "style": "fog-styles:plain", "range": 9.0, "unit": "m", "explored": 0}
controlled_by: []
data: {"fog": {"style": "fog-styles:plain", "enabled": true}, "grid": {"size": 70, "unit": "m", "amount": 1.5, "enabled": true}}
---

# Crypt
