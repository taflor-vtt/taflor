---
id: glossary
summary: The terms used throughout Taflor and its documentation, each with a short definition and a link to the page that explains it.
kind: reference
since: 0.1.0
applies_to: pre-release
---

# Glossary { #glossary }

Taflor uses these terms the same way in its screens, its code and this documentation. Each entry
gives a short definition and links to the page that explains the topic. The design specification,
[SPEC.md](https://lorebase.eu/taflor/taflor/src/branch/main/SPEC.md), has the formal definitions.

## Games and tables { #games-and-tables }

### Game { #game }

The unit a group plays in. A game has its members, its tables, its characters and documents, its
system and the plugins it uses. See [Games](using/games.md).

### Table { #table }

One virtual tabletop surface of a game, with the objects on it. A game can have several tables,
for example one per location. See [The table](using/the-table.md).

### Object { #object }

Anything placed on a table: a token, an image, a battlemap, a note, a path, a marker, a
measurement, a die or a 3D object. Every object has an object kind.

### Token { #token }

An object that stands for a character or an NPC. Tokens move on the battlemap's grid, and players
move the tokens they control. See [Tokens](using/tokens.md).

### Character { #character }

A player character or an NPC of a game, with a picture, health and an initiative bonus. Its token
on the table shows its picture and health. See [Characters](using/characters.md).

### NPC { #npc }

A non-player character: a character the game master plays. Players don't see the game's NPCs in
the character list.

### Battlemap { #battlemap }

An image on the table with a grid. Tokens snap to its cells, and distances are measured in its
units. See [Battlemaps](using/battlemaps.md).

### Fog of war { #fog-of-war }

A cover over a battlemap that hides the parts the players' tokens haven't come near yet. See
[Fog of war](using/fog-of-war.md).

### Layer { #layer }

One of the three levels objects lie on: Map, Objects and Tokens. Objects on a higher layer are
drawn above the lower ones.

### GM info { #gm-info }

A pin on the table with text only the game master sees, such as secrets or reminders. See
[Notes](using/notes.md).

### Saved view { #saved-view }

A stored position and zoom of the table. Everyone can keep their own saved views, and the game
master sets the start view everyone sees first. See [Moving around](using/moving-around.md).

### Showcase { #showcase }

A large view of a picture that the game master shows to everyone at the table. See
[Images and media](using/images-and-media.md).

### Library { #library }

A collection of things the game master can add to a table, such as the game's NPCs. See
[Images and media](using/images-and-media.md).

### Dice log { #dice-log }

The game's history of rolls, with who rolled, what and the result. See [Dice](using/dice.md).

### Sheet { #sheet }

The page of a character or document that opens next to the table, for example to change health
or to roll. A system plugin can bring its own sheets.

## Accounts and roles { #accounts-and-roles }

### Member { #member }

A user with a role in a game: game master, player or viewer.

### Game master { #game-master }

The member who runs a game, abbreviated GM. The game master creates tables, places tokens and
maps, and decides what players may do.

### Player { #player }

A member who plays a character. A player moves the tokens they control and rolls dice.

### Viewer { #viewer }

A member who watches a table without changing anything.

### Game account { #game-account }

A user account that can log in to one game only. A game account is created from an invite link
and logs in on its game's own login page. See [Joining a game](using/joining.md).

### Invite link { #invite-link }

A link the game master creates to let people join a game as players or viewers. It can expire and
can be limited to a number of uses.

### Instance admin { #instance-admin }

A user who manages the whole instance: installed plugins, accounts and security settings. See
[Hosting Taflor](hosting/index.md).

## Running an instance { #running-an-instance }

### Instance { #instance }

One running installation of Taflor, with one database and one set of installed plugins.

### Standalone { #standalone }

Taflor running as a server of its own, from its container image or as a Python package, with
accounts, games and characters built in. See [Hosting Taflor](hosting/index.md).

### Preconfigured { #preconfigured }

Taflor running as part of another application, which sets its configuration. A Django project
that embeds Taflor runs it preconfigured. See [Integrating Taflor](integrating/index.md).

### Setup wizard { #setup-wizard }

The screens a new standalone instance shows on its first start, which create the first admin and
set the instance's name and address. It needs the setup token the server writes on first start.

### Operator file { #operator-file }

The file `taflor.toml`, in which the person running the instance fixes settings. A setting fixed
there can't be changed in the management screens.

### Safe mode { #safe-mode }

A way to load a table with only the bundled plugins, or with none, to find a plugin that breaks
it. See [Plugins](hosting/plugins.md).

## Plugins and systems { #plugins-and-systems }

### Plugin { #plugin }

An installable package that adds to Taflor: data, styles, pages or JavaScript, described by a
manifest `table-plugin.json`. Plugins never contain server code. See
[Extending Taflor](extending/index.md).

### Plugin kind { #plugin-kind }

What a plugin is for: `content` (data and pictures), `skin` (a look), `client` (code for the
table) or `system` (the rules of a game).

### Bundled plugin { #bundled-plugin }

A plugin that ships with Taflor and is always on. Much of the table, such as dice, fog looks,
paths and pings, is made of bundled plugins. See
[Bundled plugins](extending/reference/bundled-plugins.md).

### Tier { #tier }

The trust level of a plugin, computed from what it contains: content (T0), skin (T1), iframe (T2)
or module (T3). A server extension counts as T4: Python in the server, which only an instance
admin installs. See [Plugins](hosting/plugins.md#tiers).

### Skin { #skin }

A plugin that changes the look of the table with CSS and fonts. A game uses one skin at a time.

### System { #system }

The rules of a game: its character types, sheets, dice and initiative. A system comes from a
plugin of kind `system`, or from the host. See [Systems](extending/systems.md).

### Document { #document }

A record of a game in Taflor's document store, such as a character of a system or a plugin's
saved state.

### Actor { #actor }

A document that a token can stand for: a character, an NPC, a foe, a vehicle or a pet.

### Object kind { #object-kind }

The type of an object, such as `token`, `image` or `note`. Plugins add their own kinds, named
`<plugin>:<name>`. See [Object kinds](extending/object-kinds.md).

### ctx { #ctx }

The object a plugin's code receives when it starts. It is the plugin's way to add to the table.
See [Plugin API](extending/reference/plugin-api.md).

### Registry { #registry }

A list that plugins add entries to, such as dice skins, marker styles or token frames. See
[Registries](extending/reference/registries.md).

### Hook { #hook }

A named point at which the table calls the plugins that listen for it. See
[Hooks](extending/reference/hooks.md).

### Server extension { #server-extension }

A Django app that extends the server through `taflor_server.api`, available since 1.0. On a standalone
instance an instance admin installs it, and it runs after a restart. See
[Server extensions](extending/server-extensions.md).

## Hosts and integration { #hosts-and-integration }

### Host { #host }

The part of an application that tells Taflor who may do what and where its content comes from:
`TableHost` on the server and `ClientHost` in the browser. The standalone server has its own
host, and an application that embeds Taflor writes one. See
[Integrating Taflor](integrating/index.md).

### Core { #core }

Taflor without any plugin, extension or host code.

### Provider { #provider }

An object of the host that supplies one kind of content, such as tokens, a library, dice rules or
a roll log.

### Token source { #token-source }

A provider that offers the tokens for a table, such as the characters of a game. See
[Token sources](integrating/token-sources.md).

### Capability { #capability }

A named feature a server or table supports, such as `combat`, `fog` or `docs`.

### Host plugin { #host-plugin }

A plugin that an application ships with its host, outside the plugin installer. See
[A host's own plugins](integrating/host-plugins.md).
