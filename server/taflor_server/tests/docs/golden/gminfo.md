---
type: "table object"
title: "Secret door"
description: "gminfo:gminfo, icon secret, cell 5,1 (x 334, y 104), 32×32 px, on map Crypt cell 4,1, hidden"
resource: "<table-url>"
editable: true
fields: {"name": "The object's name, up to 120 characters.", "locked": "true keeps players and accidental drags from moving it.", "position": "Moves the pin. Like every object, its box's top-left corner goes to the position; the pin marks the centre of its 32 px box. Where the object goes, by its top-left corner: \"auto\" (default, a free spot near the start view), {\"x\": px, \"y\": px}, {\"col\": c, \"row\": r} (a cell of the table grid), {\"near\": \"<object id>\"} (a free spot next to that object) or {\"on\": \"<map id>\", \"col\": c, \"row\": r} (a cell of that battlemap's grid).", "x": "The top-left corner's x in px (instead of position).", "y": "The top-left corner's y in px (instead of position).", "data": "Changes of the object's data, merged key by key: text: the Markdown text the game master reads when opening it, up to 16128 characters; icon: its sigil: info, clue, person, secret, creature, danger; section: true makes it the heading of a part of the table (a chapter, a map) that stays readable zoomed out. The text is the document's body.", "convert_to": "\"note\" turns it into a hidden note whose top-left corner lies 24 px left of and above the pin, sized for the text; icon and section go. Write it alone."}
table: "/tables/<table>.md"
kind: "gminfo:gminfo"
layer: "objects"
cell: [5, 1]
map: {"object": "/tables/<table>/objects/<object-1>.md", "cell": [4, 1]}
x: 334.0
y: 104.0
width: 32.0
height: 32.0
rotation: 0.0
z: 4
hidden: true
locked: false
fogged: false
controlled_by: []
data: {"icon": "secret"}
---

# Secret door

Behind the *tapestry*.
