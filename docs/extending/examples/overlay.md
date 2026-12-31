---
id: example-overlay
summary: "The client plugin map-places with every file: names on a map that keep their size at every zoom and can be clicked, with ctx.ui.imageOverlay."
kind: reference
since: 1.10.0
---

# Image overlay: map-places { #example-overlay }

`map-places` writes the names of places on a map called "Kesterby". The names keep their size on the
screen at every zoom, and a click on a place or on its name shows a message. Players can click only
the places they have explored. The plugin needs plugin API 1.1, which came with Taflor 1.10.
[Overlays on images and maps](../plugins.md#image-overlays) explains the calls.

```text
map-places/
├── table-plugin.json
├── main.js
├── i18n/
│   ├── en.json
│   └── de.json
└── tests/
    └── test_map_places.mjs
```

## table-plugin.json { #manifest }

An overlay isn't declared in the manifest. `api` names the version that has it.

```json
--8<-- "plugins/map-places/table-plugin.json"
```

## main.js { #entry }

`match` picks the maps the plugin knows. `mount` fills the element once per map. `update` runs when
the camera came to rest: it scales the names back to their size on the screen and sets the points
again, each with a box for its dot and one for its name.

```js
--8<-- "plugins/map-places/main.js"
```

## i18n/ { #labels }

```json
--8<-- "plugins/map-places/i18n/en.json"
```

```json
--8<-- "plugins/map-places/i18n/de.json"
```

## tests/test_map_places.mjs { #tests }

`imageOverlayBench` of the testkit is a table with one map on it. It runs the overlay as the page
does, moves the camera and clicks spots of the map ([Testing a plugin](../testing.md)).

```js
--8<-- "plugins/map-places/tests/test_map_places.mjs"
```
