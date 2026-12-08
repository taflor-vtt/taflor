---
id: example-client
summary: "The client plugin lantern with every file: manifest, entry module with a table effect, a menu entry and a tool, labels and tests."
kind: reference
since: 0.11.0
applies_to: pre-release
---

# Client plugin: lantern { #example-client }

`lantern` adds a table effect of glowing motes, an entry in the empty table's context menu and a
tool on the key ++n++. It runs JavaScript in the table page, so it is tier T3, and only an instance
admin installs it. [Client plugins](../plugins.md) explains each part.

```text
lantern/
├── table-plugin.json
├── main.js
├── i18n/
│   ├── en.json
│   └── de.json
└── tests/
    └── test_lantern.mjs
```

## table-plugin.json { #manifest }

The manifest names the entry module, declares the effect `glow` and a switch for it in the
Performance tab.

```json
--8<-- "plugins/lantern/table-plugin.json"
```

## main.js { #entry }

`activate` registers the effect, contributes the menu entry and registers the tool. The loader
takes all three back when the plugin stops.

```js
--8<-- "plugins/lantern/main.js"
```

## i18n/ { #labels }

```json
--8<-- "plugins/lantern/i18n/en.json"
```

```json
--8<-- "plugins/lantern/i18n/de.json"
```

## tests/test_lantern.mjs { #tests }

The tests check the manifest, start the plugin through the testkit, check that it registers only
what it declares and under its own name, and run the effect for 120 frames against the frame
budget ([Testing a plugin](../testing.md)).

```js
--8<-- "plugins/lantern/tests/test_lantern.mjs"
```

A plugin for release bundles `main.js` and what it imports into one module ([Shipping one
module](../plugins.md#bundling)). `lantern` has a single module, so it ships as it is.
