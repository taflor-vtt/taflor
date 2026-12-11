---
id: example-content
summary: "The content plugin sea-patterns with every file: manifest, data file, SVG tiles, labels and tests."
kind: reference
since: 0.11.0
applies_to: pre-release
---

# Content plugin: sea-patterns { #example-content }

`sea-patterns` adds two patterns for the table cloth, *Waves* and *Dots*. It has no code and no
CSS, so it is tier T0, and a game master may install it into their own game. [Your first
plugin](../first-plugin.md) builds it step by step, and [Content plugins](../content-plugins.md)
covers the catalogues such a plugin can fill.

```text
sea-patterns/
├── table-plugin.json
├── patterns.json
├── tiles/
│   ├── waves.svg
│   └── dots.svg
├── i18n/
│   ├── en.json
│   └── de.json
└── tests/
    └── test_sea_patterns.mjs
```

## table-plugin.json { #manifest }

The manifest declares the two patterns of the registry `clothPatterns` and the file that defines
them.

```json
--8<-- "plugins/sea-patterns/table-plugin.json"
```

## patterns.json { #data }

One entry per short name: its label key, its tile, the tile's size and the size of its features.

```json
--8<-- "plugins/sea-patterns/patterns.json"
```

## tiles/ { #tiles }

Seamless SVG tiles in white with transparency. The table colours them.

```svg
--8<-- "plugins/sea-patterns/tiles/waves.svg"
```

```svg
--8<-- "plugins/sea-patterns/tiles/dots.svg"
```

## i18n/ { #labels }

The names of the two patterns, in English and German.

```json
--8<-- "plugins/sea-patterns/i18n/en.json"
```

```json
--8<-- "plugins/sea-patterns/i18n/de.json"
```

## tests/test_sea_patterns.mjs { #tests }

The tests check the manifest and the files it names, start the plugin through the testkit, and
check that both patterns are registered with a tile inside the plugin. Run them with
`node --test tests/*.mjs` ([Testing a plugin](../testing.md)). Leave the folder out of the zip you
publish.

```js
--8<-- "plugins/sea-patterns/tests/test_sea_patterns.mjs"
```
