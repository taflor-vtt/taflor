---
id: host-interface
summary: The server's host interface - TableHost, the providers, the dice system and roll log, the page config v1, the API functions a host calls and the settings it sets - with the contract of each part and what is stable since 0.5.
kind: reference
since: unreleased
applies_to: pre-release
---

# The host interface { #host-interface }

A host is the application a table lives in: the standalone Taflor instance, or a platform such as
PhaseSix that embeds `taflor_server` as a Django app (§5.8, §12). This page lists what a host
implements, what it calls and what it configures.

## What is stable { #stable }

The parts below marked *stable* are frozen since 0.5. After that they change only as an
announced, versioned break: a MINOR release whose changelog marks the change as breaking and says
what a host has to do. A host that pins a release (see [Pinning a release](../explanation/releases.md#pinning))
can build against them. Optional additions (a new method with a default in `DefaultHost`, a new
optional argument, a new optional page config field) are not breaks.

| part | where | state |
|---|---|---|
| `TableHost`, `DefaultHost`'s defaults | `taflor_server.host` | stable |
| `TokenSourceProvider`, `LibraryProvider`, `DiceSystem`, `RollLog` | `taflor_server.host` | stable |
| the types they use (`Role`, `ROLE_*`, `Member`, `SourceRef`, `SourceKind`, `SourceFilter`, `SourceEntry`, `SourceRecord`, `InitiativeSpec`, `DataKeyPolicy`, `DieFace`, `RollResult`), `get_host` | `taflor_server.host` | stable |
| the page config, version 1 | `protocol/schemas/page-config/v1.json` | stable |
| the public API as of 0.5 | `taflor_server.api` | stable |
| the settings in [Settings](#settings) | the host's Django settings | stable |
| `Game`, `Table`, `TableObject` and `TableProp` as foreign key targets | `taflor_server.models` | stable (name, primary key, app label `table`, database table) |
| `SheetProvider` | `taflor_server.host` | not stable: a draft the core doesn't call. Sheets go through the page config's `host.sheets` |
| table and object operations (`create_table`, `create_object`, …) | `taflor_server.api` | coming in 0.6.x |
| the rest of the models (fields, querysets, constants) | `taflor_server.models` | coming in 0.6.x |
| client plugins that a host ships (its system, skins, panels) | | coming in 0.6.x |

Everything else in `taflor_server` is private and may change in any release.

## `TableHost` { #tablehost }

The setting `TABLE_HOST` names the host class as a dotted path. `get_host()` returns its one
instance, or a `DefaultHost` without the setting. A host MUST subclass `DefaultHost`, which
gives every method below except `role_for` a default and carries helpers the core uses. The core
never calls the host per frame or per preview message: it caches roles and capabilities per
connection, and records, `meta` and data-key policies for 300 seconds, until a host call from
[the API](#api) tells it that something changed.

| member | contract | default |
|---|---|---|
| `id: str` | the key of the host's additions in object shapes (`meta.<id>`), and the page config's `host_id` | `"host"` |
| `role_for(table, user) -> Role` | `"gm"`, `"player"`, `"viewer"` or `"denied"` for `user` at `table`. `user` may be anonymous. Asked when a page or socket opens | superusers are GM, everyone else denied |
| `recheck_role(table, user, role) -> Role` | the role of a connected user, asked again at most every 10 seconds while they act at the table. A changed role ends the connection, a viewer who becomes a player keeps viewing until they reconnect | `role_for` |
| `gm_user_ids(table) -> list[int]` | the users whose role at `table` is GM: whose markers count as the GM's | `[]` |
| `members(table) -> list[Member]` | the people at `table` for presence, pings and `controlled_by`: `user_id`, `name`, `role` and `color` (blank for the automatic colour) | `[]` |
| `controls(obj, user) -> bool \| None` | asked only when the core rule (a user in `controlled_by`, or an owner of the object's source) says no. True grants control. A host can grant control this way, never take it | `None` (the core rule) |
| `table_capabilities(table) -> set[str]` | the capabilities `table` offers, names from `protocol/data/capabilities.json` (§6.4) | every capability but `docs` and `rolls`, plus `rolls` when `roll_log` gives a log |
| `extend_object(obj, for_gm) -> dict` | what the host adds to an object's shape as `meta.<id>`, once for the GM and once for players. JSON only. Cached until `api.object_changed(obj)` | `{}` |
| `token_providers(table) -> list[TokenSourceProvider]` | where tokens of `table` come from. Ids unique per table | `[]` |
| `library_providers(table) -> list[LibraryProvider]` | what the GM can add from libraries | `[]` |
| `sheet_provider(table)` | not stable, the core doesn't call it | `None` |
| `dice_system(table) -> DiceSystem \| None` | the game's dice rules. None: the core's own dice | `None` |
| `roll_log(table) -> RollLog \| None` | where rolls are kept. None: rolls are not logged, and the table has no `rolls` capability | `None` |
| `page_config(request, table) -> dict` | the host's part of the table page's config, see [Page config](#page-config) | `{}` |
| `table_props(table, props)` | the 3D props `table` offers: a subset of `props`, a queryset of the active props | `props` |
| `table_created(table, user) -> None` | called by the core when it creates a table, inside that transaction: the place for a starting layout | nothing |

### Token sources { #token-sources }

A `TokenSourceProvider` links tokens to the host's records (characters, foes, vehicles). A
token stores the reference `{"provider", "kind", "id"}` (`SourceRef`, all non-empty strings,
opaque to the core) in `TableObject.source`.

| member | contract |
|---|---|
| `id: str` | the provider's id, the `provider` of its references |
| `kinds(table) -> list[SourceKind]` | the token picker's groups: `id`, `label`, a heading `group` that gathers several kinds, and `filters` (`SourceFilter`: `id`, `label`, `choices` as `(value, label)` pairs) |
| `list(table, user, query, kind, filters) -> list[SourceEntry]` | the picker's entries for the GM, filtered by the search text, a kind id (or None) and `{filter id: value}`. An entry's `group` is the `SourceKind.id` it is listed under, empty for its `ref.kind`, so an NPC can be listed apart and still be referenced as a `character` |
| `resolve(table, ref) -> SourceRecord` | the record of `ref`, `LookupError` if it isn't in the table's game. The record gives the token's `name`, `image_url` (sent to everyone at the table), `footprint` in grid cells, initial `data`, `mirrored_keys` (the keys kept equal to the source), `owner_user_ids` (they control its tokens), `frame_user_id` (whose token frame it wears) and `initiative` (`InitiativeSpec`: a dice expression and tie-breaks). Cached per table and reference |
| `image(table, ref, user, size) -> str \| None` | the source's whole portrait for `user`, permission-checked, or None. `size` is the portrait size the core asks for, in pixels (1024 today). This one may be private, unlike `image_url` |
| `apply_token_patch(token, patch) -> dict` | called inside the core's transaction when a client changes a linked token's `data`, never for moves. Write the mirrored keys that the source takes to the source, and return the patch to store |
| `policies() -> list[DataKeyPolicy]` | who may write each `data` key and who sees it (§5.3): `kind` (`"*"` for every kind), `key`, `writable_by` (`server`, `gm`, `controller` or `player-permission:<switch>`), `visible_to` (`all` or `gm`), `hidden_by` (a GM switch key in the same `data`) and `when` (`{"source.provider" or "source.kind": value}`). The first policy per key wins. A key without a policy is refused on write |

When a source changes or goes away, the host calls `api.sync_source` or `api.source_removed`
([below](#api)).

### Libraries { #libraries }

A `LibraryProvider` offers content the GM can add to a table: plot elements, wiki pages, packs.

| member | contract |
|---|---|
| `id: str`, `label: str` | the library's id (unique per table) and its name in the library panel |
| `keep_kinds` (optional) | what `keep_as` turns objects into: `[{"kind", "label", "objects"?}]`, `objects` being the table object kinds it takes (any kind without it). Without it the client offers no keeping. A malformed entry is left out and logged |
| `browse(table, user, query, path) -> list[dict]` | the entries under `path` (None for the top) that match `query`: `{"id", "name", "kind", "image_url"?, …}` |
| `add(table, user, entry_id, at) -> list[dict]` | the objects an entry becomes, at `at` (`{"x", "y"}`): each `{"kind", "name"?, "width"?, "height"?, "data"?, "source"?, "hidden"?, "file"?, "content_type"?}`, with `file` as bytes or a file object. The core checks, places and creates them, all or none, and never fetches a URL. `LookupError` for an unknown entry |
| `keep_as(table, user, obj, kind, name) -> dict \| None` (optional) | turn `obj` into library content of a `keep_kinds` kind. None: not kept. The core sends the object again afterwards, with what `extend_object` now adds |

### Dice and the roll log { #dice }

| member | contract |
|---|---|
| `DiceSystem.id: str`, `.spec: dict` | the system's id (also the key of its `RollResult.ext`) and its dice spec (§8.5) |
| `DiceSystem.parse(expression)` | the parsed roll, the system's own type. `ValueError` on bad input |
| `DiceSystem.evaluate(plan, context, rng) -> RollResult` | roll `plan` with `rng`. The result has `expression`, `dice` (`DieFace`: `sides`, `value`, `exploded`, `rerolled`), `total`, `classes`, `detail` and `ext` (JSON for the system's client plugin, keyed by the system's id, at most 4096 bytes encoded) |
| `DiceSystem.initiative(record, token) -> InitiativeSpec \| None` | how `token` rolls initiative, with its source's record (or None) |
| `RollLog.record(game, table, user, actor, result, visibility, entry)` | keep a roll. `actor` is the token's `SourceRef` or None, `entry` the roll's log entry as JSON (with `roll_id` and `at`). Store `entry` as given. Returns the stored record, or None when the roll isn't logged |
| `RollLog.history(game, user, cursor, limit)` | a page of the rolls `user` may see, newest first: `{"records": [entry, …], "cursor": <the next older page's> or None}`, at most `limit` entries as `record` got them. The cursor is the host's own text, None asks for the newest page |

Rolls made outside the table reach it through `api.broadcast_roll`, and a host that logs them
itself stores `api.roll_log_entry` of the returned message ([below](#api)).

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
| `identity.myActors` | the user's own characters: `[{"id", "name", "image_url"?, "full_image_url"?}]`. Only the GM and players get it |
| `identity.me.locked` | the table opens locked (a master table) |
| `host.sheets` | the sheet and panel pages (§7.14): URL templates `character`, `foe`, `pet` and `vehicle` with `{id}` (a character's id, or the token's id for the others), and `origins`, the origins the sheets may come from besides the table's own. Only the GM and players get it. A kind without a URL has no panel. This is the sheet contract, in place of `SheetProvider` |
| `host.theme` | `{"skin": "<plugin>:<name>"}`, a skins registry entry, or an empty `skin` for the core's own look |

Any other key raises `ImproperlyConfigured`. The rest (members, token sources, libraries, roll
log, props, preferences, files, plugins) the core fills from the methods above.

## The API a host calls { #api }

`taflor_server.api` is the public server API (§9.4). The names it exports in 0.5 are stable.

| function | what |
|---|---|
| `sync_source(ref, values)` | a source's mirrored keys changed: write `values` (`{key: value}`, None removes the key) into the `data` of every token that links `ref`. Tokens that already match are left alone, tokens are locked in primary key order, and clients get the changed tokens after the commit. Returns the changed tokens. Call it from the host's signals |
| `source_removed(ref)` | the source is gone: its tokens lose the link and keep their last data |
| `object_changed(obj)` | send `obj` again after something the host shows of it changed (`extend_object`, a source's name or picture) |
| `members_changed(table)` | the members of `table` changed (who plays, whose frame tokens wear): clients get fresh looks, and the data-key policies are read again |
| `clone_table(table, to_game, remap=None, keep=None, *, name=None, created_by=None, object_map=None)` | copy `table` with its objects into `to_game` and return the copy. Files are copied, controllers and combat are not, battlemaps keep their fog settings but start unexplored. `remap(ref)` gives each source's reference in the new game, None drops the object. `keep(obj)` drops others. `object_map` is filled with `{original pk: copy}` for the host's own links |
| `snapshot(table, as_role="gm")` | the table as someone with that role would get it: table, capabilities and the visible objects in their shape, for pages without a socket |
| `shape_objects(table, objects, for_gm, host=None)` | the wire shapes of `objects` |
| `broadcast_roll(table, result, user=None, *, name=None, header="", description="", token=None, actor=None, record=False)` | show a roll made outside the table, as `dice.rolled`, once committed. Returns the message. With `record` the core logs it in the host's `RollLog` |
| `roll_log_entry(message, token=None)` | the log entry of a message `broadcast_roll` returned, for a host that logs the roll itself |
| `show(game, showcase)` | show a showcase (`{"kind", "name", "image_url"}`) on every table of `game`, or hide it with None |
| `people(table)`, `tables_with_people(game)` | who is at a table now, and which of a game's tables have someone at them |
| `place_free(table, x, y, width, height, layers=None)` | a free spot for a new object, inside the transaction that creates it |
| `table_lock(table)` | the table's advisory lock until the transaction ends (§5.7) |
| `save_file(field_file, name, content, save=True)`, `remove_files_on_error()` | store a file so that a rolled-back transaction removes it again |
| `SourceRef` | the source reference type, as in `taflor_server.host` |

The operations that create and change tables and objects (`create_table`, `create_object`, …)
are coming in 0.6.x.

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

Their other fields, querysets and constants are coming in 0.6.x.

A token's link to its source is not a foreign key but the reference in `TableObject.source`:
`{"provider": <the provider's id>, "kind": <the provider's kind>, "id": <the record's id>}`, all
three non-empty strings (`SourceRef`). A host whose records have integer keys stores
`str(pk)` as `id`, and keeps `kind` to the kinds its provider resolves, for example
`character`, `foe`, `pet` and `vehicle`. `api.sync_source`, `api.source_removed` and
`api.clone_table`'s `remap` take the same `SourceRef`.

## Settings { #settings }

| setting | what |
|---|---|
| `TABLE_HOST` | the host class as a dotted path. Without it, `DefaultHost` |
| `STATICFILES_FINDERS` | lists `taflor_server.bundled.BundledPluginsFinder` next to Django's two finders. It serves the bundled plugins as `table/plugins/<id>/…`. Without it, `manage.py check` reports `taflor_server.E001` |
| `TABLE_TRUSTED_PROXIES` | the addresses or networks of the reverse proxies in front of the server, whose `X-Forwarded-For` names the client. Empty (the default): the client is `REMOTE_ADDR`. Name only the proxies, never a network clients sit in. A bad entry stops the start |
| `TABLE_ADOPTED_MIGRATIONS` | the migration names of a previous app with the label `table`, for `manage.py taflor_adopt_tables`, which records `table.0001_taflor_initial` on a database whose tables match it (§14.3) |
| `TABLE_CSP` | the table page's Content Security Policy (§10.9): `"report-only"` (the default) reports violations and blocks nothing, `"enforce"` blocks and reports them, `False` sends no policy. `True` means `"report-only"`, any other value stops the start |
| logger `taflor_server.csp` | the CSP reports, as warnings, rate-limited per client and in total. Route it into the host's web log |
| `CSRF_FAILURE_VIEW` (optional) | `"taflor_server.csrf.csrf_failure"` answers a refused JSON request with the code `csrf.failed` (403), which the table client reads as "reload for a new token". Without it the host's own view answers |

The app is `taflor_server` in `INSTALLED_APPS`. Its URLs are `taflor_server.urls` (namespace
`table`), its websocket routes `taflor_server.routing.websocket_urlpatterns`.
