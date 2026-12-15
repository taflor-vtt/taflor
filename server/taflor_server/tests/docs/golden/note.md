---
type: "table object"
title: "Letter"
description: "note, cell -7,0 (x -400, y 0), 360×120 px, hidden"
resource: "<table-url>"
editable: true
fields: {"name": "The object's name, up to 120 characters.", "hidden": "true hides it from the players, false reveals it.", "locked": "true keeps players and accidental drags from moving it.", "layer": "map, objects, tokens, bottom to top.", "position": "Moves the object, keeping its size. Where the object goes, by its top-left corner: \"auto\" (default, a free spot near the start view), {\"x\": px, \"y\": px}, {\"col\": c, \"row\": r} (a cell of the table grid), {\"near\": \"<object id>\"} (a free spot next to that object) or {\"on\": \"<map id>\", \"col\": c, \"row\": r} (a cell of that battlemap's grid).", "x": "The top-left corner's x in px (instead of position).", "y": "The top-left corner's y in px (instead of position).", "width": "The width in px.", "height": "The height in px.", "rotation": "The rotation in degrees, clockwise around the centre.", "data": "Changes of the object's data, merged key by key: text: the note's Markdown text, up to 16128 characters; a text that needs more room grows the box to fit it (a paper note up to 600 px high, which the table makes taller where a longer text needs it, and a label in both directions), a box never shrinks, and a write that gives width or height keeps that size; color: a paper's colour, a colour like #1a2b3c; style: the paper: sea-pack:wanted, sea-pack:logbook, papers:sticky, papers:parchment, papers:tablet, papers:slate, papers:index, papers:letter, papers:typewriter, papers:hologram, label; label is no paper, only the outlined text, to name what lies on a map or picture (size the box to the text); a label without font, size or align shows papers:oldprint, xl and center; font: sea-pack:pirate, papers:default, papers:hand, papers:serif, papers:fantasy, papers:typewriter, papers:chalk, papers:sans, papers:tech, papers:oldprint; size: the text size: s, m, l, xl, 2xl, 3xl, 4xl (s 14 px to 4xl 112 px, scaling with the map; 2xl to 4xl are headings for a room or a region); align: left, center, right, justify; ink: a label's text colour: papers:light, papers:parchment, papers:red, papers:blue, papers:green, papers:black (each is outlined in the opposite tone). The text is the document's body.", "convert_to": "\"gminfo:gminfo\" turns the note into GM info pinned 24 px into it: its name without a trailing (GM) or (SL) is the heading, the text stays, its look and size go. Write it alone."}
table: "/tables/<table>.md"
kind: "note"
layer: "objects"
cell: [-7, 0]
x: -400.0
y: 0.0
width: 360.0
height: 120.0
rotation: 0.0
z: 3
hidden: true
locked: false
fogged: false
controlled_by: []
data: {"style": "papers:parchment"}
---

# Letter

Meet me at the *old mill*.
