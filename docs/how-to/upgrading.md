---
id: upgrading
summary: What a host checks and changes when it moves its pin to the next Taflor release, starting with 0.5 to 0.6.
kind: how-to
since: 0.6.0
applies_to: pre-release
---

# Upgrading a host { #upgrading }

A host that embeds Taflor pins one release ([Pinning a release](../explanation/releases.md#pinning)).
Moving the pin always takes the same steps: read the changelog sections between the two releases,
bump the pin, run `manage.py migrate` and `manage.py collectstatic`. This page adds what a host
checks for each minor release. In the changelog, the entries a host has to look at start with
"Hosts upgrading from X.Y:".

## From 0.5 to 0.6 { #from-0-5 }

0.6.0 breaks nothing a host relies on. It has no new migration, the protocol stays at 3 and the
page config at version 1, and everything new in `taflor_server.host` is optional with a default
in `DefaultHost`. A host that only uses `taflor_server.api` and the host interface bumps the pin
and runs `collectstatic`. Behaviour did change in a few places, though, and two of them need a
look at the host's code: the token picker's search and filters, and private imports.

### Check your token source provider { #provider-filters }

The GM's token picker no longer filters the list in the browser. It sends the search text, the
chosen kind and that kind's filters to `/sources/`, and `TokenSourceProvider.list(table, user,
query, kind, filters)` has to apply them. A provider that ignored `query`, `kind` or `filters`
because the picker narrowed its list anyway now shows every source whatever the GM types.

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
exports what hosts used to import from elsewhere ([Server API](../reference/api.md)):

| instead of | use |
|---|---|
| `operations.create_object(...)`, `update_object`, `delete_object` and the other operations | `api.create_object(...)` and the rest of [the operations](../reference/api.md#operations) |
| `TableObject.KIND_TOKEN`, `KIND_IMAGE`, ... | `api.KIND_TOKEN`, `api.KIND_IMAGE`, ... |
| `obj.source_ref` | `api.source_of(obj)` |
| `TableObject.objects.filter(source=...)` | `api.objects_with_source(ref, table=None)` |
| `Table.objects.filter(game=...)` | `api.tables(games)` |
| `Game.objects.create(...)` | `api.create_game(key, name, system="")` |
| `TableObject.objects.select_for_update()` on a row to serialise a change | `api.table_lock(table)` |

Foreign keys to the table's models stay as they are, named by label (`"table.Game"`,
`"table.TableObject"`). [What a host may read](../reference/api.md#stable-fields) lists the model
fields that are stable.

Two operations refuse more than the private functions of 0.5 did. `api.create_object` refuses a
kind the table doesn't offer, as the socket does: a die on a table without the `dice` capability
raises `ProtocolError` with the code `capability.missing`. `api.keep_from_table` refuses an object
of another table.

### Decide what the new settings say { #new-settings }

- Fog: `SourceRecord.reveals_fog` is true by default, so every owned source reveals fog as in
  0.5. Set it false for sources that belong to a player but explore nothing for them, such as
  pets or vehicles. Their tokens are still never fogged for their player.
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

- Your own client plugins: `TABLE_HOST_PLUGIN_DIRS` lists directories of plugins the host
  ships (its system plugin, skins, panels). The server runs them like its bundled plugins, on for
  every table. A plugin id that is taken already stops the server at start
  ([A host's own plugins](host-plugins.md)).
- Skins: the table page now applies the skin the page config names in `host.theme.skin`. A
  host that set it in 0.5 sees the skin's colours, sizes, heading font and stylesheet from 0.6.0
  on, where 0.5 ignored it.
- Duplicated objects: a client's `object.duplicate` copies the table object but not the
  host's own links to it. Connect a receiver to `api.objects_duplicated` to copy them
  ([Signals](../reference/api.md#signals)). It runs inside the transaction, and an exception rolls
  the duplicate back.
- Keeping refused with a reason: `LibraryProvider.keep_as` may raise `api.KeepRefused(message)`
  to refuse with a text for the GM, and `api.AlreadyKept(kept)` for an object it kept before. The
  table then answers 409 `keep.already` and names what was kept, with a link when `kept` has a
  `url`. Returning `None` still refuses, with a general text.
- Syncing per table: `api.sync_source` takes `keys`, `for_table(table, values)` and
  `dry_run`, for hosts whose tables show a source differently
  ([Keeping tables in step](../reference/api.md#sync)).
- The roll log: an initiative roll's log entry has `initiative: true`, so a `RollLog` can keep
  a character's latest initiative from it. `color_user_id` is now the colour of the rolled-for
  source's player (`frame_user_id`, else its only owner), null for NPCs and foes, and the
  roller's own for a roll without a source.
- Table documents: `api.docs` serves tables and their objects as Markdown documents, for
  example to an MCP server, with registries for a host's own kinds and documents.

### What players and game masters notice { #visible-changes }

These need nothing from the host, but its users will see them:

- The token picker groups sources under the host's kinds and offers their filters.
- A roll for a character shows in its player's colour, also when the GM rolls it.
- "Roll all NPCs" asks for the combatants without a way to roll instead of skipping them.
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
5. If you link your records to table objects, connect `api.objects_duplicated`.
6. If you set `host.theme.skin`, check that the skin's plugin is there, shipped through
   `TABLE_HOST_PLUGIN_DIRS` if it is your own.
