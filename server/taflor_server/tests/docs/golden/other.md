---
type: "table object"
title: "Relic"
description: "gone:thing, cell -4,-4 (x -200, y -200), 50×50 px"
resource: "<table-url>"
editable: true
fields: {"name": "The object's name, up to 120 characters.", "hidden": "true hides it from the players, false reveals it.", "locked": "true keeps players and accidental drags from moving it.", "layer": "map, objects, tokens, bottom to top.", "position": "Moves the object, keeping its size. Where the object goes, by its top-left corner: \"auto\" (default, a free spot near the start view), {\"x\": px, \"y\": px}, {\"col\": c, \"row\": r} (a cell of the table grid), {\"near\": \"<object id>\"} (a free spot next to that object) or {\"on\": \"<map id>\", \"col\": c, \"row\": r} (a cell of that battlemap's grid).", "x": "The top-left corner's x in px (instead of position).", "y": "The top-left corner's y in px (instead of position).", "width": "The width in px.", "height": "The height in px.", "rotation": "The rotation in degrees, clockwise around the centre.", "data": "Changes of the object's data, merged key by key: "}
table: "/tables/<table>.md"
kind: "gone:thing"
layer: "objects"
cell: [-4, -4]
x: -200.0
y: -200.0
width: 50.0
height: 50.0
rotation: 0.0
z: 6
hidden: false
locked: false
fogged: false
controlled_by: []
data: {}
---

# Relic
