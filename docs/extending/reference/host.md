---
id: host-interface
summary: "The server's host interface: TableHost, the providers, the dice system and roll log, the page config v1, the API functions a host calls and the settings it sets, with the contract of each part and what is stable since 0.5."
kind: reference
since: 0.6.0
applies_to: pre-release
---

# The host interface { #host-interface }

A host is the application a table lives in: the standalone Taflor instance, or a platform such as
PhaseSix that embeds `taflor_server` as a Django app (§5.8, §12). This page lists what a host
implements, what it calls and what it configures.
[Integrating Taflor](../../integrating/index.md) walks through the same seams with a working host,
the standalone server's characters app.

## What is stable { #stable }

The parts below marked *stable* are frozen since the release the table names. After that they
change only as an announced break in a MINOR release, whose changelog marks the change as breaking
and whose section in [Upgrading a host](../../integrating/upgrading.md) says what a host has to do.
Such a break changes behaviour, settings or screens. A name or signature of the host interface or of
`taflor_server.api` changes only with a new MAJOR
([Versions inside the product](../../integrating/versioning.md#interface-versions)). A host that
pins a release ([Pinning a release](../../integrating/versioning.md#pinning)) can build against
them. Optional additions (a new method with a default in `DefaultHost`, a new optional argument, a
new optional page config field) are not breaks.

| part | where | state |
|---|---|---|
| `TableHost`, `DefaultHost`'s defaults | `taflor_server.host` | stable since 0.5 |
| `TokenSourceProvider`, `LibraryProvider`, `DiceSystem`, `RollLog` | `taflor_server.host` | stable since 0.5 |
| the types they use (`Role`, `ROLE_*`, `Member`, `SourceRef`, `SourceKind`, `SourceFilter`, `SourceEntry`, `SourceBadge` (since 0.8.0), `SourceRecord`, `InitiativeSpec`, `DataKeyPolicy`, `DieFace`, `RollResult`), `get_host` | `taflor_server.host` | stable since 0.5 |
| the page config, version 1 | `protocol/schemas/page-config/v1.json` | stable since 0.5 |
| the settings in [Settings](#settings) | the host's Django settings | stable since 0.5, `TABLE_HOST_PLUGIN_DIRS` and the upload and prop limits since 0.6.0. The settings under [Not stable](#settings-not-stable) are not |
| the public API, every name in `api.__all__` | `taflor_server.api`, see [Server API](server-api.md) | stable since 0.6.0, `create_objects` and the [combat functions](server-api.md#combat) since 0.7.0 |
| `Game`, `Table`, `TableObject` and `TableProp` as foreign key targets | `taflor_server.models` | stable since 0.5 (name, primary key, app label `table`, database table) |
| the model fields a host may read | listed on [Server API](server-api.md#stable-fields) | stable since 0.6.0 |
| the table page's view at a host address (`TableDetailView` with `table_kwarg`, `host_redirect` and `get_table()`) | `taflor_server.views`, see [The table page at a host address](#host-address) | stable since 0.6.0 |
| a host's own client plugins (its system, skins, panels) | `TABLE_HOST_PLUGIN_DIRS`, see [A host's own plugins](../../integrating/host-plugins.md) | stable since 0.6.0 |
| `SheetProvider` | `taflor_server.host` | not stable: a draft the core doesn't call. Sheets go through the page config's `host.sheets` |

Everything else in `taflor_server` is private and may change in any release.

## `TableHost` { #tablehost }

The setting `TABLE_HOST` names the host class as a dotted path. `get_host()` returns its one
instance, or a `DefaultHost` without the setting. A host MUST subclass `DefaultHost`, which
gives every method below except `role_for` a default and carries helpers the core uses. The core
never calls the host per frame: it caches roles and capabilities per connection, and asks
`controls` at most once per 2 seconds per connection while a player previews a token they neither
control nor own. Records, `meta` and data-key policies stay cached for `TABLE_SOURCE_CACHE_SECONDS`
(300 by default), or until a host call from [the API](server-api.md#sync) tells the core that something
changed.

| member | contract | default |
|---|---|---|
| `id: str` | the key of the host's additions in object shapes (`meta.<id>`), and the page config's `host_id` | `"host"` |
| `role_for(table, user) -> Role` | `"gm"`, `"player"`, `"viewer"` or `"denied"` for `user` at `table`. `user` may be anonymous. Asked when a page or socket opens | superusers are GM, everyone else denied |
| `recheck_role(table, user, role) -> Role` | the role of a connected user, a GM's too (since 0.8.0), asked again at most every 10 seconds while they act at the table. A changed role ends the connection, except that a viewer who becomes a player keeps viewing until they reconnect. A user who lost access gets the `role.denied` error and is closed with 4403, any other new role with an ordinary code and no error, so the client comes back with it (a player who may still view as a viewer, a GM who is a player now as a player) | `role_for` |
| `gm_user_ids(table) -> list[int]` | the users whose role at `table` is GM: whose markers count as the GM's | `[]` |
| `members(table) -> list[Member]` | the people at `table` for presence, pings and `controlled_by`: `user_id`, `name`, `role` and `color` (blank for the automatic colour) | `[]` |
| `display_name(user, table=None) -> str` | the name people see for `user` (since 1.1.0). With `table`, the name the people at that table know: presence, pings, rulers, cursors and the table documents' `controlled_by`. Without one, a name that tells the user apart on the whole instance, which the audit log keeps as `actor_name`. A host whose accounts carry an internal username answers here, so no screen shows it. Anything but a non-empty `str` raises `ImproperlyConfigured` | the username |
| `controls(obj, user) -> bool \| None` | asked only when the core rule (a user in `controlled_by`, or an owner of the object's source) says no. True grants control. A host can grant control this way, never take it | `None` (the core rule) |
| `table_capabilities(table) -> set[str]` | the capabilities `table` offers, names from `protocol/data/capabilities.json` (§6.4) | every capability but `docs` and `rolls`, plus `rolls` when `roll_log` gives a log |
| `extend_object(obj, for_gm) -> dict` | what the host adds to an object's shape as `meta.<id>`, for the GM or for players: asked for the role being shaped, and cached per role. JSON only. Cached until `api.object_changed(obj)` | `{}` |
| `note_text(table, obj, text, for_gm) -> str` | the Markdown the core renders as a note's or GM info's `html` instead of its `data.text` (since 1.1.0), see [Note texts](#note-text) | `text` |
| `token_providers(table) -> list[TokenSourceProvider]` | where tokens of `table` come from. Ids unique per table. The server extensions' providers follow them (`DefaultHost.token_provider`, `resolve` and `policies` merge them, so a host that overrides those finds its providers in `api.registry.token_providers_for(table, self)`). The core's own is `api.documents.provider()`, see [The `docs` provider](#docs-provider) | `[]` |
| `library_providers(table) -> list[LibraryProvider]` | what the GM can add from libraries | `[]` |
| `sheet_provider(table)` | not stable, the core doesn't call it | `None` |
| `dice_system(table) -> DiceSystem \| None` | the game's dice rules. None: the core's own dice | the dice of the game's system plugin: a plugin of kind `system` in the game's lock whose id is `Game.system`. Its server extension's `DiceSystem` (`api.registry.dice_systems`) where it has one, else its declarative `dice`. `None` for any other `Game.system`, also when a client plugin has that id, and for none |
| `roll_log(table) -> RollLog \| None` | where rolls are kept. None: rolls are not logged, and the table has no `rolls` capability. `api.rolls.record_log()` is the core's log (`RollRecord`), which the standalone hosts return | `None` |
| `manual_rolls(table) -> str` | which rolls the game's players make with real dice: `"none"`, `"initiative"` or `"all"` (§8.5). Asked for every roll, so a change takes effect at once. Any other answer counts as `"none"` and is logged | the game's `Game.settings["manual_rolls"]`, `"none"` without one |
| `page_config(request, table) -> dict` | the host's part of the table page's config, see [Page config](#page-config) | `{}` |
| `denied_links(request, table) -> dict` | the way back for a visitor `role_for` denies, anonymous ones included: `{"backUrl"?, "backLabel"?}`, `backUrl` a path or an http(s) URL. The access dialog offers it, and the page renders it for browsers without JavaScript. Anyone who opens the table's address sees the label, so it MUST NOT name the table, its game or anything else of the host's ("Back to the campaigns", not the campaign). Any other key or value raises `ImproperlyConfigured`. See [A denied visitor's page](#denied-page) | `{}` |
| `page_head(request, table) -> list[dict]` | links in the table page's `<head>` for every role but `denied`, after the core's stylesheets: `[{"rel", "href", "type"?, "sizes"?}]`, `rel` being `stylesheet`, `icon` or `apple-touch-icon` (an icon font, a favicon), and `href` a path or an http(s) URL. Anything else raises `ImproperlyConfigured`. The page's Content Security Policy allows stylesheets and fonts only from the site and `STATIC_URL`. By default (`TABLE_CSP = "enforce"`) it blocks others, with `TABLE_CSP = "report-only"` it only reports them | `[]` |
| `empty_hints(request, table, role) -> dict` | what the pickers say when they list nothing (since 1.1.0), for the GM and the players, see [Hints in empty pickers](#empty-hints) | `{}` |
| `table_page_redirect(request, table, role) -> str \| None` | where the core's address of the table page (`table:detail`) sends `role` instead: a URL, or None to show the page there. Asked on every request of that address, never at the host's own address of the page, see [The table page at a host address](#host-address) | `None` |
| `table_props(table, props)` | the 3D objects `table` offers: a subset of `props`, a queryset of the active props | `props` |
| `table_created(table, user) -> None` | called by the core when it creates a table, inside that transaction: the place for a starting layout | nothing |
| `may_import_game(user) -> bool` | whether `user` may import a game, asked only when `game_transfer` offers import. A user it lets import opens *Games* in the management screens for it, even without a game of their own. The standalone hosts let whoever may create games | `False` |
| `game_imported(game, user) -> None` | called inside the import's transaction for the new game: the place to link the host's own records and to make `user` its GM | nothing |
| `game_transfer() -> str` | which of game export and import (§11.4) the management screens and the CLI offer: `"none"`, `"export"`, `"import"` or `"both"` (the constants `TRANSFER_*` in `taflor_server.host`). The standalone hosts answer `"both"`. A host whose games link to its own records answers `"none"`, because an imported game would have none of those links | `"none"` |
| `new_game_url(request) -> str \| None` | where *New game* on the *Games* management screen leads (since 1.1.0): a page of the host's own, a path or an http(s) URL. None: the screen offers its own form, which creates the game through `manage_create_game`, and refuses that form's POST while the host names a page. The standalone host names its *New game* page for whoever may create games, so a game starts the same way from the home page and from the management screens | `None` |
| `game_url(request, game) -> str \| None` | the host's own page of `game` for the user of `request` (since 1.1.0), which the game's management screen links as the way back. A path or an http(s) URL, or None for no link. The standalone host gives the game's page to its members | `None` |

### Note texts { #note-text }

A note's and a GM info's text is Markdown in `data.text`, and the server renders it as the
shape's `html`. `TableHost.note_text(table, obj, text, for_gm)` (since 1.1.0) lets a host change
the text before that, to turn its own notation into Markdown: wiki links like `[[slug|Label]]`
into links, say. The database, `data.text`, the [table documents](#docs-provider) and the game
export keep the text as it was typed, so what the host returns is only ever shown:

```python
WIKI_LINK = re.compile(r"\[\[([a-z0-9-]+)\|([^\]]+)\]\]")

def note_text(self, table, obj, text, for_gm):
    world = table.game.key
    return WIKI_LINK.sub(lambda m: f"[{m[2]}](/worlds/{world}/wiki/{m[1]}/)", text)
```

`for_gm` is the role the shape is for, so a host can give players a plain label instead of a link
to a page only the game master may open. The core asks only for a note or GM info with a
non-empty text. It caches the answer per object and role until the text changes,
`api.object_changed(obj)` or `TABLE_SOURCE_CACHE_SECONDS`, so moving a note never reaches the
host. A host whose links change (a renamed wiki page) calls `api.object_changed` for the notes
that show them, or waits for the cache. There is no method for many notes at once: the first
snapshot of a table asks once per note and role.

The core renders the answer like a text a player typed. Markdown and these tags stay: headings,
paragraphs, line breaks, emphasis, lists, quotes, code, tables and links. Images, scripts, inline
HTML attributes and every other tag go, their text stays. A link keeps its `href` when it is an
`http`, `https` or `mailto` URL or a path on the same site (`/worlds/sea/wiki/tilda/`). A link
without a scheme to another host (`//evil.example/`) and every other scheme (`javascript:`) lose
the `href`, also when character references (`&#47;`, `&#106;`) or control characters
spell them. Links open in a new tab with `rel="noopener noreferrer"`. A path is relative to the
site the table page runs on, so a host that serves the same table under several domains returns
paths. Anything but a `str` raises `ImproperlyConfigured`.

### Token sources { #token-sources }

A `TokenSourceProvider` links tokens to the host's records (characters, foes, vehicles). A
token stores the reference `{"provider", "kind", "id"}` (`SourceRef`, all non-empty strings,
opaque to the core) in `TableObject.source`.

| member | contract |
|---|---|
| `id: str` | the provider's id, the `provider` of its references |
| `kinds(table) -> list[SourceKind]` | the token picker's groups: `id`, `label`, a heading `group` that gathers several kinds, and `filters` (`SourceFilter`: `id`, `label`, `choices` as `(value, label)` pairs) |
| `list(table, user, query, kind, filters) -> list[SourceEntry]` | the picker's entries for the GM, filtered by the search text, a kind id (or None) and `{filter id: value}`. An entry's `group` is the `SourceKind.id` it is listed under, empty for its `ref.kind`, so an NPC can be listed apart and still be referenced as a `character`. The rest is what the line shows: `detail` and `type` as text (a foe's creature type, say), `badges` in their order and `health` as `(value, max)`. A `SourceBadge(label, title="", meter=None)` shows `label` as text and `title` as its tooltip, both at most 60 characters, and a `meter` `(value, max)` as `max` bars (1 to 10) with `value` filled. Screen readers hear a badge with a meter by its `title`, or without one by its `label` and "value of max", so give a meter badge a title that says it whole. A foe's tier is `SourceBadge("Tier 2", title="Tier 2 of 4", meter=(2, 4))`, its role `SourceBadge("Bruiser")`. The host translates the texts. A badge the picker can't draw (`SourceBadge.problem()` names why), or anything in `badges` that is no `SourceBadge`, is left out of the answer and logged as a warning, and the rest of the line still shows. Defaults: `type` `""`, `badges` empty, the others None. (The fields of 0.7 for a foe's role and tier were removed in 0.9.0, [Upgrading](../../integrating/upgrading.md#picker-badges-only).) |
| `resolve(table, ref) -> SourceRecord` | the record of `ref`, `LookupError` if it isn't in the table's game. The record gives the token's `name`, `image_url` (sent to everyone at the table), `footprint` in grid cells, initial `data`, `mirrored_keys` (the keys kept equal to the source), `owner_user_ids` (they control its tokens), `frame_user_id` (whose token frame it wears), `initiative` (`InitiativeSpec`: a dice `expression`, `tiebreak` values, `manual` to have the result entered by hand, and `label`, the roll's description such as "Initiative (*Quickness*d6)") and `reveals_fog`. An owned source's tokens are never fogged, and they reveal fog while `reveals_fog` is true (the default). A host sets it false for sources that belong to players without exploring for them, such as pets or vehicles. Cached per table and reference |
| `initial_data(table, ref) -> dict` (optional, since 0.7.1) | the `data` a new token of `ref` starts with. The core asks it only when it creates a token (a drop, `api.create_object`, a document) or copies one (for the mirrored keys as they are now), never for a table's state or an object's shape. A provider whose data is costly (a character's skills and gear read from its database) builds it here and leaves `SourceRecord.data` empty, so a cold state resolves each source cheaply. Without it the core takes the record's `data`, as before. `LookupError` as for `resolve`: the creation or copy is refused as an unknown token source |
| `initiative(table, ref) -> InitiativeSpec \| None` (optional, since 0.8.0) | how a token of `ref` rolls initiative when its record leaves `initiative` None. The core asks it only when a token joins the combat (for its tiebreak) and when its initiative is rolled, never for a table's state or an object's shape. A provider whose initiative costs queries (a character's attributes and gear) leaves it out of `resolve`, so a cold state resolves each source cheaply. The answer isn't cached, each join and roll asks again. It runs on the server's shared thread for synchronous code, which every table's socket messages also wait for, so it has to be quick. A record with an initiative wins, None or `LookupError` means none (the token's initiative is entered by hand unless the dice system rolls it), and without the method the record's `initiative` counts, as before. Any other exception refuses the join or the roll, as from `resolve`: on the websocket the sender gets `internal.error`, and `api.add_combatant` raises it and changes nothing. `DiceSystem.initiative` gets the record with this answer filled in |
| `image(table, ref, user, size) -> str \| None` | the source's whole portrait for `user`, permission-checked, or None. `size` is the longest side the core asks for, in pixels: 1024 for the portrait a user opens, 1600 when the GM shows it to the table (the showcase, §6.6). This one may be private, unlike `image_url`, but the URL of a showcase, asked for the GM, goes to everyone at the table |
| `apply_token_patch(token, patch) -> dict` | called inside the core's transaction when a client changes a linked token's `data`, never for moves. Write the mirrored keys that the source takes to the source, and return the patch to store |
| `policies() -> list[DataKeyPolicy]` | who may write each `data` key and who sees it (§5.3): `kind` (`"*"` for every kind), `key`, `writable_by` (one of `server`, `gm`, `controller` or `player-permission:<switch>`. `server` means that no client writes the key, the game master included, only the core, the providers and the host's own `api.create_object` and `api.update_object`), `visible_to` (`all` or `gm`), `hidden_by` (a GM switch key in the same `data`) and `when` (`{"source.provider" or "source.kind": value}`). The providers' policies come first, then the server extensions' and the core's, and the first policy per key wins. A key in the record's `mirrored_keys` without a policy is writable by the token's controllers and visible to all, so a patch to it goes to `apply_token_patch`. Any other key without a policy is refused on write |

When a source changes or goes away, the host calls `api.sync_source` or `api.source_removed`
([Server API](server-api.md#sync)).

### The `docs` provider { #docs-provider }

The core ships one provider of its own: `api.documents.provider()`, id `docs`, whose sources are
the actors of the game's system in the document store (§8.4). An actor is a top-level document
of type `actor` of the plugin of kind `system` that `Game.system` names. The provider is opt-in.
`DefaultHost` lists no providers, and the standalone hosts add it for a game whose system declares
document types. A host adds it the same way:

```python
def token_providers(self, table):
    return [MY_PROVIDER, api.documents.provider()]
```

For a game without such a system, a host system such as `phasesix` included, it lists and
resolves nothing.

- Its reference is `{"provider": "docs", "kind": "actor", "id": <document id>}`. `kinds` are the
  actor subtypes, and an entry's `group` names its subtype.
- `list` gives the actors the user may read (level `limited` or more), so the GM gets all of them.
- `resolve` refuses a document of another game, another system, another type or an embedded one.
  The token's owners are the document's owner and the users with a level-3 row, its frame is the
  owner's and its picture the document's. `image` gives the picture to a user who reads the
  document, else None. One query per cold record.
- The subtype's `token` block (`types.actor.<subtype>.token`, §8.2) maps the rest. `health` names
  value and max in the actor's data as JSON Pointers. They become the token's `data.health`
  `{value, max}`, the one mirrored key. `initiative` is an expression of the system's dice whose
  modifiers may name whole numbers of the actor's data (`1d20+@{/abilities/dex}`, 0 where there
  is none).
- A change of the actor reaches its tokens after the commit. A new name becomes the tokens' own
  (`api.rename_source`): "Rook 2" of an actor renamed to "Raven" becomes "Raven 2", any other
  name "Raven". A change of a token's `health` goes
  to the actor through the store, with the access level of whoever changed the token: a player
  below `owner` gets `doc.forbidden`, a value the schema refuses `doc.invalid`, and the token
  stays as it was. A player changes tokens' data only where the table lets them (`edit_all`), as
  for every token. A deleted actor leaves its tokens their data and takes their link.
- A mapping the install checks would refuse, from a dev-linked system, is logged and its key left
  out: a pointer that is none or names no whole number of the data, an initiative the dice can't
  roll.

### Libraries { #libraries }

A `LibraryProvider` offers content the GM can add to a table: plot elements, wiki pages, packs.

| member | contract |
|---|---|
| `id: str`, `label: str` | the library's id (unique per table) and its name in the library panel |
| `browse(table, user, query, path) -> list[dict]` | the entries under `path` (None for the top) that match `query`: `{"id", "name", "kind", "image_url"?, "path"?, "count"?, …}`. `kind` `"folder"` is a level the client opens with its `path`. `count`, a whole number from 1 to 99, makes the entry countable: the GM chooses how many tokens it places, starting there. `kind` is a machine word. `label` is what the GM reads for it, in their language (`kind` without one). `icon` is the picture of an entry without `image_url`, one of `LIBRARY_ICONS` in `taflor_server.host` (`image`, `text`, `foe`, `map`, `handout`, `location`, `folder`, `note`, `token`, `generic`). Without one the picker guesses from English words in `kind`, so a host that sends translated kinds names the icon. An unknown icon is drawn as the generic one, and the core leaves out an `icon` outside the list and a `label` that is not text |
| `add(table, user, entry_id, at) -> list[dict]` | the objects an entry becomes, at `at` (`{"x", "y"}`): each `{"kind", "name"?, "width"?, "height"?, "data"?, "source"?, "hidden"?, "file"?, "content_type"?}`, with `file` as bytes or a file object. The core checks, places and creates them, all or none, and never fetches a URL. Tokens snap to the drop cell and the free cells around it. For a countable entry, `add` gives tokens of one source (one is enough), and the core creates the first as many times as the GM asks, numbered after that source's tokens on the table ("Ghoul 1", "Ghoul 2"). `LookupError` for an unknown entry |
| `keep_kinds` (optional) | what `keep_as` turns objects into: `[{"kind", "label", "objects"?, "preselect"?, "battlemaps"?}]`, `objects` being the table object kinds it takes (any kind without it). `preselect: false` (since 0.12.0): the upload dialog starts with *Don't keep* instead of this kind. `battlemaps: false` (since 0.12.0): no keeping as this kind for a [battlemap](../../glossary.md#battlemap). Both are true when left out. Without `keep_kinds` the client offers no keeping, and where no library of the table has any, no upload dialog opens: files go up at once and visible, without the choice *Hide from players* ([Uploads](server-api.md#docs-uploads)). A malformed entry is left out and logged |
| `keep_as(table, user, obj, kind, name) -> dict \| None` (optional) | turn `obj` into library content of a `keep_kinds` kind and return what it kept. `name` and `url` in it let the table name it and link to it. None: not kept (`payload.invalid`). The core sends the object again afterwards, with what `extend_object` now adds. It runs inside the core's transaction when the GM keeps an upload in the same step (the upload's `keep_library` and `keep_as`), so what it stores rolls back with the object: store files with `api.save_file` inside `api.remove_files_on_error`. `obj.hidden` is true for an object that is hidden from players, as an upload can be since 1.14: a library that shows its content to players has to keep the picture from them then |
| `kept(table, object_ids) -> dict` (optional, since 0.7.0) | what the library kept of the table's objects, so the GM's table shows them as kept after a reload: `{object_id: kept}`, each value what `keep_as` returned for it (`name`, `url`). `object_ids` are the ids (text) of all the table's objects, hidden ones included. Asked once per load of the GM's table page, never for players or viewers. The core keeps only those ids and of each value its text `name` and a `url` that is a path or an http(s) URL. It leaves out and logs anything malformed, and an error `kept` raises is logged and shows nothing as kept, so the page still loads. Without it the table learns what is kept from keeps and 409 refusals only |
| `api.KeepRefused(message, code="payload.invalid", status=400)` | what `keep_as` raises to refuse with a reason (not a picture, no place for it, a file it can't read). The GM gets the message, the answer its code and status, and nothing is kept |
| `api.AlreadyKept(kept)` | what `keep_as` raises for an object it kept before, with `kept`, what it kept then. The answer is 409 `keep.already` with `kept`, and the table names it with a link to its `url`. A provider MUST NOT keep an object a second time |

### Dice and the roll log { #dice }

| member | contract |
|---|---|
| `DiceSystem.id: str`, `.spec: dict` | the system's id (also the key of its `RollResult.ext`) and its dice spec (§8.5) |
| `DiceSystem.parse(expression)` | the parsed roll, the system's own type. `ValueError` on bad input |
| `DiceSystem.evaluate(plan, context, rng) -> RollResult` | roll `plan` with `rng`. The result has `expression`, `dice` (`DieFace`: `sides`, `value`, `exploded`, `rerolled`), `total`, `classes`, `detail`, `ext` (JSON for the system's client plugin, keyed by the system's id, at most 4096 bytes encoded) and `summary` (the line under the total, `{lang: text}` with `en`, `None` by default, since 0.11). Since 0.11, `context` is what the sender of a table roll put in it, plus `context["taflor"] = {"actor", "token"}`, which the server checked. Every other key comes from the player's browser, so a system looks up values such as a minimum itself. Initiative rolls and `api.broadcast_roll` pass `{}` |
| `DiceSystem.initiative(record, token) -> InitiativeSpec \| None` | how `token` rolls initiative, with its source's record (or None) |
| `DiceSystem.manual_rolls: str` (optional) | the least the system's games roll by hand, `"initiative"` or `"all"`. It adds to the game's own setting and never lowers it |
| `RollLog.record(game, table, user, actor, result, visibility, entry)` | keep a roll. `actor` is the token's `SourceRef` or None, `entry` the roll's log entry as JSON (with `roll_id` and `at`, and `initiative: true` for an initiative roll, whose `description` is the spec's `label`). Store `entry` as given. Returns the stored record, or None when the roll isn't logged |
| `RollLog.history(game, user, cursor, limit)` | a page of the rolls `user` may see, newest first: `{"records": [entry, …], "cursor": <the next older page's> or None}`, at most `limit` entries as `record` got them. The cursor is the host's own text, None asks for the newest page |

Rolls made outside the table reach it through `api.broadcast_roll`, and a host that logs them
itself stores `api.roll_log_entry` of the returned message ([Server API](server-api.md#sync)).

A game has one log, the one `roll_log` returns. The core writes `RollRecord` rows only through
`api.rolls.record_log()`, so a host with its own log, or one whose `roll_log` returns None, gets no
rows there. The rows go with their game. A deleted user or table leaves them without one.

#### When `record` runs { #roll-log-record }

The core calls `RollLog.record` once per roll, before the roll goes out to the table:

- a roll from the dice tray (`roll`)
- each token's initiative roll of a `combat.roll`, one call per token that rolled
- `api.broadcast_roll(..., record=True)`
- `api.broadcast_game_roll(..., record=True)`, once for all the tables, with the first of them
  by name as `table` (of the chosen ones when the host passes `tables=`).

Nothing else reaches it. The dice placed on the table (`die.roll`, a toss) aren't logged, and
neither is an initiative entered by hand (`combat.set_initiative`, or a game that rolls real dice,
where the core rolls nothing). A roll a host shows with `record=False` is the host's to log, with
`api.roll_log_entry`. When two initiative rolls for one token race, both are recorded and shown,
but the combat keeps the first as the token's initiative.

`visibility` is always `"all"`, since the core has no rolls for the GM alone. A roll on a token
hidden from the players has `entry["hidden"]` true. A tray roll has no token, so it never has it,
and a game roll has it when its token is hidden at any of the tables.

Whether `record` runs inside a transaction depends on the path:

- A tray roll and an initiative roll come from the table's websocket. Its sync consumer handles
  them without an atomic block, so `record` runs in autocommit. There `transaction.on_commit`
  runs its callback at once, unless `record` opens its own `transaction.atomic()` and registers
  it inside, which runs it when that block ends. Both happen on the same thread.
- `api.broadcast_roll` and `api.broadcast_game_roll` run in the caller's transaction: inside one
  when the host calls them in `transaction.atomic` or from a view with `ATOMIC_REQUESTS`, in
  autocommit otherwise. There `on_commit` waits for the commit, so a roll that rolls back posts
  nothing.

Either way `record` runs before the roll is broadcast, and on the websocket it runs on the thread
that Channels gives all sync consumers of a process. Until it returns, the roll reaches nobody and
every table socket of that worker waits. So `record` must return fast: store the entry and hand
slow work, such as posting the roll to a chat webhook, to a queue (a Celery task, for example).
`on_commit` alone doesn't move that work off the thread.

An exception in `record` stops the roll. On the websocket the core logs it, sends the roller an
error with the code `internal.error` and broadcasts nothing. In a `combat.roll` for several
tokens, the tokens before the failing one are rolled and stored, and the rest aren't. A webhook
call that can fail is one more reason for the queue.

## Page config, version 1 { #page-config }

The table page renders its config as JSON into `<script id="table-config">`. Its schema is
`protocol/schemas/page-config/v1.json` in `@taflor/protocol`, and it is stable: a change that a
v1 reader can't take comes as `page-config/v2`. A host page that renders the Taflor client itself
(a preview, a sandbox) writes a config valid against v1.

On Taflor's own table page the core fills the config, and `TableHost.page_config(request, table)`
gives the host's part, a fragment with only these keys:

| key | contract |
|---|---|
| `identity.backUrl`, `identity.backLabel` | the way back to the host's pages and its text. The page also renders it as a link for browsers without JavaScript |
| `identity.links` | more links beside the way back, `[{"url", "label"}]`: a preview of the table, say. Rendered next to the back link. A denied user gets none |
| `identity.myActors` | the user's own characters: `[{"id", "name", "image_url"?, "full_image_url"?}]`. Only the GM and players get it |
| `identity.me.locked` | the table opens locked (a master table) |
| `host.sheets` | the sheet and panel pages (§7.14): URL templates `character`, `foe`, `pet` and `vehicle` with `{id}` (a character's id, or the token's id for the others), and `origins`, the origins the sheets may come from besides the table's own. `v1: true` (since 0.11) greets the host's sheets with the sheet protocol v1, and `kinds` (since 0.11) names more sheets by provider and kind: `[{"provider", "kind", "url", "by"}]`, `url` with `{id}`, the source's id for `"by": "source"` or the token's for `"by": "token"`. The provider `docs` is never the host's. Only the GM and players get it. A kind without a URL has no panel. This is the sheet contract, in place of `SheetProvider` |
| `host.theme` | `{"skin": "<plugin>:<name>"}`, a skins registry entry, or an empty `skin` for the core's own look. Without it, the page wears the skin the game's GM chose on the Games screen (`Game.skin`, since 0.9.0) |
| `host.docs` | `{"characters": true}` (since 1.4.0) gives a table with the capability `docs` the *Characters* button beside the way back and its drawer: the actors of the game's system that the user may read, with a *New …* button for each actor subtype they may create. A row opens the sheet, and the GM places a token of it. Without it there is no button, and a host that links its own characters page keeps that link alone. Only the GM and players get it. A host that switches it on leaves its own "Characters" link out for such a game, so the bar shows one |
| `host.dice` | `{"roller": true}` (since 0.12.0) gives the [dice log](../../glossary.md#dice-log) its roll field, where the GM and the players type rolls. Without it there is none, the page config has no `host.dice`, and the key T stays free for your tools and plugins. The rolls go through the socket's `roll` with your `DiceSystem`, like a sheet's. Only the GM and players get it. The core adds the game's `manual_rolls` and how your dice system reads a roll (`notation`). With your own `DiceSystem` the browser can't check a roll before it sends it, and your refusal shows in the field |

`backUrl` and every link's `url` are a path or an http(s) URL. Another scheme (`javascript:`,
`data:`) raises `ImproperlyConfigured`, as the other keys do.

A key not listed here raises `ImproperlyConfigured`. The rest (members, token sources,
libraries, roll log, props, preferences, files, plugins) the core fills from the methods above.
The GM's page also gets `host.manage`, the link to the game's page of the management screens
(since 0.9.0), where the host mounts them with the namespace `manage`, and on a table with the
capability `docs` `host.docs.accessUrl`, the route the access dialog of a document reads (since
0.11). The GM and the players get `host.docs.creatable` (since 0.11): the document subtypes the
user may create, `[{"system", "type", "subtype", "title"?}]`, which the table offers as *New …*
entries in the *Add* menu ([Systems](../systems.md#initial-data)), and `host.hints` (since 1.1.0)
from `empty_hints`, see [Hints in empty pickers](#empty-hints).

### Hints in empty pickers { #empty-hints }

When the token picker, a library or the prop picker lists nothing, the table says how to fill it.
`TableHost.empty_hints(request, table, role)` (since 1.1.0) gives the texts, and the page config
carries them as `host.hints`. The core asks only for the GM and the players, and passes the
user's `role` at the table, so you can give links to the pages a user can act on and a plain text
to the others:

```python
def empty_hints(self, request, table, role):
    hint = {"text": _("Tokens come from the campaign's characters.")}
    if role == ROLE_GM:
        hint["links"] = [{"url": f"/campaigns/{table.game.key}/", "label": _("Campaign")}]
    return {"tokens": hint, "tokenKinds": {"character": hint}}
```

| key | shown when |
|---|---|
| `tokens` | the token picker lists nothing for all kinds |
| `tokenKinds` | the token picker is narrowed to a kind (`SourceKind.id`) that lists nothing |
| `libraries` | a library (`LibraryProvider.id`) is empty at its top |
| `library` | any other library is empty at its top |
| `props` | the prop picker lists nothing |

A hint is `{"text", "links"?}`: a text of 1 to 500 characters and at most 4 links
`{"url", "label"}`, each `url` a path or an http(s) URL. The links open in a new tab, so the
table stays open. A list that is empty after a search or a filter says that nothing matches,
without a hint. A place without a hint shows the core's neutral text ("There is nothing to place
as a token yet."). Any other key or value raises `ImproperlyConfigured`. The standalone host
sends the GM to the game's characters page and its page of the management screens, and an
instance admin to the plugins and the 3D objects on the management screens.

### A denied visitor's page { #denied-page }

A visitor `role_for` denies gets the table page with status 403 and a config with only
`table_id`, `identity.me`, `identity.loginUrl` (anonymous visitors), `labels`, `debug`, and the
`backUrl` and `backLabel` of `denied_links`. The core never asks `page_config` for this page.
That fragment is written for the table's people, and its `backLabel` often names the campaign,
so a filtered `page_config` would hand a stranger the host's member view. `denied_links` is
asked only for a denied visitor, so the host decides there, on purpose, what an outsider may
read. The core takes only those two keys and checks them. A `backUrl` without a `backLabel`
reads "Back". The page asks nothing else of the host: not `page_head` either, since an `href`
can name what the visitor may not know (a campaign's slug) and the access dialog needs only the
core's styles. Its `<title>` is "Table", never the table's name.

### The table page at a host address { #host-address }

The core serves the table page at `table:detail` (`/table/<id>/` in the standalone project). A
host can serve the same page at an address of its own, a desk for its master tables for instance,
with the core's view in its URLconf:

```python
from django.urls import path

from taflor_server.views import TableDetailView

urlpatterns = [
    path(
        "desk/plots/<int:plot>/table/<int:table_pk>/",
        TableDetailView.as_view(table_kwarg="table_pk", host_redirect=False),
        name="master_table",
    ),
]
```

`table_kwarg` names the URL's table id. The page, its socket and its endpoints stay the core's,
and the role comes from `role_for` as at the core's address. `host_redirect=False` keeps
`table_page_redirect` from being asked there, so the core's address can send a master table's
GM to this one without a loop. A host that checks more of its URL (that the table belongs to the
plot in it) subclasses the view and overrides `get_table()`, which returns the table or raises
`Http404`.

## The management screens { #manage }

The management screens (SPEC §11) are the package `taflor_server.manage`, views without models. A
host mounts them under a path of its choice, as the standalone host does at `manage/`:

```python
path("manage/", include("taflor_server.manage.urls")),
```

They need an instance admin (a superuser or the permission `table.manage_instance`), or a GM for
the screens §11.1 opens to GMs. They send a strict Content Security Policy of their own and load
neither the table client nor a plugin. These `DefaultHost` methods, outside `TableHost`, feed them:

| method | contract | default |
|---|---|---|
| `led_game_ids(user) -> list[int]` | the games `user` leads as GM, for the screens a GM sees (the Games screen, the audit log). The install services ask it too: a GM changes the plugins of these games only | `[]`: only instance admins open the screens |
| `manage_create_game(request, name) -> Game` | "New game" on the Games screen: creates the game and returns it. `PermissionDenied` for a user who may not create games, `ValidationError` for a name that doesn't fit. The standalone host lets instance admins and the users of `games.creators` create games, and the creator leads the new game. Since 0.9.0 | missing: the screen offers no "New game" |
| `health_checks() -> list` | the dashboard's checks, callables without arguments that return an object with `name`, `status` (`ok`, `warn` or `fail`), `detail` and `hint` | the core's: the database, the migrations, the cache and the channel layer |

A game's screens (its plugins, skin, system, documents, export and archive) are also in
`taflor_server.manage.games.urls`, which a host can mount under the game's own address, as the
standalone host does since 1.3.0. The path names the game as `key`:

```python
path("g/<slug:key>/manage/", include("taflor_server.manage.games.urls")),
```

Where the host mounts it, the core's links to a game's screens lead there, else to `games/g/<key>/`
under the management path (`taflor_server.manage.games.links.screen_url` gives the address either
way). Both addresses show the game's own layout since 1.3.0: its name, the way back (`game_url`,
else the *Games* list) and the tabs *Settings* and *Documents*, without the management tabs. A host
that mounts only `manage.urls` keeps its addresses and gets that layout there.

A host that mounts both has two working addresses for each screen of a game, with the same views
and the same checks. `manage.urls` doesn't redirect its `games/g/<key>/` addresses. The standalone
host does that itself, with permanent redirects of its own in front of `manage.urls`. A host that
wants the same puts such redirects before its `include("taflor_server.manage.urls")`.

`taflor_server.manage.sections.register(Section(...))` adds a page of the host's own to their
navigation, from its `AppConfig.ready`. The audit log keeps rows until the core command
`taflor_audit_prune` deletes them (`--days`, 365 by default). A host runs it from its own
scheduler. All of this is new and not stable yet.

## The API a host calls { #api }

[Server API](server-api.md) lists `taflor_server.api`: the operations that change tables and objects,
the helpers that link a host's records to games, tables and objects, the model fields a host may
read, and the functions that keep tables in step with the host (`sync_source`,
`source_removed`, `object_changed`, `members_changed`, `clone_table`, `snapshot`,
`broadcast_roll`, `roll_log_entry` and the others), and the combat tracker's
`add_combatant`, `set_initiative`, `remove_combatant` and `initiative_of`. Every name in its
`__all__` is stable since 0.6.0, or since the release that page names for it (`create_objects` and
the combat functions: 0.7.0, `initiative_of`: 0.7.1).

## Link tables { #link-tables }

A host links its own records to Taflor's in tables of its own, with its own foreign keys and
cascades: a campaign or master plot to its `Game` (one to one), an object to the character or
plot item it stands for, a prop to the host's own content. These foreign key targets in
`taflor_server.models` keep their model names, primary keys and database tables:

| model | reference | database table |
|---|---|---|
| `Game` | `"table.Game"` | `table_game` |
| `Table` | `"table.Table"` | `table_table` |
| `TableObject` | `"table.TableObject"` | `table_tableobject` |
| `TableProp` | `"table.TableProp"` | `table_tableprop` |

The fields a host may read, and helpers such as `create_game`, `tables` and
`objects_with_source`, are on [Server API](server-api.md#links). Everything else on the models is
private.

A token links to its source without a foreign key, through the reference in `TableObject.source`:
`{"provider": <the provider's id>, "kind": <the provider's kind>, "id": <the record's id>}`, all
three non-empty strings (`SourceRef`). A host whose records have integer keys stores
`str(pk)` as `id`, and keeps `kind` to the kinds its provider resolves, for example
`character`, `foe`, `pet` and `vehicle`. `api.sync_source`, `api.source_removed` and
`api.clone_table`'s `remap` take the same `SourceRef`.

## Settings { #settings }

| setting | what |
|---|---|
| `TABLE_HOST` | the host class as a dotted path. Without it, `DefaultHost` |
| `TABLE_HOST_PLUGIN_DIRS` | the directories of the host's own table plugins. The server reads them with Taflor's bundled plugins as one set, and a plugin id taken twice stops the start. See [A host's own plugins](../../integrating/host-plugins.md) |
| `STATICFILES_FINDERS` | lists `taflor_server.bundled.BundledPluginsFinder` next to Django's two finders. It serves the bundled plugins, the host's included, as `table/plugins/<id>/…`. Without it, `manage.py check` reports `taflor_server.E001` |
| `TABLE_TRUSTED_PROXIES` | the addresses or networks of the reverse proxies in front of the server, whose `X-Forwarded-For` names the client. Empty (the default): the client is `REMOTE_ADDR`. Name only the proxies, never a network clients sit in. A bad entry stops the start |
| `TABLE_ADOPTED_MIGRATIONS` | the migration names of a previous app with the label `table`, for `manage.py taflor_adopt_tables`, which records `table.0001_taflor_initial` on a database whose tables match it (§14.3) |
| `TABLE_CSP` | the table page's Content Security Policy (§10.9): `"enforce"` (the default since 0.9) blocks and reports violations, `"report-only"` reports them and blocks nothing, `False` sends no policy. `True` means `"report-only"`, any other value stops the start |
| logger `taflor_server.csp` | the CSP reports, as warnings, rate-limited per client and in total. Route it into the host's web log |
| `CSRF_FAILURE_VIEW` (optional) | `"taflor_server.csrf.csrf_failure"` answers a refused JSON request with the code `csrf.failed` (403), which the table client reads as "reload for a new token". Without it the host's own view answers |
| `TABLE_MAX_UPLOAD_MB` | the largest file a table takes, in MiB (`TABLE_MAX_UPLOAD_MB * 1024 * 1024` bytes): uploads, library adds and `api.create_file_object`. A larger file is refused with `payload.too_large` (413 when the request is already too large). The page config passes it on as `host.files.maxUploadMb`, and `api.max_upload_bytes()` gives it in bytes. The standalone server reads it from the environment variable of the same name (since 1.10). Default `50`. Since 0.6.0 |
| `TABLE_MAX_IMAGE_PX` | the longest side of a stored image, in pixels. A larger upload is scaled down to it, an animated one is kept as it is ([Stored images](#stored-images)). Default `4096`. Since 0.6.0 |
| `TABLE_MAX_IMAGE_PIXELS` | the most pixels (width times height) an uploaded image may have. A larger one is refused with `payload.too_large` before it is decoded, against decompression bombs. Default `64_000_000`. Since 0.6.0 |
| `TABLE_DOCUMENTS` | the limits of the document store, a dict: `max_bytes` (a document's name and data as compact JSON, default 256 KiB), `max_depth` (default 32), `quota_documents` (per plugin and game, default 5,000) and `quota_bytes` (per plugin and game, default 50 MiB). See [The document API](documents.md#limits). Since 0.11.0 |
| `TABLE_PROP_MAX_MB` | the largest 3D model the prop import in the admin downloads, in MiB. Default `30`. Since 0.6.0 |
| `TABLE_SOURCE_CACHE_SECONDS` | how long the core keeps a source's record, a token's `meta` and a table's data-key policies without a change from the host, in seconds. A host that tells the core of every change (`api.sync_source`, `api.object_changed`) can raise it, so a cold table resolves its sources less often. A whole number of 0 or more: anything else (a text, `None`, a bool) raises `ImproperlyConfigured`. Default `300`. Since 0.7.1 |

A host sets only the settings it changes: every one of them has a default, except that
`STATICFILES_FINDERS` has to list Taflor's finder.

### Stored images { #stored-images }

An image within the limits is stored byte for byte as it was uploaded: its longest side has at most
`TABLE_MAX_IMAGE_PX` pixels, it has at most `TABLE_MAX_IMAGE_PIXELS` pixels, and neither
its EXIF nor its XMP data asks for a rotation. An animated image is stored unchanged whatever its longest side. This holds for the
upload, a library add and `api.create_file_object`, and the file stays the same when its object is
duplicated and when its game is exported and imported. So a program can keep data of its own in an
image, such as additional RIFF chunks in a WebP, and a plugin can read them from the file's URL.

Taflor re-encodes an image in two cases: its longest side is over the limit, or its orientation
(2 to 8) turns or mirrors it. The orientation comes from the EXIF data, or from `tiff:Orientation` in
the XMP data when the EXIF data has none. The new file has the same format, and additional chunks are lost. An
import checks each file like an upload, so an instance with lower limits than the one that wrote the
archive re-encodes the images over its `TABLE_MAX_IMAGE_PX`. It refuses the archive when a file is
over its `TABLE_MAX_UPLOAD_MB` or `TABLE_MAX_IMAGE_PIXELS`. A game's cover is always encoded anew.

The standalone server answers a request for a part of an upload (`Range`) with that part, since 1.10.
A host that serves its media with a web server or an object store gets this from there. Django's own
`django.views.static.serve` always sends the whole file.

### Not stable { #settings-not-stable }

These settings work today but may change in any release.

| setting | what |
|---|---|
| `TABLE_STATIC_ORIGIN` | a separate origin the static files come from, added to the table page's CSP (scripts, styles, images, fonts, fetches). Default: the origin of `STATIC_URL` when that is absolute, else none |
| `TABLE_MEDIA_ORIGIN` | the same for uploaded files (images, audio, video, fetches of 3D objects). Default: the origin of `MEDIA_URL` when that is absolute, else none |
| `TABLE_FRAMES_ORIGIN` | where plugin frames come from (§10.10), in the CSP's `frame-src`. Default: the frames route `plugin-frames/` below the host's table URLs, on the table page's own scheme and host. A frames origin of its own that this server answers for lets the table's origins from `CSRF_TRUSTED_ORIGINS` embed its frame pages (`frame-ancestors`) |
| `TABLE_PLUGINS` | the install policy (§10.10): a dict with the tables `plugins` and `security` in `taflor.toml`'s shape, or the dotted path of a callable without arguments that returns one. Keys left out keep the default, which allows bundled plugins only (`sources = ["bundled"]`, no `module` tier, `gm_may_install = []`), so a host that sets nothing installs no plugins. An unknown key or a wrong type stops the start (`taflor_server.E003`) for a dict, and fails on use for a callable's result. Since 0.8.0 |
| `STORAGES["plugins"]` | where installed plugins are stored, a `FileSystemStorage` (installs rename folders in it). Without it, a `FileSystemStorage` in `TABLE_DATA_DIR/plugins/`, and with neither, installing raises `ImproperlyConfigured`. Since 0.8.0 |
| `TABLE_PROP_IMPORT_EXTRA_HOSTS` | more hosts the prop import may download Sketchfab's models from, next to Sketchfab's own (its signed downloads point to its storage): a list or tuple of host names. Anything else, a single text included, raises `ImproperlyConfigured` at the import. Default `()` |
| `POLY_PIZZA_API_KEY` | the prop import's key for Poly Pizza. Default `""`: Poly Pizza is switched off, and an import from it says which setting it needs |
| `SKETCHFAB_API_TOKEN` | the admin's token for Sketchfab's downloads. Default `""`: Sketchfab's downloads are switched off, and an import says which setting it needs |

The prop import sends a key only to its site's API host and never puts it in a message or a log.
It connects to the address it checked and ignores `HTTPS_PROXY` and the other proxy variables.

The app is `taflor_server` in `INSTALLED_APPS`. Its URLs are `taflor_server.urls` (namespace
`table`), its websocket routes `taflor_server.routing.websocket_urlpatterns`. Since 0.8.0 the URLs
include `plugins/` and `plugin-frames/`, which serve installed plugins and their frame pages
(§10.8) below the same prefix as the table pages.
