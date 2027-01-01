---
id: upgrading
summary: What a host checks and changes when it moves its pin to the next Taflor release, from 0.5 to 0.6, from 0.6 to 0.7, from 0.7 to 0.8, from 0.8 to 0.9, from 0.10 to 0.11, from 0.12 to 1.0, from 1.0 to 1.1, from 1.2 to 1.3, from 1.3 to 1.4, from 1.4 to 1.5, from 1.6 to 1.7, from 1.11 to 1.12 and from 1.12 to 1.13.
kind: how-to
since: 0.6.0
applies_to: pre-release
---

# Upgrading a host { #upgrading }

A host that embeds Taflor pins one release ([Pinning a release](versioning.md#pinning)).
Moving the pin always takes the same steps: read the changelog sections between the two releases,
bump the pin, run `manage.py migrate` and `manage.py collectstatic`. This page adds what a host
checks for each minor release. In the changelog, the entries a host has to look at start with
"Hosts upgrading from X.Y:".

## From 1.12 to 1.13 { #from-1-12 }

### Grids in kilometres and miles { #grid-units-1-13 }

The `unit` of a battlemap's `data.grid` and of a table's `grid_defaults` can be `km` or `mi` now,
next to `m` and `ft`. Existing grids stay as they are. Host code and plugins that read the unit have
to know all four, because code that only asks for `ft` takes kilometres and miles for metres.

A table page that was opened before the update takes the new units for `m` until it is reloaded, and
changing the grid or resizing the map there sets the unit to `m`. An older Taflor refuses an import
that contains a grid in `km` or `mi`, and after a downgrade it reads such a grid as 1 m per cell for
objects.

## From 1.11 to 1.12 { #from-1-11 }

### Plugins' data policies { #data-policies-1-12 }

Plugins keep their own data on objects, under `data.ext.<plugin id>`. Since 1.12 the server
applies the [`dataPolicies`](../extending/reference/manifest.md#data-policies) of a plugin's
manifest: players don't get what a policy keeps for the game master, and writes a policy doesn't
allow are ignored. The part of a plugin the game doesn't load goes to the game master only.

The server can't filter what a host's own code sends. Check these places:

- Code that sends an object or its `data` to players, for example in a page, a message handler or
  a signal receiver, should take it from `api.shape_objects(table, objects, False)`. The model
  has all data.
- `TableHost.extend_object`, `TableHost.note_text` and a server extension's `object_shape` get the
  whole object, and players receive what they return.
- Data the host itself keeps under `data.ext.<id>` reaches players only if the id is the host's
  own or belongs to a server extension or plugin the game uses.

`TableObject.as_dict()` contains no `data.ext` any more unless it is called with `for_gm=True`.

### A plugin's part is an object { #ext-parts-1-12 }

`data.ext.<plugin id>` has to be a JSON object or null. `api.create_object`, `api.update_object` and
`api.create_file_object` refuse a new list, text or number there with `payload.invalid`. Values that
are already stored stay and don't get in the way of other changes, copies and imports.

## From 1.6 to 1.7 { #from-1-6 }

### Paper notes grow with their text { #notes-grow-1-7 }

A paper note whose text needs more room than the note has grows until the whole text shows. It
keeps its top edge and its width, and it never shrinks. Text labels fit their text as before.

A host that sized its notes for one language and one font, such as the notes of a sandbox scene,
can drop the heights it measured per language. Give a note the height it should have at least,
and the table makes it taller where a translation or a wider font needs more room.

The page of whoever may change the note saves the new height, after the note's text, look or size
changed. Every other page, and every page right after it loaded, shows the note grown without
saving it. A note that a host writes through the document interface grows there by an estimate,
up to 600 px, and the table makes it taller where its text needs more.

A paper note also resizes freely now: dragging an edge or a corner changes its width and its
height on their own, with or without ++shift++. Before, it kept its aspect ratio unless ++shift++
was held, so a note made lower got narrower too and then grew tall again with its text.

For plugin kinds, `afterResize` now also runs when a resize changed only the height, not only the
width. A kind's new optional field `freeResize: true` makes it resize freely like a note ([Object
kinds](../extending/object-kinds.md#client)).

## From 1.4 to 1.5 { #from-1-4 }

### The official registry { #registry-1-5 }

The official index at `https://taflor.org/registry/index.json` is no longer signed, and Taflor
1.5 reads it unsigned, like any other catalogue in `plugins.catalogs`. Taflor 1.2 to 1.4 refuse
it, so a host offers nothing from the registry until it moves to 1.5. A host that sets
`TABLE_REGISTRY_KEYS` requires a signature, which the index doesn't have now, so leave the
setting out. Server extensions no longer install from the registry (`registry:<id>`). A host
installs its extensions as Python packages anyway, so this changes nothing for it.

A block from a catalogue no longer switches a plugin off, `malware` included. The plugin keeps
running where it is on, new installs and new games refuse it, and the admin and the game masters
see a warning. The server message `plugins.changed` stays in the protocol schema, and no server
sends it.

### Migrations { #migrations-1-5 }

`manage.py migrate` runs `table.0018_drop_switched_off`. Before it drops
`PluginRecord.switched_off`, it removes the pin of every plugin that 1.2 to 1.4 switched off as
malware from the games it was switched off in, as "Disable everywhere" does, so it stays off.
A game master or the admin can switch it on again once no catalogue blocks it.

## From 1.3 to 1.4 { #from-1-3 }

### The server API is 1.2.0 { #api-1-2 }

`api.API_VERSION` is `"1.2.0"`. An extension that needs what 1.2 adds names the range
`>=1.2,<2`. What is new:

- `api.rename_source(ref, name, *, old=None)` gives the tokens of a renamed source the new name
  ([Keeping tables in step with the host](../extending/reference/server-api.md#sync)). A token
  numbered after the old name keeps its number, every other token gets the new name, one the GM
  gave it by hand included. A host whose provider's sources can be renamed calls it where it
  called `api.object_changed` for a new name. Without it, its tokens keep the name they were
  placed with, as before.
- The document store's `Change` has `old_name`, the name before a change that renamed the
  document.

### The table's Characters drawer { #characters-drawer-1-4 }

A table with the capability `docs` can have a *Characters* button beside the way back. It opens a
drawer with the actors of the game's system that the user may read, a *New …* button for each
actor subtype they may create, and for the GM a button that places a token of one
([Host reference](../extending/reference/host.md), `host.docs`). It is off unless your
`page_config` returns `{"host": {"docs": {"characters": True}}}`, so a host with a characters page
of its own changes nothing. A host that switches it on should leave its own "Characters" link out
of `identity.links` for such a game, or the bar shows both. The standalone server does this for a
game whose system has actor types.

## From 1.2 to 1.3 { #from-1-2 }

### A game's management screens { #game-screens-1-3 }

A game's screens (its plugins, skin, system, documents, export and archive) have a layout of their
own: the game's name, the way back to the game (`TableHost.game_url`, else the *Games* list) and
the tabs *Settings* and *Documents*, without the management tabs. A host that mounts only
`manage.urls` changes nothing: the screens stay at `games/g/<key>/` below its management path and
show the new layout there.

`taflor_server.manage.games.urls` is new. It mounts the same screens under the game's own address,
as the standalone server does at `/g/<key>/manage/`, and the core's links to them then lead there
([The management screens](../extending/reference/host.md#manage)). A host that mounts it as well as
`manage.urls` has two working addresses for each screen, since `manage.urls` doesn't redirect. To
send the old addresses to the new ones, put permanent redirects of your own before
`include("taflor_server.manage.urls")`, as the standalone server does.

## From 1.0 to 1.1 { #from-1-0 }

1.1 adds to the server API and changes nothing a host relies on. Run `manage.py migrate` and
`collectstatic` as always. The new methods are optional, and a host without them works as it did
with 1.0. Check your notes for links to other hosts (the last section), and the two new 3D objects
(the migrations): those are the only changes a host may notice.

### Migrations { #migrations-1-1 }

`manage.py migrate` runs `table.0015_game_cover_played`. It adds three fields to `Game`: `cover`,
a picture of the game's own, `cover_art`, one of the default covers, and `played_at`, when a
member last came to one of its tables. It gives every existing game a default cover, in turn in
the order the games were made, and `api.create_game` does the same for a new game. The table's
socket stamps `played_at` when a member joins, at most once in five minutes per game. A host that
doesn't show covers can ignore the fields.

`table.0016_builtin_props` adds two `TableProp` rows, switched on: `candle` and `table-lamp`, the
meshes the bundled plugin props-basic builds. It skips a mesh that a prop builds already, and an
identifier that is taken. Your tables offer them unless `TableHost.table_props` leaves them out,
or an admin switches them off or deletes them.

### The server API is 1.1.0 { #api-1-1 }

`api.API_VERSION` is `"1.1.0"`. An extension that needs what 1.1 adds names the range
`>=1.1,<2`. What is new:

- `TableHost.empty_hints(request, table, role)` gives the texts and links of empty pickers, for
  the GM and for the players. The page config carries them as `host.hints`
  ([Hints in empty pickers](../extending/reference/host.md#empty-hints)). The default, `{}`,
  keeps the pickers' own texts.
- `TableHost.note_text(table, obj, text, for_gm)` returns the Markdown the table shows for a note
  or GM info, in place of `data.text`. The stored text stays as typed, and the core renders the
  result with the same sanitiser as any note
  ([Note texts](../extending/reference/host.md#note-text)). When something the method reads changes,
  `api.object_changed(obj)` sends the object again.
- `TableHost.new_game_url(request)` names the host's own *New game* page. The management screen
  *Games* then links it, and refuses its own form. `TableHost.game_url(request, game)` names the
  host's page of a game, which the game's management screen links as the way back. Both return
  None by default, which keeps the screens as they were.
- `TableHost.display_name(user, table=None)` gives the name people see for a user: with a
  table, for its presence list, pings, rulers, cursors and the table documents' `controlled_by`,
  without one for the audit log, which keeps it as the row's actor name. The default is the
  username, as 1.0 showed it ([TableHost](../extending/reference/host.md#tablehost)).
- `api.SpecSystem` and `api.SpecPlan` roll by a declarative dice spec, as the core does for a
  system plugin's `dice`. A host subclasses `SpecSystem` to add a rule of its own and keeps the
  roll field's check in the browser
  ([Declarative dice](../extending/reference/server-api.md#spec-dice), [Dice](dice.md)).

### Links in notes { #note-links-1-1 }

The sanitiser of note and GM info texts is stricter. A link keeps its target only with `http`,
`https` or `mailto`, or without a scheme on the same site, such as `/wiki/page/`. A link to another
host without a scheme, `//example.org/`, is no longer a link, also when character references such
as `&#47;` or control characters hide the slashes or the scheme. Links open with
`rel="noopener noreferrer"` now, where 1.0 sent only `noopener`. If your notes, or the text your
`note_text` returns, link to another site, write the full `https://` address.

## From 0.12 to 1.0 { #from-0-12 }

1.0 brings server extensions: Django apps that add to the server through `taflor_server.api`,
in a host as on a standalone instance ([Server extensions](../extending/server-extensions.md)).
A host without extensions runs as before. Run `manage.py migrate` and `collectstatic` as always,
and check your overrides of `token_provider`, `resolve` and `policies` (the second section).
That section is the only one a host may have to act on.

### Migrations { #migrations-1-0 }

`manage.py migrate` adds one empty table, `table.0014_extension_records` (ExtensionRecord). Only
the standalone server writes it, with the extensions it installed, so in a host it stays empty.
`taflor_standalone.0004` (ExternalIdentity, the logins at OIDC providers) belongs to the
standalone server's own app, `taflor_server.standalone`, which only the standalone settings
install. A host doesn't run it.

### Token providers from extensions { #extension-providers }

Extensions register token source providers and library providers in `api.registry`. A table lists
the host's first, then those of the extensions enabled for its game, and leaves out an
extension's provider whose id the host already has. Libraries need nothing from you: the core
merges them after `library_providers`.

For tokens, the core finds a provider through `DefaultHost.token_provider(table, provider_id)` and
`DefaultHost.resolve(table, ref)`, and the data-key policies through `DefaultHost.policies(table)`.
All three now merge the extensions' providers. If you override one of them, fall back to `super()`
for the ids you don't handle yourself:

```python
def token_provider(self, table, provider_id):
    if provider_id == "phasesix":
        return self.characters
    return super().token_provider(table, provider_id)
```

Without that, the extensions' tokens are listed in the picker but don't resolve at your tables. A
host that only implements `token_providers` gets the merge without changes.

An override that doesn't call `super()` finds the provider in the merged list itself, with
`api.registry.token_providers_for(table, self)`: your `token_providers(table)`, then the
extensions' providers enabled for the table's game. `api.registry.library_providers_for(table,
self)` does the same for libraries, for code of your own that looks up a library. Both take the
host as an optional second argument, the configured host without it.

```python
def token_provider(self, table, provider_id):
    for provider in api.registry.token_providers_for(table, self):
        if provider.id == provider_id:
            return provider
    return None
```

### Dice: your own system stays yours { #dice-1-0 }

An extension of a system plugin may register the Python form of its dice in
`api.registry.dice_systems` (SPEC §8.5). `DefaultHost.dice_system` gives it for a game whose
`Game.system` is that plugin, in place of the plugin's declarative `dice`. A host that overrides
`dice_system` keeps its own dice. One that falls back to `super()` gets the extension's for those
games.

### The registries replace private functions { #registries }

`api.registry` holds what an extension adds: object kinds, object shapes, data-key policies,
capabilities, document kinds, token and library providers, dice systems, login methods and
namespaced messages ([Server API](../extending/reference/server-api.md#registry)). Each entry
names its extension. The private functions they replace are gone: `register` of
`taflor_server.data_policies` and `register_object_kind` of `taflor_server.protocol`. They were
never exported from `taflor_server.api`, so a host that kept to the API didn't call them. A
host that did registers through `api.registry` now, from a server extension of its own.

`api.API_VERSION` is the server API's version, `"1.0.0"`. An extension names the range it works
with, and from 1.0 on the API follows the rules of [Versioning](versioning.md).

### Listener hooks and extension_enabled { #hooks-1-0 }

`api.hooks` has Django signals that the core sends after a change commits: tables and objects
created, changed and deleted, combat changes, recorded rolls, document changes and users joining
a table ([Listener hooks](../extending/reference/server-api.md#hooks)). They fire for your tables
too, also for changes your host makes through `api`. A receiver can't change or stop anything.

The signals come from every game. `api.extension_enabled(table, extension_id)` says whether an
extension counts in a table's game, so the receiver of an extension with a `plugin` asks it
first.

### Namespaced messages { #messages-1-0 }

Plugins talk through messages `x.<id>.<name>` (`ctx.messages`), your host's own plugins included.
A `relay` needs no server code: the plugin declares it in its manifest, and the server passes it
on to the table, the game masters or the others. A `command` needs a handler, which an extension
registers in `api.registry.messages` ([Messages](../extending/server-extensions.md#messages)). The
server checks the role, the rate and the payload's schema, and answers with `message.done`.

A handler runs with the operations of `api`, which act as the game master. `api.get_object` also
returns hidden objects, so a command that players may send treats an object with
`hidden_from_players` as unknown (`object.unknown`), as the socket does. The table's `state` lists
the extensions enabled for its game in `extensions`.

### Extensions in a host { #extensions-in-a-host }

The server reads the descriptor `table_extension` of every app in `INSTALLED_APPS` at the start,
checks its `api` range and `protocol` list, and mounts the URLs of each active extension at
`x/<id>/` below Taflor's URLs. In a host, you add an extension to `INSTALLED_APPS` yourself and run
its migrations. `taflor extension install` and the *Server extensions* screen belong to the
standalone server.

`api.registry.auth_methods` holds the login methods of extensions. The standalone server's login
pages offer them. A host's login is its own, and the registry doesn't change it. The method ids
`password`, `game-account`, `host-session` and `oidc:<name>` are reserved for the host.

## From 0.10 to 0.11 { #from-0-10 }

0.11 brings system plugins, the document store and the sheet protocol v1. All three are opt-in for
a host. Run `manage.py migrate` and `collectstatic` as always, and check whether your dice read the
roll's context (the first section). That section is the only one a host has to act on.

### Your dice get the sender's context { #roll-context }

The socket's `roll` takes `context`, and the core passes it on to `DiceSystem.evaluate`. In 0.10
`evaluate` always got `{}`. Now it gets what the sender put in `context`, plus
`context["taflor"] = {"actor", "token"}`, which the server checked. Every other key comes from the
player's browser. A dice system that reads a value such as a minimum from the context must look it
up itself for table rolls, for example from the actor in `context["taflor"]["actor"]`, or ignore
it. Initiative rolls and `api.broadcast_roll` still pass `{}`.

Refused rolls now count towards the roll limit.

### Migrations { #migrations-0-11 }

`manage.py migrate` adds five empty tables: `table.0007_documents` (Document, DocumentAccess,
DocumentMigration), `table.0008_roll_records` (RollRecord) and `table.0009_game_import_jobs`
(GameImportJob). The admin shows the new models read-only.

`table.0010_fog_long_objects` is the only one that touches existing rows. Fog of war now hides
every object but tokens and dice as soon as any part of it reaches into unexplored fog, where 0.10
went by the object's centre ([Fog of war](../using/fog-of-war.md#hiding)). The migration sets
`TableObject.fogged` once for the objects the new rule hides, table by table and only on tables
with fog. It changes no other column and has no reverse.

### Dice from system plugins and the core's roll log { #declarative-dice }

`manage.py migrate` adds `RollRecord` (migration `table.0008`), the core's roll log. The core
writes there only when your `roll_log` returns `api.rolls.record_log()`. A host with its own log,
or one whose `roll_log` returns None, gets no rows and no extra query per roll.

`DefaultHost.dice_system` used to return None. It now returns the declarative dice of the game's
system plugin when `Game.system` is the id of a plugin of kind `system` in the game's lock. For
any other value it still returns None, also when a client plugin has that id. A host that
overrides `dice_system` keeps its own dice. If you store your own system's id in `Game.system`,
nothing changes for you.

The core cuts a `description` longer than 2,000 characters that you pass to
`api.broadcast_roll` or `api.broadcast_game_roll`, so a long text field from a sheet no longer
breaks the `dice.rolled` schema.

### Sheets: the protocol v1 is opt-in { #sheets-v1 }

`host.sheets` keeps its four keys (`character`, `foe`, `pet`, `vehicle`) and `origins`, and host
sheets stay unsandboxed frames of your own origin. The table opens your sources as in 0.10:
characters and NPCs by their source, foes, pets and vehicles by their token.

The table sends the sheet protocol's `hello` to a host frame only when `host.sheets` has
`"v1": True`. Without it, your pages get the legacy `table-panel-*` messages as before, and the
10-second fallback stays. With it, a page that answers `ready` gets a v1 `refresh` instead of
`table-panel-refresh`, and may send v1 `key`, `notice`, `portrait` and `roll.request`. A frame
opened for a token then gets `refresh` on every change of that token's data outside `data.ext`,
throttled to 250 ms, not only on `health` and `protection_used`. Expect more reloads of a page
that shows status effects or other token data. Turn it on once you have checked your pages on a
staging instance.

`host.sheets.kinds` is new and optional: sheets by provider and kind, for sources beyond the four
keys ([Sheets and rolls](sheets-and-rolls.md#protocol-v1)).

### Documents and the `docs` provider are opt-in { #documents-opt-in }

The document store is there, but `DefaultHost` offers neither the capability `docs` nor the `docs`
token provider. Nothing changes for a host until its `table_capabilities` adds `docs` and its
`token_providers` adds `api.documents.provider()`. The new routes `/api/v2/tables/<id>/docs/...`
come with `taflor_server.urls` and answer 404 `capability.missing` without `docs`. If you turn them
on, serve the media folder `docs/<game>/` as you serve `table/`, and give a user the same role on
every table of a game, because document changes fan out per game. `TABLE_DOCUMENTS` changes the
limits.

`api.docs` (the Markdown documents for a host's MCP) and its URL patterns are unchanged. The store
is `api.documents`.

### `Game.system` stays yours { #game-system }

`Game.system` is a free id. Only a plugin of kind `system` with that id in the game's lock supplies
types, dice and sheets. Your own id, such as `phasesix`, stays as it is, nothing rewrites it, and a
client plugin with the same id is chosen as before. A host's `dice_system` still comes first.

### Export and import are off { #game-transfer }

`TableHost.game_transfer()` is new and returns `"none"` in `DefaultHost`. The export and import
pages live in the management screens and the standalone command line, not in
`taflor_server.urls` ([Game export and import](game-transfer.md)).

### Client plugins need no rebuild { #plugins-0-11 }

The plugin API stays 1.0, the table protocol 3 and the manifest version 2. The hooks `dice.classify`
and `dice.summary`, the registries `diceSystems` and `tokenOverlays`, and `ctx.plugin.t` are
unchanged, so a bundle built against 0.10 runs as it is. The bundled `standard` is now a system
plugin without code. That matters only to pages without a server.

## From 0.8 to 0.9 { #from-0-8 }

0.9.0 brings plugin installs, a lock per game and the management screens, and it enforces the
table page's Content Security Policy. It also removes what the core drew for PhaseSix alone, as
announced with 0.8.0. Run `manage.py migrate` as always: it adds the install and audit tables and
`Game.archived_at`, and changes no existing game.

### Check the enforced Content Security Policy { #csp-enforce }

`TABLE_CSP` now defaults to `"enforce"`: the table page sends `Content-Security-Policy`, and
browsers block what it doesn't allow and report it. Up to 0.8 the default was `"report-only"`. If
your page loads scripts, styles, fonts or images from an origin the policy doesn't name, it breaks
now. Static files and uploads on another origin are fine when `STATIC_URL` and `MEDIA_URL` are
absolute, or with `TABLE_STATIC_ORIGIN` and `TABLE_MEDIA_ORIGIN`
([Settings](../extending/reference/host.md#settings)).

Look at the CSP reports in your log under 0.8 first, or after the upgrade. To switch back while you
fix an origin, set `TABLE_CSP = "report-only"`. It is a settings change and needs no new code.

### Each game has its own plugin lock { #game-lock }

The plugins a table loads now come from its game's lock (SPEC §7.4). A game stores only what
differs from the bundled set, in `Game.settings["plugins"]`, and a game that stores nothing loads
the bundled plugins as before, with no extra query. Your games need no data migration. If your
host writes `Game.settings` itself, keep the `plugins` key as it is. GMs switch plugins on and off
for their game on the management screens.

### Decide what may be installed { #table-plugins }

Installs are off unless you allow them. Without `TABLE_PLUGINS`, a preconfigured host allows only
bundled plugins: nobody can install anything, game masters included, and never a module plugin
with its own JavaScript. To allow installs, set `TABLE_PLUGINS` to a dict in the shape of
`taflor.toml`'s `[plugins]` and `[security]` tables, or to the dotted path of a callable that
returns one ([Settings](../extending/reference/host.md#settings-not-stable), SPEC §10.10):

```python
TABLE_PLUGINS = {
    "plugins": {
        "sources": ["bundled", "catalog"],
        "catalogs": ["https://plugins.example.org/index.json"],
        "gm_may_install": ["content"],
    },
}
```

An unknown key or a value of the wrong type stops the start.

### Mount the management screens { #manage-urls }

Plugin installs, the games' plugins, the audit log and the dashboard live in
`taflor_server.manage`, a package of views without models. Mount it under a path of your choice:

```python
path("manage/", include("taflor_server.manage.urls")),
```

The pages need an instance admin (a superuser or the permission `table.manage_instance`), or a
GM for the screens of their games. They load no plugins, so they keep working in safe mode.

### Schedule two commands { #scheduled-commands }

The standalone server runs these at every start. A host runs them from its own scheduler:

- `manage.py taflor_audit_prune` deletes audit rows older than 365 days (`--days` sets another
  limit). Daily is enough.
- `manage.py taflor_plugins_preinstall` installs the plugins of the policy's `preinstalled` list
  that aren't installed yet. Run it after `migrate` on each deploy. It skips what is there and
  logs a failure without stopping.

### Archived games { #archived-games }

`Game` has a new field, `archived_at`. `api.archive_game(game)` sets it: the game's tables don't
open, its open sockets close, and its lock, tables and documents stay until
`api.restore_game(game)`. If your host lists games, you may want to hide or mark archived ones.

### Draw your token details in your own plugin { #token-overlays }

Breaking for hosts that relied on them: the core no longer draws the civic stars above a token
(`data.civic`) or the status effect discs down its right edge (`data.status_effects`), and the
GM's two switches for them ("Players see civic stars", "Players see status effects") are gone
with them. A table without plugins shows a token's picture, name and health bar only. Your data
and its policies stay as they are: the server still keeps a key from players while its
`hidden_by` switch is on.

To show them again, register a token overlay for each key in a plugin of your own and ship it
with your host ([Shipping a host's own plugins](host-plugins.md)). Give each overlay the `key` it
draws and the `hiddenBy` switch of its policy: the GM then gets the "Players see <label>" switch
back, and sees the overlay dimmed while it is on
([Token overlays](../extending/reference/registries.md#token-overlays)). Your plugin brings its own
CSS, icons and texts, in every language you offer. The stand-in host's test plugin in the
repository, `server/taflor_server/testing/standin/table_plugins/standin-marks/`, draws both the way
the core used to, if you want a start.

### Send badges, the only picker badges left { #picker-badges-only }

Breaking for hosts that still send them: `SourceEntry` has no `role`, `role_display` and `tier`
any more, so a provider that passes them gets a `TypeError`. Send a foe's role and tier as
`badges` instead, as [the 0.8 section](#picker-badges) shows. The `/sources/` answer no longer
has the three fields, and the picker draws only `badges`.

## From 0.7 to 0.8 { #from-0-7 }

### Send picker badges instead of role and tier { #picker-badges }

The token picker draws badges a host sends, `SourceEntry.badges`, a list of
`SourceBadge(label, title="", meter=None)`. The core knows no roles or tiers any more: the host
names the badge and translates it, and a meter `(value, max)` becomes `max` rising bars with
`value` filled. A foe's role and tier become two badges:

```python
from taflor_server.host import SourceBadge, SourceEntry

SourceEntry(
    ref=ref,
    name=foe.name,
    badges=(
        SourceBadge(foe.get_role_display()),
        SourceBadge(
            _("Tier {tier}").format(tier=foe.tier),
            title=_("Tier {tier} of {max}").format(tier=foe.tier, max=4),
            meter=(foe.tier, 4),
        ),
    ),
)
```

`role`, `role_display` and `tier` are deprecated since 0.8.0, and 0.9.0 removes them
([From 0.8 to 0.9](#picker-badges-only)). On 0.8 the picker still draws them as before for an
entry without `badges`, so a provider that sends them keeps its badges. An entry with `badges`
shows only those. Screen readers hear the tier badge by its title, "Tier 2 of 4". A label or title
longer than 60 characters, an empty label, or a meter outside 1 to 10 bars leaves the badge out of
the picker, with a warning in the server's log.

### Leave initiative to the combat if it is costly { #lazy-initiative }

Optional. A provider whose `SourceRecord.initiative` costs queries can leave it None in `resolve`
and answer it through the new `initiative(table, ref)`, which the core asks only when a token
joins the combat or rolls initiative. A table's state then resolves each source without it.
Keep the method quick: it runs on the thread every table's socket messages wait for. A provider
that keeps filling `initiative` in `resolve` changes nothing
([Host interface](../extending/reference/host.md)).

## From 0.6 to 0.7 { #from-0-6 }

0.7.0 breaks nothing a host relies on. It has no new migration, the protocol stays at 3 and
the page config at version 1, and everything new is optional: one `LibraryProvider` method, new
`api` functions and a few optional fields. A host bumps the pin, runs `migrate` and
`collectstatic`, and checks its skin's `defaults` if it has a skin with them.

### Skins fill in what nobody chose { #skin-defaults }

The table page now applies a skin's `defaults`. Its token frame goes on the tokens of members who
chose no frame, and its cloth pattern on a table whose pattern was never set. A choice made on
purpose wins, the core's own frame and pattern included. If your skin has `defaults`, check that
they name the frame and pattern by their full id (`token-frames:rivets`,
`cloth-patterns:planks`). A bare id that matches nothing applies nothing and logs a console warning.

To tell a choice from a gap, the server marks what is unset. Both fields are optional additions
to protocol v3, and a client that ignores them counts every value as chosen:

| field | what it lists |
|---|---|
| `looks.frames_unset` | the users in `looks.frames` who chose no token frame |
| `settings.unset` | the table settings never set, as `pattern.<key>` |

A pattern change now stores only the keys it names, from a client and from `api.update_table`
alike. So pass only the pattern keys you mean to set, and the skin fills in the rest. A table
whose pattern was changed before 0.7.0 stored every key, so it keeps its pattern under any skin.

### Use what is new where it helps { #new-in-0-7 }

- Many objects at once: `api.create_objects(table, specs, *, user=None)` creates them all or
  none, each spec checked as `api.create_object` checks it. A refused spec raises a
  `ProtocolError` with its `index`. Use it to seed a campaign table instead of a loop of
  `create_object` calls ([Operations](../extending/reference/server-api.md#operations)).
- The combat tracker: `api.add_combatant`, `api.set_initiative` and `api.remove_combatant` change
  a table's combat as the game master's tracker does, for example for a sheet that sends a
  pet into combat. Add every token first and set the initiatives after, because the combat begins as
  soon as every combatant has one ([Combat](../extending/reference/server-api.md#combat)).
- Kept after a reload: the optional `LibraryProvider.kept(table, object_ids)` says what the
  library kept of the table's objects, `{object_id: kept}` with what `keep_as` returned for each.
  The GM's table then shows "Kept as" after a reload too. The core asks it once per load of the
  GM's page, so answer it with one query.
- Syncing: `api.sync_source` writes the tokens it changes with one `UPDATE`, however many tables
  link the source. Nothing changes for the caller.

### What a host may notice { #notice-0-7 }

- An upload's `data` now keeps to the data-key policies as a game master's patch does: a key
  without a policy is refused, a key only the server writes is dropped. `api.create_file_object`
  writes a host's data as before.
- A library entry's `label` loses its surrounding spaces, and a blank one is left out, so the
  picker shows the entry's kind.

## From 0.5 to 0.6 { #from-0-5 }

0.6.0 breaks nothing a host relies on. It has no new migration, the protocol stays at 3 and the
page config at version 1, and everything new in `taflor_server.host` is optional with a default
in `DefaultHost`. A host that only uses `taflor_server.api` and the host interface bumps the pin
and runs `collectstatic`. Behaviour did change in a few places, though, and three of them need a
look at the host's code: the token picker's search and filters, private imports, and files the
host removes itself. A host that changes several tables in one transaction checks its lock order,
and the page config's links take only paths and http(s) URLs.

### Check your token source provider { #provider-filters }

The GM's token picker no longer filters the list in the browser. It sends the search text, the
chosen kind and that kind's filters to `/sources/`, and `TokenSourceProvider.list(table, user,
query, kind, filters)` has to apply them. A provider that ignored `query`, `kind` or `filters`
because the picker narrowed its list anyway now shows every source whatever the GM types. With
a kind, the core asks only the providers whose `kinds(table)` list it, so `list` never gets a kind
of another provider: it gets one of its own kinds or None, and still has to apply it.

The picker also shows more of each source, from new optional `SourceEntry` fields:

| field | shown as |
|---|---|
| `type` | text under the name, e.g. a foe's creature type |
| `role`, `role_display` | a badge with the role's name |
| `tier` | a tier badge |
| `health` | `(value, max)`, the health under the name |

A provider that wrote role and tier into `detail` moves them to these fields. The kinds come
from `kinds(table)` as before: their `label` is the heading, a new `group` starts a new section,
and each kind's `filters` become selects (or a text field for a filter without choices).

### Move private imports to `taflor_server.api` { #private-imports }

Everything outside `taflor_server.api` and `taflor_server.host` is private. In 0.6.0 the API
exports what hosts used to import from elsewhere
([Server API](../extending/reference/server-api.md)):

| instead of | use |
|---|---|
| `operations.create_object(...)`, `update_object`, `delete_object` and the other operations | `api.create_object(...)` and the rest of [the operations](../extending/reference/server-api.md#operations) |
| `TableObject.KIND_TOKEN`, `KIND_IMAGE`, ... | `api.KIND_TOKEN`, `api.KIND_IMAGE`, ... |
| `obj.source_ref` | `api.source_of(obj)` |
| `TableObject.objects.filter(source=...)` | `api.objects_with_source(ref, table=None)` |
| a query over `source` for many sources (a game's foe tokens, a set of ids) | `api.objects_with_sources(provider, kind=None, ids=None, *, games=None, tables=None)` |
| `Table.objects.filter(game=...)` | `api.tables(games)` |
| `Game.objects.create(...)` | `api.create_game(key, name, *, system="")`, e.g. `api.create_game(key, name, system="phasesix")` |
| `Game.objects.filter(...).update(name=...)`, `public_view=...` | `api.update_game(game, *, name=None, public_view=None)`, names at most `api.GAME_NAME_MAX_LENGTH` (128) characters |
| `obj.controlled_by.all()` to read who controls it | `obj.controller_ids()`, the user ids, sorted |
| `obj.controlled_by.set(users)` | `api.update_object(table, obj.pk, {"controlled_by": [user ids]})`, which checks the ids against the table's members and moves the fog |
| `TableObject.objects.select_for_update()` on a row to serialise a change | `api.table_lock(table)` |

Foreign keys to the table's models stay as they are, named by label (`"table.Game"`,
`"table.TableObject"`). [What a host may read](../extending/reference/server-api.md#stable-fields)
lists the model fields that are stable, now with `created_at`, `modified_at` and
`TableObject.created_by`.

A host that built the config of a preview or a sandbox page from private modules switches to
`api.offline_config` and `api.preview_config` ([Pages without a socket](#offline-pages-hosts)).

Two operations refuse more than the private functions of 0.5 did. `api.create_object` refuses a
kind the table doesn't offer, as the socket does: a die on a table without the `dice` capability
raises `ProtocolError` with the code `capability.missing`. `api.keep_from_table` refuses an object
of another table. `api.create_object` and `api.update_object` act as the server for the
data-key policies, so they write keys with `writable_by="server"` (a foe's spent protection),
which no client patch may write, the game master's included.

### Drop your own file cleanup { #file-cleanup }

From 0.6.0 on, the core removes a table's cloth image with the table and an object's file with
the object on every delete: when the table or object goes with its game, in a cascade, or in the
admin. In 0.5 only an object deleted on its own lost its file. A host that removed these files
itself, in a `post_delete` receiver for example, can drop that code.

### Lock tables in order { #lock-order }

The API functions take the table's lock (`table_lock`) before they lock an object, as the socket
does, so a player's change that comes in during a host's transaction waits for its commit. A
transaction that changes several tables, such as a host's own clone of a campaign, takes their locks
first: `api.table_lock` for each of them, lowest pk first. Otherwise two such transactions can
deadlock each other ([Keeping tables in step](../extending/reference/server-api.md#sync)).

### Drop settings you only copied { #settings-defaults }

`TABLE_MAX_UPLOAD_MB`, `TABLE_MAX_IMAGE_PX`, `TABLE_MAX_IMAGE_PIXELS`, `TABLE_PROP_MAX_MB`,
`POLY_PIZZA_API_KEY` and `SKETCHFAB_API_TOKEN` have defaults now (50 MiB, 4096 px, 64 million
pixels, 30 MiB, and no keys, which switches those prop sites off). In 0.5 an upload or prop
import without them failed. A host keeps only the ones it changes. The four limits are stable
since 0.6.0. The two keys, like `TABLE_STATIC_ORIGIN`, `TABLE_MEDIA_ORIGIN`,
`TABLE_FRAMES_ORIGIN` and `TABLE_PROP_IMPORT_EXTRA_HOSTS`, are not stable and may change in any
release ([Settings](../extending/reference/host.md#settings)). `TABLE_PROP_IMPORT_EXTRA_HOSTS` has
to be a list or tuple of host names: a single text raises `ImproperlyConfigured` at the import.

### Decide on fog and real dice { #new-settings }

- Fog: `SourceRecord.reveals_fog` is true by default, so every owned source reveals fog as in
  0.5. Set it false for sources that belong to a player but explore nothing for them, such as
  pets or vehicles. Their tokens are still never fogged. When a record's owners change, call
  `api.object_changed` for each of its tokens: the token then goes into or out of the fog at
  once, as it does after `repoint_sources` and `source_removed`.
- Real dice: `Game.settings["manual_rolls"]` says which rolls the players make with real dice:
  `"none"` (the default), `"initiative"` or `"all"`. A host that keeps this setting itself
  overrides `DefaultHost.manual_rolls(table)`. The core asks it for every roll, so a change
  takes effect during a session. With `"initiative"` or `"all"` the table asks for every
  initiative by hand, and with `"all"` a `roll` is refused with the code `roll.manual`. A
  `DiceSystem` can raise the setting with a `manual_rolls` attribute, never lower it.
- One combatant by hand: `InitiativeSpec(manual=True)` has that combatant's initiative entered
  by hand while the others roll. `InitiativeSpec.label` becomes the roll's description in the
  dice tray and the roll log, such as "Initiative (*Quickness*d6)".

```python
class PlatformHost(DefaultHost):
    def manual_rolls(self, table):
        campaign = campaign_of(table)
        return "none" if campaign is None or campaign.roll_on_site else "all"
```

### Use what is new where it helps { #new-hooks }

- Owners control: players control the tokens of the sources they own, in the browser too (SPEC
  §5.4). In 0.5 the browser only let a player move or roll for a token whose `controlled_by`
  named them, although the server allowed the owners. A host that set `controlled_by` only for
  that can stop. "Roll for all NPCs" leaves every token a player controls or owns to its player,
  so a token with a controller but no owned source is no longer rolled as an NPC.
- Your own client plugins: `TABLE_HOST_PLUGIN_DIRS` lists directories of plugins the host
  ships (its system plugin, skins, panels). The server runs them like its bundled plugins, on for
  every table. A plugin id that is taken already stops the server at start
  ([A host's own plugins](host-plugins.md)).
- Skins: the table page now applies the skin the page config names in `host.theme.skin`. A
  host that set it in 0.5 sees the skin's colours, sizes, heading font and stylesheet from 0.6.0
  on, where 0.5 ignored it.
- Library entries: `LibraryProvider.browse` entries may carry an `icon` (one of
  `host.LIBRARY_ICONS`) and a `label`, the kind's text in the GM's language. `kind` stays a
  machine word. Without an icon the picker guesses it from English words in `kind`, so a host
  that put translated words in `kind` gets generic icons. Keep `kind` in English and send the
  translation as `label`, or name the `icon`.
- Duplicated objects: a client's `object.duplicate` copies the table object but not the
  host's own links to it. Connect a receiver to `api.objects_duplicated` to copy them
  ([Signals](../extending/reference/server-api.md#signals)). It runs inside the transaction, and an
  exception rolls the duplicate back.
- Keeping refused with a reason: `LibraryProvider.keep_as` may raise `api.KeepRefused(message)`
  to refuse with a text for the GM, and `api.AlreadyKept(kept)` for an object it kept before. The
  table then answers 409 `keep.already` and names what was kept, with a link when `kept` has a
  `url`. Returning `None` still refuses, with a general text.
- Syncing per table: `api.sync_source` takes `keys`, `for_table(table, values)` and
  `dry_run`, for hosts whose tables show a source differently
  ([Keeping tables in step](../extending/reference/server-api.md#sync)).
- The roll log: an initiative roll's log entry has `initiative: true`, so a `RollLog` can keep
  a character's latest initiative from it. `color_user_id` is now the colour of the rolled-for
  source's player (`frame_user_id`, else its only owner), null for a source without exactly
  one player (NPCs, foes), and the roller's own for a roll without a source.
- Showcase pictures: when the GM shows a source to the table, the core asks
  `TokenSourceProvider.image(table, ref, user, size)` with `size` 1600 instead of 1024. The
  URL it returns for the GM goes to everyone at the table, so it mustn't depend on the GM's own
  session. A source without a picture is shown as a card with its initial.
- Table documents: `api.docs` serves tables and their objects as Markdown documents, for
  example to an MCP server, with registries for a host's own kinds and documents. A host's own
  file creators subclass the exported `ImageCreator`, `MapCreator` and the others, and
  `grid_under`, `spot` and `table_props` help its creators place objects and offer props
  ([Table documents](../extending/reference/server-api.md#docs)).
- Rolls from outside the tables: `api.broadcast_game_roll(game, result, ...)` shows one roll, such
  as a character sheet's, at every table of a game with one `roll_id`, so it is logged once. Use
  it instead of one `broadcast_roll` per table. `tokens={table id: object id}` names the token
  the dice land on at each table.
- Moving tokens to another source: `api.repoint_sources(mapping, tables=None)` points the tokens
  of each old `SourceRef` to a new one, or unlinks them with `None`. The tokens keep their data,
  so call `sync_source` when the new source mirrors other values.
- Who is at a table: `api.user_at_any_table(user, tables)` says whether a user has one of the
  tables open. `broadcast_roll` takes `batch` and `initiative`, so a host's rolls of one request
  share a card in the dice tray and an initiative roll carries its flag.
- Upload forms: `api.MAX_IMAGE_SIDE` and `api.DEFAULT_SIZES` give the boxes new images and media
  players get.

### The table page in the host's site { #table-page }

- The page's head: `TableHost.page_head(request, table)` returns links for the page's `<head>`
  (`stylesheet`, `icon` or `apple-touch-icon`), such as an icon font or a favicon. The page's
  Content Security Policy takes stylesheets and fonts from the site and `STATIC_URL` only.
- Sending a table elsewhere: `TableHost.table_page_redirect(request, table, role)` returns a URL
  the core's address of the table (`table:detail`) sends that role to, or None to show the page
  there. A master table's game master can go to the host's own page this way.
- The page at a host address: `TableDetailView.as_view(table_kwarg=..., host_redirect=False)` in
  the host's URLconf serves the core's table page at an address of the host's own, without asking
  `table_page_redirect` there. A host that checks more of its URL overrides `get_table()`
  ([The table page at a host address](../extending/reference/host.md#host-address)).
- Denied visitors: `TableHost.denied_links(request, table)` gives a visitor who may not open the
  table a way back, `{"backUrl", "backLabel"}`, which reads "Back" without a label. Anyone who
  opens the address sees it, so it mustn't name the table or its game. The core asks a denied
  visitor's page for nothing else, neither `page_config` nor `page_head`
  ([A denied visitor's page](../extending/reference/host.md#denied-page)).
- More links: the page config's `identity.links`, `[{"url", "label"}]`, puts links such as
  "Preview" beside the way back.
- Link schemes: `identity.backUrl`, every `identity.links` URL and every `page_head` `href` must
  be a path or an http(s) URL. Another scheme, such as `javascript:`, raises
  `ImproperlyConfigured` when the page is built.

### Pages without a socket { #offline-pages-hosts }

`api.offline_config(user=None, *, skin="", labels=None)` builds the core's part of a sandbox
page's config: labels, plugins, props, preferences and the skin. `api.preview_config(request,
table, ...)` builds a whole preview: the table as its game master receives it, with every object,
hidden ones and GM info included, and its `looks` leave out the table's other game masters. A
preview therefore shows spoilers, and the host checks first that the visitor may see the table at
that level ([Pages without a socket](../extending/reference/server-api.md#offline-pages)). The
templates around both configs are in [Preview and sandbox pages](preview-pages.md).

### What players and game masters notice { #visible-changes }

These need nothing from the host, but its users will see them:

- The token picker groups sources under the host's kinds and offers their filters.
- A roll for a character shows in its player's colour, also when the GM rolls it.
- Players move and roll for their characters as soon as the GM places them from the picker.
- "Roll for all NPCs" asks for the combatants without a way to roll instead of skipping them.
- An upload can be kept in a library in the same step, and a second keep names the first.
- A library entry with a count asks how many tokens to place, numbers them and snaps them to the
  grid around the drop.

### Checklist { #checklist-0-6 }

1. Bump the pin to 0.6.0, run `migrate` (there is nothing to migrate) and `collectstatic`.
2. Make `TokenSourceProvider.list` apply `query`, `kind` and `filters`, and fill the new
   `SourceEntry` fields where you have them.
3. Replace imports from `taflor_server.operations` and `taflor_server.models` with
   `taflor_server.api`.
4. Set `reveals_fog` for sources that shouldn't explore, and override `manual_rolls` if your
   platform keeps its own real-dice setting.
5. Remove your own cleanup of table and object files after a delete, and build preview and
   sandbox configs with `api.preview_config` and `api.offline_config`.
6. If you link your records to table objects, connect `api.objects_duplicated`, and call
   `api.object_changed` for their tokens when the records' owners change.
7. If one transaction of yours changes several tables, lock them with `api.table_lock` in pk
   order first.
8. If you set `host.theme.skin`, check that the skin's plugin is there, shipped through
   `TABLE_HOST_PLUGIN_DIRS` if it is your own.
