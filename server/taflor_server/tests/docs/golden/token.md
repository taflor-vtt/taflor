---
type: "table object"
title: "Hero"
description: "token, character Player character, cell 2,3 (x 140, y 210), 70×70 px, on map Crypt cell 2,3"
resource: "<table-url>"
editable: true
fields: {"name": "The object's name, up to 120 characters.", "hidden": "true hides it from the players, false reveals it.", "locked": "true keeps players and accidental drags from moving it.", "layer": "map, objects, tokens, bottom to top.", "position": "Moves the object, keeping its size. Where the object goes, by its top-left corner: \"auto\" (default, a free spot near the start view), {\"x\": px, \"y\": px}, {\"col\": c, \"row\": r} (a cell of the table grid), {\"near\": \"<object id>\"} (a free spot next to that object) or {\"on\": \"<map id>\", \"col\": c, \"row\": r} (a cell of that battlemap's grid).", "x": "The top-left corner's x in px (instead of position).", "y": "The top-left corner's y in px (instead of position).", "width": "The width in px.", "height": "The height in px.", "rotation": "The rotation in degrees, clockwise around the centre.", "data": "Changes of the object's data, merged key by key: border: {color (a colour like #1a2b3c), width, style: solid, double, dashed or glow}; shape: round or square; frame: a frame around the token by name, or null for the frame its player or the game master chose; an unknown name is refused with the names the game knows"}
table: "/tables/<table>.md"
kind: "token"
layer: "tokens"
cell: [2, 3]
map: {"object": "/tables/<table>/objects/<object-1>.md", "cell": [2, 3]}
x: 140.0
y: 210.0
width: 70.0
height: 70.0
rotation: 0.0
z: 2
hidden: false
locked: false
fogged: false
source: {"provider": "fake", "kind": "character", "id": "1", "name": "Player character"}
controlled_by: ["table-player"]
data: {"shape": "round"}
---

# Hero
