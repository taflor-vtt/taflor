---
id: systems
summary: "Writing a system plugin, the rules of a game: document types with their JSON Schemas, starting data, the declarative dice, the token mapping, sheet pages in a sandboxed frame, migrations, tests and the release archive."
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Systems { #systems }

A [system](../glossary.md#system) is a game's rules: what its characters and other
[documents](../glossary.md#document) hold, how its dice read, what its sheets show and how its
tokens follow its characters. A system is a plugin of kind `system`. A game uses one system, which
its game master picks when creating the game and can change on the game's page while the game
has no documents of the current one ([Managing a game](../using/managing-a-game.md#system)). The
bundled `standard` rolls plain dice and has no documents.

A system plugin is data and pages, and the server runs none of its code. The manifest declares the
document types with their JSON Schemas, the dice as data, the sheet pages and the token mapping.
The sheets are pages in a sandboxed frame, which makes the plugin tier T2. Rules the dice data
can't express are Python that a [host](../glossary.md#host) provides ([Dice beyond the
spec](dice.md)).

The running example is a small Powered-by-the-Apocalypse system, `pbta-system`: characters with
four stats and a harm clock, a sheet, and rolls of 2d6 plus a stat that miss on 6 or less, hit
weakly on 7 to 9 and hit strongly on 10 or more. [Game system](examples/system.md) in the
examples shows all its files, and its tests run in Taflor's checks.

## The manifest { #manifest }

```json
--8<-- "plugins/pbta-system/table-plugin.json"
```

```text
pbta-system/
├── table-plugin.json
├── LICENSES/
│   └── MPL-2.0.txt
├── schemas/
│   └── character.json
├── frames/
│   ├── sheet.html
│   ├── sheet.js
│   ├── sheet.css
│   └── taflor-sheet.js
└── tests/
    └── test_pbta_system.mjs
```

A system needs `api`, the plugin API versions it works with. `dice` and `extends` are allowed only
in a system, and a client plugin may use `types` and `migrations` only for its own state documents. Everything the sheet page loads lies in the `frames` folder.

## Document types { #types }

`types` declares what the game's documents may be, by type and subtype. The example has one type,
`actor`, with the subtype `character`. Each subtype has:

- `schema`: the JSON Schema of the document's data, a file of the plugin
- `schemaVersion`: the version of that schema, starting at 1 ([Migrations](#migrations))
- `playerCreatable`: whether players may create such documents. The game master always may.
- `title`: the subtype's name in each language, for the table's *Add* menu
- `initialData`: what a new document starts with ([below](#initial-data))
- `token`: for an actor, how it becomes a token ([The token mapping](#token-mapping))

The server checks every change to a document against its schema and refuses anything else with
`doc.invalid` and the path that failed:

```json
--8<-- "plugins/pbta-system/schemas/character.json"
```

The schema can't relate two values, such as `harm.left` being at most `harm.max`. The example's
sheet shows a `left` above `max` as no harm, so an edit by the game master can't break the clock.

A document schema may be up to 256 KiB and 8,192 nodes, with the keywords an [object kind's
schema](object-kinds.md#data-schema) may use. A document holds at most 256 KiB of data, nested at
most 32 levels.

Who reads a document is set per document, from none to owner. The game master may do everything,
the player who creates a character owns it, and the game master gives others access. A reader with
the level *limited* sees the name, the picture and the top-level keys whose property carries
`"x-taflor-limited": true`. In the example that is the character's `look`, so the other players
see what a character looks like and nothing of their stats. [The document
API](reference/documents.md) has the levels and the rest of the store.

### Starting data { #initial-data }

A new document starts with `initialData`, and what its creator sends goes over it. The merge is
shallow: a key the creator sends replaces the starting value of that key whole, so
`{"stats": {"cool": 1}}` would drop the other three stats. Code that creates documents should send
whole top-level values.

Without `initialData` a new document starts with the `default` values of its schema, for the keys
its creator leaves out. The install refuses `initialData` that doesn't fit the schema. A `default`
that doesn't fit its own subschema makes such creates fail, with an error that names the system
and the subtype, so check your defaults.

In the table's *Add* menu, everyone who may create a subtype finds an entry *New* followed by its
`title`, here *New Character*. It creates the document, which its creator owns, and opens its
sheet.

## Dice { #dice-spec }

`dice` describes how the game rolls, as data that the server and the browser read alike. An
expression is one dice term with whole-number modifiers, such as `2d6+1`, `4d6kh3`, `3d10>=8` or
`1d6!`. [Dice notation](reference/dice-notation.md) has the whole syntax. The spec adds:

- `classes`: names for ranges of the result. A roll gets every class whose range holds, and the
  first one with a `label` is the line under the total in the dice tray and the dice log. The tray
  and the log colour `success`, `fail`, `crit` and `megacrit`, and pass other names on, such as
  the example's `weak-hit`.
- `rolls`: named rolls that a sheet or the tray rolls as `@<name>`, here `@act`.
- `explode` and `success`: defaults for every roll.
- `initiative`: the expression a token rolls when its source names none.

A roll's expression has plain numbers, so a sheet adds the stat it reads from its character
(`2d6+2`, `2d6-1`). Only the token mapping's `initiative` may name a number of the actor's data.
With classes that carry a label, a system needs no code for the line under the total.

## The token mapping { #token-mapping }

An actor subtype's `token` block says how an actor becomes a token:

- `health` names where the current value and the maximum lie in the actor's data, as JSON
  Pointers. The token's health bar follows the actor, and a change on the token goes back to the
  actor with the writer's own access.
- `initiative` is the actor's initiative roll. Its modifiers may name numbers of the actor's data,
  as in `2d6+@{/stats/cool}`. A pointer to nothing, or to something that isn't a whole number,
  counts 0.

The game master places an actor's token from the token picker, which lists the game's actors by
subtype. On a standalone instance the picker lists them for every game whose system declares
document types. A host adds them with `api.documents.provider()` ([Host
interface](reference/host.md#docs-provider)).

## Sheets { #sheets }

A sheet is a page in the plugin's `frames` folder, declared in `sheets` for a kind of document:
`{"kind": "actor", "url": "frames/sheet.html?ref={ref}"}`. The table opens it in a frame that is
sandboxed to an opaque origin and loads it from `/plugin-frames/<id>/<version>/`. The page has no
cookies and no access to the table page. It talks to the table only through the [sheet
protocol](reference/sheet-protocol.md): it reads and writes its own document and asks the table
to roll.

Copy `taflor-sheet.js` from the testkit (`testkit/src/taflor-sheet.js`) into the frames folder. It
has no imports, answers the table's handshake and pairs requests with their answers. The file is
MPL-2.0, so a plugin that ships it names `MPL-2.0` in its `license`, next to its own licence, and
carries the licence's text as `LICENSES/MPL-2.0.txt` ([Getting listed](publishing.md#listing)).
The example's page connects and reads its character. A character nobody has written to yet is
at revision 1, and its sheet opens in edit mode for its owner:

```js
--8<-- "plugins/pbta-system/frames/sheet.js:46:87"
```

The sheet has two modes, play and edit. In play a click on a stat rolls and a click on the harm
clock marks harm. In edit mode the name, the look, the stats, the size of the harm clock and the
notes are fields. The mode belongs to the viewer and is never saved with the character. A
document carries the reader's `access` level, and only a reader with level 3, the owner or the
GM, sees the button that switches the mode:

```js
--8<-- "plugins/pbta-system/frames/sheet.js:89:103"
```

Each change goes to the server as soon as the viewer leaves the field. The writes wait for each
other, so the second of two quick changes is based on the revision the first one returned:

```js
--8<-- "plugins/pbta-system/frames/sheet.js:205:241"
```

It marks harm and rolls:

```js
--8<-- "plugins/pbta-system/frames/sheet.js:286:307"
```

The name belongs to the document, not to `data`, so the patch's path is `/name`. Everything in
the schema goes under `/data`. A new character is called "Character (new)", after the subtype's
`title`, until its sheet renames it.

`sheet.update` takes a JSON Patch and the revision it is based on. A change based on an old
revision is refused with `doc.conflict`, and the sheet says so and reads the character again. The
table sends `refresh` when somebody else changes the character (since Taflor 1.8, before that only
when the token's data changed), and the sheet reads it again then too
([When `refresh` comes](reference/sheet-protocol.md#refresh)). The table's skin reaches the page as `--table-*` custom properties, in `hello` and in `theme`.

A kind of document has one sheet. Two entries in `sheets` with the same `kind` are refused at
install, as the table would refuse the plugin. A page for several subtypes looks at the `subtype` of
its document and shows each in its own way.

A sheet has its own document and the ones embedded in it. One that shows or changes others, such as a
game master's board over all characters, needs Taflor 1.8 and the permission `documents` in the
manifest ([Other documents of the system](reference/sheet-protocol.md#docs)).

### Rules content in a plugin of its own { #content-packs }

Catalogues such as spells, weapons or monsters can live in a [content plugin](content-plugins.md)
next to the system. It names the system in `systems`, holds its data as JSON files, and needs no
`contributes` for them:

```json
{
  "manifestVersion": 2,
  "id": "saga-content",
  "version": "1.0.0",
  "kind": "content",
  "title": {"en": "Saga: spells"},
  "description": {"en": "The spells of Saga."},
  "license": "CC0-1.0",
  "systems": [{"id": "saga-system"}],
  "requires": [{"id": "saga-system", "version": "^1.0"}]
}
```

Since Taflor 1.8 the system's sheets find the packs of their game in `sheet.content` and read the
files with `sheet.getContent(id, path)` ([Content packs](reference/sheet-protocol.md#content)).
`systems` decides which sheets get the pack. A version range there is information only, while one
in `requires` keeps the pack from being switched on with another version. The sheet should work
without a pack as well, because a game may have none.

## Migrations { #migrations }

Raising a subtype's `schemaVersion` needs a migration entry for the new version. Each entry moves
the documents of one subtype from the version before to `to`, with declarative steps: `rename`,
`move`, `delete`, `default` and `map`. A version 2 of the example's character with a list of bonds
could start every character with an empty list:

```json
"migrations": [
  {"type": "actor", "subtype": "character", "to": 2,
   "steps": [{"op": "default", "path": "/bonds", "value": []}]}
]
```

The install checks that there is exactly one entry for every version from 2 up to each subtype's
`schemaVersion`, in order.

The server migrates a game's documents when the game moves to the new version of the plugin: when
its game master or an admin updates it or pins it, or with "Update all games". It migrates all of
them or none. If one document fails the new schema, the change is refused with the reason, and
nothing moves. In the management screens a migration may take about three seconds. A larger game
is refused there, with the command that migrates it on the server:

```sh
taflor plugin update <system> --version <version> --game <game key>
```

A move back to a version below the documents' schema version is refused. A game master who needs
the old version restores the game from an export ([Backup and restore](../hosting/backup.md)).

## Testing and publishing { #publishing }

The example's tests check the manifest and every file it names, validate a character against the
schema, check the dice classes, and run the sheet page against a scripted table in Node:

```sh
node --test tests/test_pbta_system.mjs
```

The release archive is a zip of the plugin folder without `tests/`. Leave your tests out of it:
JavaScript outside the frames folder makes a plugin T3, and admins would have to trust code they
don't need. The example's release is `pbta-system-1.1.0.zip` in
[taflor/plugins](https://lorebase.eu/taflor/plugins/releases) ([Publishing](publishing.md)). An admin
installs such an archive under *Manage > Plugins* ([Installing plugins](../hosting/plugins.md)),
where the review shows it as T2 with its document types, sheets, named rolls and result classes.
