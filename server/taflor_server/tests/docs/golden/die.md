---
type: "table object"
title: "d20 die"
description: "dice:die, d20 showing 17, skin dice-skins:bronze, cell 12,0 (x 800, y 0), 64×64 px"
resource: "<table-url>"
editable: true
fields: {"name": "The object's name, up to 120 characters.", "hidden": "true hides it from the players, false reveals it.", "locked": "true keeps players and accidental drags from moving it.", "layer": "map, objects, tokens, bottom to top.", "position": "Moves the object, keeping its size. Where the object goes, by its top-left corner: \"auto\" (default, a free spot near the start view), {\"x\": px, \"y\": px}, {\"col\": c, \"row\": r} (a cell of the table grid), {\"near\": \"<object id>\"} (a free spot next to that object) or {\"on\": \"<map id>\", \"col\": c, \"row\": r} (a cell of that battlemap's grid).", "x": "The top-left corner's x in px (instead of position).", "y": "The top-left corner's y in px (instead of position).", "width": "The width in px.", "height": "The height in px.", "rotation": "The rotation in degrees, clockwise around the centre.", "data": "Changes of the object's data, merged key by key: sides: the number of sides: 4, 6, 8, 10, 12, 20; a die with fewer sides keeps its value if it can show it, else it shows its new highest; value: the value it shows, a whole number from 1 to its sides; open tables turn it to that face (write \"roll\": true for a random one); skin: its dice skin: dice-skins:light, dice-skins:dark, dice-skins:wood, dice-skins:obsidian, dice-skins:bronze, dice-skins:jade, dice-skins:pearl, dice-skins:lacquer, dice-skins:frost, dice-skins:galaxy, dice-skins:molten, dice-skins:glass, dice-skins:bone, dice-skins:clockwork, dice-skins:ruby, dice-skins:neon, dice-skins:marble, dice-skins:amethyst, dice-skins:sapphire, dice-skins:gold, dice-skins:stone, dice-skins:aurora, dice-skins:carbon, dice-skins:toxic, dice-skins:parchment, dice-skins:bloodmoon, dice-skins:sakura, dice-skins:tigerseye, dice-skins:opal, dice-skins:malachite, dice-skins:amber, dice-skins:meteorite, dice-skins:titanium, dice-skins:rust, dice-skins:ammonite, dice-skins:honeycomb, dice-skins:dragonscale, dice-skins:sigil, dice-skins:cloisonne, dice-skins:porcelain, dice-skins:kintsugi, dice-skins:circuit, dice-skins:pixel, sea-pack:seaglass, sea-pack:driftwood, sea-pack:doubloon, sea-pack:whalebone, sea-pack:krakenink, sea-pack:coralreef, sea-pack:barnacle, sea-pack:seachart, sea-pack:jollyroger", "roll": "true rolls the die: the server draws its value (1 to its sides), and open tables see it tumble. Like a roll on the table, it is no campaign roll and never explodes."}
table: "/tables/<table>.md"
kind: "dice:die"
layer: "objects"
cell: [12, 0]
x: 800.0
y: 0.0
width: 64.0
height: 64.0
rotation: 0.0
z: 5
hidden: false
locked: false
fogged: false
controlled_by: []
data: {"skin": "dice-skins:bronze", "sides": 20, "value": 17}
---

# d20 die
