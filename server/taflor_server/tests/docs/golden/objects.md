# Objects of Ruins

Objects of the table [Ruins](/tables/<table>.md), positions in cells of its 64 px grid.

Write to this list to create an object. Every kind takes:

* `kind`: What to create; one of the kinds below.
* `name`: The object's name, up to 120 characters (optional).
* `position`: Where the object goes, by its top-left corner: "auto" (default, a free spot near the start view), {"x": px, "y": px}, {"col": c, "row": r} (a cell of the table grid), {"near": "<object id>"} (a free spot next to that object) or {"on": "<map id>", "col": c, "row": r} (a cell of that battlemap's grid).
* `hidden`: true hides the object from the players until the game master reveals it (default false).
* `locked`: true keeps players and accidental drags from moving it (default false).
* `layer`: map, objects or tokens, bottom to top (default: the kind's layer).

### note

A note with a Markdown text, sized to fit it. Its look is optional; without one it is a sticky note.

* `text`: The Markdown text, up to 16128 characters.
* `style`: The paper: sea-pack:wanted, sea-pack:logbook, papers:sticky, papers:parchment, papers:tablet, papers:slate, papers:index, papers:letter, papers:typewriter, papers:hologram, label; label is no paper, only the outlined text, to name what lies on a map or picture (size the box to the text); a label without font, size or align shows papers:oldprint, xl and center.
* `color`: The paper's colour, like #1a2b3c (default: the paper's).
* `font`: The font: sea-pack:pirate, papers:default, papers:hand, papers:serif, papers:fantasy, papers:typewriter, papers:chalk, papers:sans, papers:tech, papers:oldprint.
* `size`: The text size: s, m, l, xl, 2xl, 3xl, 4xl (default m).
* `align`: The alignment: left, center, right, justify.
* `ink`: A label's text colour: papers:light, papers:parchment, papers:red, papers:blue, papers:green, papers:black.

### gminfo:gminfo

GM info: text only the game master sees, such as secrets, background, scene notes or reminders, as a pin with its name as the heading; a click opens its text. Leave out hidden: it is always hidden from the players, and its document doesn't take hidden either. It lies on the objects layer and marks the centre of its box.

* `text`: The Markdown text, up to 16128 characters.
* `icon`: Its sigil: info, clue, person, secret, creature, danger (default info).
* `section`: true makes it the heading of a part of the table, such as a chapter or a map, that stays readable zoomed out (default false).

### paths:path

A line or curve: a route, a river, a connection. Give its shape as nodes; position places the top-left corner of the box around them.

* `nodes` (required): 2 to 200 points, each {"col": c, "row": r} (cells of the table grid, fractions allowed) or {"x": px, "y": px}; only their distances count, so [{"col": 0, "row": 0}, {"col": 4, "row": 2}] is a line 4 cells right and 2 down.
* `smooth`: true curves the line through the nodes (like the pen tool), false (default) draws straight segments.
* `closed`: true joins the last node to the first (default false).
* `style`: paths:solid, paths:dashed, paths:dotted, paths:double, paths:footprints, paths:boots, paths:barefoot, paths:paws, paths:hooves, paths:claws, paths:leaves, paths:petals, paths:pebbles, paths:river, paths:vines, paths:blood, paths:embers, paths:sparkles, paths:runes, paths:chevrons, paths:string, paths:rope, paths:chain, paths:route, paths:stitches, paths:barbed, paths:wagon, paths:lava, paths:ice, paths:lightning, paths:constellation, paths:tentacles, paths:railway, paths:torches, sea-pack:wake, sea-pack:pegleg, sea-pack:rhumbline, sea-pack:current, sea-pack:kelp, sea-pack:net, sea-pack:shipsroute (default paths:solid).
* `color`: A colour like #1a2b3c (default: the style's).
* `width`: The line width in px, 1 to 80 (default: the style's).
* `start`: The start marker: none, paths:arrow, paths:dot, paths:cross, paths:flag, sea-pack:anchor (default none).
* `end`: The end marker: none, paths:arrow, paths:dot, paths:cross, paths:flag, sea-pack:anchor (default none).
* `label`: A text along the path, up to 120 characters.
* `label_side`: above, below (default above).

### dice:die

A die lies on the table and shows a value until someone sets or rolls it; it has 4, 6, 8, 10, 12, 20 sides and is for values the group tracks in play, such as counters, countdowns or the rounds left. It is a square of 64 px whose top-left corner goes to position. On its document, write "data": {"value": n} to set it and "roll": true to roll it: the server draws the value and open tables show the die tumble; it is no campaign roll and never explodes. The game master sets and rolls every die. A player sets and rolls only unlocked dice they see: those they control (they placed it, or the game master gave it to them on the table) while the table's "player_permissions" has "dice:die": {"value": true}, and every one while "edit_all" is true, whatever "dice:die" says.

* `sides`: The number of sides: 4, 6, 8, 10, 12, 20 (default 6).
* `value`: The value it shows, a whole number from 1 to its sides (default: its highest).
* `skin`: Its dice skin (default: your own dice skin): dice-skins:light, dice-skins:dark, dice-skins:wood, dice-skins:obsidian, dice-skins:bronze, dice-skins:jade, dice-skins:pearl, dice-skins:lacquer, dice-skins:frost, dice-skins:galaxy, dice-skins:molten, dice-skins:glass, dice-skins:bone, dice-skins:clockwork, dice-skins:ruby, dice-skins:neon, dice-skins:marble, dice-skins:amethyst, dice-skins:sapphire, dice-skins:gold, dice-skins:stone, dice-skins:aurora, dice-skins:carbon, dice-skins:toxic, dice-skins:parchment, dice-skins:bloodmoon, dice-skins:sakura, dice-skins:tigerseye, dice-skins:opal, dice-skins:malachite, dice-skins:amber, dice-skins:meteorite, dice-skins:titanium, dice-skins:rust, dice-skins:ammonite, dice-skins:honeycomb, dice-skins:dragonscale, dice-skins:sigil, dice-skins:cloisonne, dice-skins:porcelain, dice-skins:kintsugi, dice-skins:circuit, dice-skins:pixel, sea-pack:seaglass, sea-pack:driftwood, sea-pack:doubloon, sea-pack:whalebone, sea-pack:krakenink, sea-pack:coralreef, sea-pack:barnacle, sea-pack:seachart, sea-pack:jollyroger.

### prop

A 3D object of the prop library, named after it. On a battlemap it has its real size in the map's grid, else 64 px. Like tokens, it lands on a map only with {"on": ...}.

* `prop` (required): The prop's identifier as the table's library lists it, such as "lantern".
* `light`: false switches off the light of a prop that gives light (default true).

### image

A picture (JPEG, PNG, WebP or GIF) uploaded as a file: a handout, portrait or scenery on the table. Writing this list doesn't create one: it is made from an uploaded file.

* `width`: Width in px, up to 50000; the height follows the picture. Default: its own size, at most 1024 px on its longest side.

### map

A battlemap (JPEG, PNG, WebP or GIF) uploaded as a file, on the map layer. Tokens on a map with a grid take its cell size; locking it keeps it from being dragged in play, and its fog of war can hide what the party hasn't explored yet. Writing this list doesn't create one: it is made from an uploaded file.

* `width`: Width in px, up to 50000; the height follows the picture. Default: its own size, at most 1024 px on its longest side.
* `columns`: How many cells of the table grid the map is wide, e.g. the squares drawn across the picture: the map becomes that wide and its grid is on, with the table grid's cell size, so tokens fit the squares. Up to 1000; instead of width.
* `grid`: The map's grid, over the table's defaults for new maps: {"enabled": true/false, "size": px per cell, "offset": [x, y] px, "unit": "m", "km", "ft" or "mi", "amount": distance per cell, "color": "#rrggbb", "opacity": 0 to 1, "snap": true/false (default true: tokens moved onto the map in play snap to its cells)}, each optional. Giving it (or columns) turns the grid on unless "enabled" is false; without either the map has none.
* `fog`: The map's fog of war (it needs the grid): {"enabled": true/false, "range": how far a player character's token reveals, in the grid's unit (default 6 cells), "style": fog-styles:plain | fog-styles:fog | fog-styles:clouds | fog-styles:darkness | fog-styles:stars | fog-styles:parchment | fog-styles:ink | fog-styles:frost | fog-styles:arcane | fog-styles:static | sea-pack:seachart | sea-pack:deepwater}, each optional. While it is on, players see only what their characters' tokens explored; tokens of player characters on the map reveal around them at once.

### media:audio

A sound or music (MP3, Ogg, WAV, WebM, M4A, AAC or FLAC) uploaded as a file, as a player the game master starts. Writing this list doesn't create one: it is made from an uploaded file.

* `loop`: true plays it in a loop (default false).
* `volume`: Volume from 0 to 1 (default 0.8).

### media:video

A video (MP4, WebM or Ogg) uploaded as a file, as a player the game master starts. Writing this list doesn't create one: it is made from an uploaded file.

* `loop`: true plays it in a loop (default false).
* `volume`: Volume from 0 to 1 (default 0.8).

## Maps

* [Crypt](/tables/<table>/objects/<object-1>.md) - map, cell 0,0 (x 0, y 0), 700×490 px, grid 70 px = 1.5 m, fog of war on, fog-styles:plain, 9 m, 0 % explored, locked

## Images

Nothing here yet.

## Tokens

* [Hero](/tables/<table>/objects/<object-2>.md) - token, character Player character, cell 2,3 (x 140, y 210), 70×70 px, on map Crypt cell 2,3

## Props

Nothing here yet.

## Notes

* [Letter](/tables/<table>/objects/<object-3>.md) - note, cell -7,0 (x -400, y 0), 360×120 px, hidden

## Paths

Nothing here yet.

## Audio

Nothing here yet.

## Video

Nothing here yet.

## Measures

Nothing here yet.

## Markers

Nothing here yet.

## GM info

* [Secret door](/tables/<table>/objects/<object-4>.md) - gminfo:gminfo, icon secret, cell 5,1 (x 334, y 104), 32×32 px, on map Crypt cell 4,1

## Dice

* [d20 die](/tables/<table>/objects/<object-5>.md) - dice:die, d20 showing 17, skin dice-skins:bronze, cell 12,0 (x 800, y 0), 64×64 px

## Counters

Nothing here yet.

## Other

* [Relic](/tables/<table>/objects/<object-6>.md) - gone:thing, cell -4,-4 (x -200, y -200), 50×50 px
