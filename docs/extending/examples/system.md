---
id: example-system
summary: "The game system pbta-system with every file: manifest, character schema, sheet page, the sheet protocol helper and tests."
kind: reference
since: 0.11.0
applies_to: pre-release
---

# Game system: pbta-system { #example-system }

`pbta-system` is a small Powered-by-the-Apocalypse system: characters with four stats and a harm
clock, a sheet, and rolls of 2d6 plus a stat that miss, hit weakly or hit strongly. Its sheet runs
in a sandboxed frame, so it is tier T2, and it has no code that runs in the table page.
[Systems](../systems.md) explains each part.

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

## table-plugin.json { #manifest }

The manifest declares the document type `actor/character` with its schema, starting data and token
mapping, the dice with three result classes and a named roll, the frames folder and the sheet.

```json
--8<-- "plugins/pbta-system/table-plugin.json"
```

## schemas/character.json { #schema }

The character's data: four stats from -3 to 3, the harm clock, a look that every reader of the
character sees, and notes.

```json
--8<-- "plugins/pbta-system/schemas/character.json"
```

## frames/ { #frames }

`sheet.html` is the page the table opens for a character:

```html
--8<-- "plugins/pbta-system/frames/sheet.html"
```

`sheet.js` connects to the table and shows the character. In play a click on a stat rolls and a
click on the harm clock marks harm. Its owner and the GM can switch to edit mode, where the name,
the look, the stats, the size of the harm clock and the notes are fields. A new character opens in
edit mode. The page brings its texts in English and German and picks them by the language in
`hello`:

```js
--8<-- "plugins/pbta-system/frames/sheet.js"
```

`sheet.css` takes the table's colours from the custom properties the table sends:

```css
--8<-- "plugins/pbta-system/frames/sheet.css"
```

`taflor-sheet.js` is an unchanged copy of the testkit's `src/taflor-sheet.js`, the page's side of
the [sheet protocol](../reference/sheet-protocol.md). Copy it from the testkit of the Taflor
version you test against. It is MPL-2.0, while the rest of the example is CC0-1.0, so the manifest's
`license` is `CC0-1.0 AND MPL-2.0` and `LICENSES/MPL-2.0.txt` carries the MPL's text.

## tests/test_pbta_system.mjs { #tests }

The tests check the manifest and every file it names, validate characters against the schema with
Ajv, check the starting data and the dice classes, and run `sheet.js` against a scripted table: it
shows its character, rolls, marks harm, switches to edit mode and saves each field there, opens a
new character in edit mode, hides the switch from a reader who may not write, handles a conflict
and reads again on `refresh`. In a
repository of its own, the plugin needs `@taflor/testkit` and `ajv` as development dependencies.

```js
--8<-- "plugins/pbta-system/tests/test_pbta_system.mjs"
```

The plugin's release, without its tests, is
`https://lorebase.eu/taflor/plugins/releases/download/pbta-system@1.1.0/pbta-system-1.1.0.zip`.
