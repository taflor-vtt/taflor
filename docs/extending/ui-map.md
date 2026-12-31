---
id: ui-map
summary: "What changes where: pictures of the table with numbered elements (the table itself, the bar, the Add menu, the context menus, the inspector, the settings, the pickers, the dice and a system's characters and sheet), and for each element the registry, mount point, manifest field or host method that adds to it or changes it."
kind: reference
since: 1.6.0
applies_to: pre-release
---

# What changes where { #ui-map }

This page starts from the screen. Each picture shows a part of the table with numbered elements,
and the table below it says what adds to that element or changes it, with a link to the section
that explains how. *The core* means the table itself: such an element changes with Taflor's
releases, and no plugin reaches it.

Most of what you see comes from one of four places:

- a [registry](../glossary.md#registry), which a plugin fills with
  `ctx.registry.<name>.register` or, for some registries, with a data file
  ([Registries](reference/registries.md))
- a mount point of `ctx.ui`: the menus, the bar, the inspector, the settings and the drawer
  ([Menus, the HUD and other mount points](plugins.md#mounts))
- the manifest of a [system](../glossary.md#system): its document types, dice and sheets
  ([Systems](systems.md))
- the [host](../glossary.md#host), the site that runs the table: on the standalone server its
  characters app, on a site with Taflor built in that site ([The host interface](reference/host.md))

The bundled plugins use the same registries and mount points as yours. The markers, the paths, the
dice and the GM info are plugins, which is why they show up in the tables below like the example
plugin lantern does. Most hooks change what the table does, not a place on the screen, so they
get no number here. The dice providers are the exception ([The dice](#dice)), and
[Hooks](reference/hooks.md) lists them all.

The pictures show the standalone server in its default look, with the bundled plugins, the example
plugin [lantern](examples/client.md) and, in the last picture, the example system
[pbta-system](examples/system.md). `scripts/docs-ui-map.sh` takes them again.

## The table { #table }

![The table of the game master, with a battlemap, four tokens, a note, two markers, a path and a die, each element numbered](img/ui-map-table.png)

| # | element | what adds to it or changes it | read more |
|---|---|---|---|
| 1 | the way back and the links beside it | the host's page config: `identity.backUrl`, `identity.backLabel` and `identity.links`. The standalone server's characters app adds *Characters* as a link | [Page config](reference/host.md#page-config) |
| 2 | the table cloth | colour and picture: the game master, in the settings. Pattern: the `clothPatterns` registry, which a content plugin fills with a data file. A table skin may name a default pattern | [Cloth patterns](content-plugins.md#cloth-patterns) |
| 3 | a battlemap | the core draws it. Its animated effect comes from `tableEffects`, its frame from `imageFrames` ([the inspector](#inspector)). A plugin can draw on it, and on images, with `ctx.ui.imageOverlay` | [Registries](reference/registries.md#registries), [Overlays on images and maps](plugins.md#image-overlays) |
| 4 | a token | frame: `tokenFrames`. What is drawn on it, such as a condition: `tokenOverlays`. Name, picture and health: the host's token source, or a system's token mapping | [Token overlays](reference/registries.md#token-overlays), [Token sources](reference/host.md#token-sources), [The token mapping](systems.md#token-mapping) |
| 5 | a note | paper, font and ink: `notePapers`, `noteFonts` and `noteInks`, from a skin or a content plugin. The host may turn its own notation in the text into Markdown | [Inks, papers, fonts and trails](skins.md#note-looks), [Note texts](reference/host.md#note-text) |
| 6 | a position marker | the object kind `markers:marker` of the bundled plugin markers. Its glyph comes from `markerStyles`, which takes data files | [Marker styles](content-plugins.md#marker-styles) |
| 7 | an effect marker | `markerStyles` too, a style of the effect group, with its animation in a skin's stylesheet | [Marker styles](content-plugins.md#marker-styles) |
| 8 | a path | the object kind `paths:path` of the bundled plugin paths. Its styles, motions and end markers come from `pathStyles`, `pathMotions` and `pathMarkers` | [Registries](reference/registries.md#registries) |
| 9 | a die lying on the table | the object kind `dice:die` of the bundled plugin dice, its look from `diceSkins`. A kind of your own works the same way | [Object kinds](object-kinds.md) |
| 10 | the bar | [below](#bar) | |

## The bar { #bar }

![The bar at the bottom of the table, its eleven controls numbered](img/ui-map-bar.png)

| # | element | what adds to it or changes it | read more |
|---|---|---|---|
| 1 | connection status | the core | |
| 2 | presence dots | the core | |
| 3 | *Add* | the core's button. Its entries: [below](#add-menu) | |
| 4 | *Settings* | the core's button. Its tabs: [below](#settings) | |
| 5 | *Dice log* | the core. Its rows: [below](#dice) | |
| 6 | box selection | the core | |
| 7 | *Lantern* | the example plugin lantern: a tool with a `label` gets a button in the group `tools` | [Tools and keys](plugins.md#tools) |
| 8 | *Measure distances* | the ruler, a tool of the bundled plugin measure | [Tools and keys](plugins.md#tools) |
| 9 | *Search GM info* | the bundled plugin gminfo, through `ctx.ui.hud`, in the group `find` | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 10 | *Saved views* | the core | |
| 11 | zoom | the core | |

A plugin's button joins the bar in one of the groups `create`, `settings`, `panels`, `tools` (the
default) and `find`, before the zoom.

## The Add menu { #add-menu }

![The Add menu of a game whose system has characters, its eleven entries numbered](img/ui-map-add-menu.png)

| # | element | what adds to it or changes it | read more |
|---|---|---|---|
| 1 | *Tokens* | the core. It shows while the host offers token sources | [Token sources](reference/host.md#token-sources) |
| 2 | *Objects* | the core. It lists the host's 3D objects (`table_props`). A procedural prop is drawn by an entry of the `props` registry | [`TableHost`](reference/host.md#tablehost), [Registries](reference/registries.md#registries) |
| 3 | *Dice* | the bundled plugin dice, through the Add menu's mount point | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 4 | *Image, audio or video…* | the core. Audio and video are object kinds of the bundled plugin media | [Object kinds](object-kinds.md) |
| 5 | *Note* and *Text* | the core | |
| 6 | *GM info* | the bundled plugin gminfo | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 7 | *Marker…* | the bundled plugin markers | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 8 | *Measurement* | the bundled plugin measure, with `ctx.ui.addMenu.contribute` | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 9 | *Path* | the bundled plugin paths | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 10 | *From the library* | the core. It shows while the host has a library for the table | [Libraries](reference/host.md#libraries) |
| 11 | *New Character* | the system's document types that a player may create, under the heading *Documents* | [Document types](systems.md#types) |

`ctx.ui.addMenu.contribute` puts an entry into one of the groups `pieces`, `content`, `mark` and
`sources`. The fifth group, `documents`, is the core's, for a system's document types.

## The context menus { #context-menu }

![On the left the context menu of the empty table, on the right the context menu of a die, with ten entries numbered](img/ui-map-context-menus.png)

The left menu opens on the empty table, the right one on the die.

| # | element | what adds to it or changes it | read more |
|---|---|---|---|
| 1 | *Place a marker here…* | the bundled plugin markers, for `"table"` in the group `marker` | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 2 | *Add a note here* | the core | |
| 3 | *Gather party tokens here* | the core, in the group `view` | |
| 4 | *Light a lantern here* | the example plugin lantern: `ctx.ui.contextMenu.contribute("table", ...)`, in the default group `plugin` | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 5 | *Roll* | the bundled plugin dice, for `"object"` in the group `dice`. It returns entries only for dice | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 6 | *Place a marker here…* | the bundled plugin markers, for `"object"` | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 7 | *Hide from players* | the core, in the group `visibility` | |
| 8 | *Bring to front* | the core, in the group `arrange` | |
| 9 | *Bring players' view here* | the core, in the group `view` | |
| 10 | *Delete* | the core, in the group `delete`, always last | |

An entry goes into the menu of the empty table (`"table"`), of any object (`"object"`), of two or
more objects (`"selection"`) or of one kind (its id). Its group decides where it stands. The menu's
groups, in order: `sheet`, `dice`, `marker`, `visibility`, `arrange`, `library`, `view`, `combat`,
`light`, `plugin`, `credits`, `showcase`, `delete`.

## The inspector { #inspector }

![On the left the battlemap panel, in the middle the inspector of the battlemap, on the right the inspector of a die, with seven elements numbered](img/ui-map-inspector.png)

The panel on the left and the inspector in the middle open for a selected battlemap, the inspector
on the right for a selected die.

| # | element | what adds to it or changes it | read more |
|---|---|---|---|
| 1 | the battlemap panel | the core: grid, fog of war, distances | |
| 2 | *Fog look* | the `fogStyles` registry | [Registries](reference/registries.md#registries) |
| 3 | name, visibility, lock, layer, order | the core | |
| 4 | *Controlled by* | the core, with the table's players | |
| 5 | *Animated effect* | the `tableEffects` registry, the same effects as the table's | [Registries](reference/registries.md#registries) |
| 6 | *Frame* | the `imageFrames` registry | [Registries](reference/registries.md#registries) |
| 7 | *Die* | the object kind `dice:die`: its `inspector` adds this part, as `ctx.ui.inspector.fieldset` does | [The browser half](object-kinds.md#client) |

A plugin's part comes after the core's, for one kind or for every kind (`"*"`), and shows while
its `mount` says so.

## The settings { #settings }

![Three tabs of the settings: Dice, Appearance and Table, with thirteen elements numbered](img/ui-map-settings.png)

From left to right the tabs *Dice*, *Appearance* and *Table*.

| # | element | what adds to it or changes it | read more |
|---|---|---|---|
| 1 | the tabs | the core's tabs. A plugin's tab comes after them, with `ctx.ui.settings.tab` | [Menus, the HUD and other mount points](plugins.md#mounts) |
| 2 | *Players* | the core, with a fixed list of the core's and the bundled plugins' kinds. What players may do with a plugin's own kind is set by its manifest | [What players may change](object-kinds.md#player-fields) |
| 3 | *Performance* | the core's switches and those a plugin declares in its manifest's `performance` | [Manifest](reference/manifest.md) |
| 4 | *Dice skin* | the `diceSkins` registry. The families are entries of `groups` | [Registries](reference/registries.md#registries) |
| 5 | *Effects* | the `diceEffects` registry. A skin's stylesheet may set their colours | [Dice colours](skins.md#dice-colours) |
| 6 | *Colour* | the core | |
| 7 | *Token frame* | the `tokenFrames` registry | [Registries](reference/registries.md#registries) |
| 8 | *Cursor* | the `cursorStyles` registry | [Registries](reference/registries.md#registries) |
| 9 | *Ping* | the `pingStyles` registry | [Registries](reference/registries.md#registries) |
| 10 | *Movement trail* | the `trails` registry, which takes data files | [Inks, papers, fonts and trails](skins.md#note-looks) |
| 11 | *Table cloth* | the core: the cloth's colour and picture | |
| 12 | *Pattern* | the `clothPatterns` registry, from content plugins and skins | [Cloth patterns](content-plugins.md#cloth-patterns) |
| 13 | *Animated effect* | the `tableEffects` registry. The example plugin lantern adds its glow here | [Registries](reference/registries.md#registries) |

A plugin adds a section of its own to *Appearance* with `ctx.ui.looks.section`: it comes after
*Cursor*, before *Ping* and *Movement trail*.

## The pickers { #pickers }

![The token picker, the marker styles of the group Position and the 3D objects, with five elements numbered](img/ui-map-pickers.png)

From left to right *Add > Tokens*, *Add > Marker…* after choosing *Position*, and *Add > Objects*.

| # | element | what adds to it or changes it | read more |
|---|---|---|---|
| 1 | the filter | the host's token source: its `kinds` | [The picker](../integrating/token-sources.md#picker) |
| 2 | a group | one per kind of the token source | [The picker](../integrating/token-sources.md#picker) |
| 3 | a line with its badges | the token source's `list`. The badges name the player or mark an NPC, and show the initiative bonus | [The picker](../integrating/token-sources.md#picker) |
| 4 | a marker style | the `markerStyles` registry, grouped by its `group` | [Marker styles](content-plugins.md#marker-styles) |
| 5 | a 3D object | the host's props. The candle and the lamp are procedural props of the bundled plugin props-basic, in the `props` registry | [Registries](reference/registries.md#registries) |

The cloth patterns' picker is in the settings ([number 12](#settings)).

## The dice { #dice }

![The dice log with two rolls, the roll field below it and a die on the table, with five elements numbered](img/ui-map-dice.png)

| # | element | what adds to it or changes it | read more |
|---|---|---|---|
| 1 | a die on the table | the object kind `dice:die` of the bundled plugin dice | [Object kinds](object-kinds.md) |
| 2 | a roll in the dice log | the host's dice system rolls and records it. The line under the total comes from the roll's classes or from a plugin's `dice.summary` | [Dice and the roll log](reference/host.md#dice), [In the browser](dice.md#client) |
| 3 | the last rolls | the core. A system's named rolls stand here too ([below](#system)) | |
| 4 | the roll field | the core. What it understands is the game's dice notation: a system's dice spec, or the host's dice system | [Dice notation](reference/dice-notation.md), [On the server](dice.md#dice-system) |
| 5 | *?* | the core: the notation in brief | |

The dice that fly over the table when someone rolls take their look from `diceSkins`, their shapes
from `dieModels` and their effects from `diceEffects`.

## A system's characters and sheet { #system }

![A table of the example system pbta-system: the characters drawer, a token, the dice log and the open sheet, with nine elements numbered](img/ui-map-system.png)

| # | element | what adds to it or changes it | read more |
|---|---|---|---|
| 1 | *Characters* | the host's page config, `host.docs` with `characters`. The drawer lists the actors of the game's system | [Page config](reference/host.md#page-config) |
| 2 | *New Character* | the system's document types that a player may create | [Document types](systems.md#types) |
| 3 | putting a token on the table | the core: the game master places a token of the character | |
| 4 | the sheet | the system's `sheets` in its manifest: a page of the plugin in a sandboxed frame, which talks to the table through the sheet protocol | [Sheets](systems.md#sheets), [The sheet protocol](reference/sheet-protocol.md) |
| 5 | *Access* | the core: who may read and change the character | [A system's characters](../using/characters.md#system-characters) |
| 6 | the token | name and health from the system's token mapping (`token` of the document type) | [The token mapping](systems.md#token-mapping) |
| 7 | the roll in the dice log | the system's dice spec: its classes *Miss*, *Weak hit, at a cost* and *Strong hit* give the line under the total | [Dice](systems.md#dice-spec) |
| 8 | *Act* | a named roll of the system's dice spec (`rolls`) | [Dice](systems.md#dice-spec) |
| 9 | the result card | the core shows it while the dice lie in the tray, with the same line as the dice log | [In the browser](dice.md#client) |

## The look of the whole table { #look }

Every panel, menu and button in these pictures takes its colours, sizes and heading font from the
skin tokens, the core's custom properties. The game master chooses a table skin for the whole game
on its page, and a skin plugin brings it as an entry of the `skins` registry: its tokens, a
stylesheet of its own and default choices for the token frame and the cloth pattern. Inks, papers
and fonts for notes and the movement trails come from skins or content plugins, and an effect
marker needs a skin for its stylesheet.

- [A look for the whole table](skins.md#table-skins) and [Skin tokens](reference/registries.md#skin-tokens)
- [Skin](../using/managing-a-game.md#skin) on the game's page

## Server extensions { #server-extensions }

A server extension adds nothing to the table screen by itself. What players see of it comes from
its plugin, through the registries and mount points above: the clocks of [Your first server
extension](first-server-extension.md#table) are an object kind with entries in its context menu.
On the server an extension adds:

- the server half of object kinds, data-key policies and other entries of the server's
  registries ([The registries](server-extensions.md#registries))
- messages between its plugin and the server ([Messages](server-extensions.md#messages))
- pages of its own below `/x/<id>/` ([URLs and views](server-extensions.md#urls))
- listener hooks for what happens on the server ([Listener hooks](server-extensions.md#hooks))

The instance admin sees every extension on the management screen *Server extensions* ([The
management screen](../hosting/extensions.md#screen)).
