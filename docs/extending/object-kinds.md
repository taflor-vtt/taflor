---
id: object-kinds
summary: "Adding an object kind in a client plugin: the half the server enforces in the manifest, the browser half in code, the data schema and its limits, what players may change, and what happens when the plugin is off."
kind: how-to
since: 0.11.0
applies_to: pre-release
---

# Object kinds { #object-kinds }

Every [object](../glossary.md#object) on a table has a kind: `token`, `note`, `image` and the
others. A [client plugin](plugins.md) can add an [object kind](../glossary.md#object-kind) of its
own. The kind has two halves. What the server enforces is declared in the manifest, because the
server never runs plugin code. What only the browser needs, the class that draws the object, is
registered in JavaScript. The loader merges the two.

The bundled plugins `measure`, `paths`, `markers`, `gminfo`, `dice` and `media` are kinds built
this way, in `server/taflor_server/plugins/`.

!!! note "Creating objects of a plugin's kind"
    A plugin creates and changes objects with [`ctx.objects`](plugins.md#objects), since plugin
    API 1.2 (Taflor 1.11). `ctx.objects.create("handout-card", {x, y, data})` makes one of the kind
    below. It needs the permission `objects.write` in the manifest. The bundled kinds use fields
    that only bundled plugins may use.

## The manifest half { #manifest }

```json
"contributes": {
  "objectKinds": {
    "handout-card": {
      "layer": "objects",
      "snap": "cell",
      "carriedByMaps": true,
      "unit": "px",
      "minSize": 32,
      "maxSize": null,
      "fixedSize": false,
      "defaults": {"width": 240, "height": 180, "data": {"text": ""}},
      "playerFields": {"create": true, "update": ["x", "y", "data.text"]},
      "dataSchema": "data/handout-card.schema.json"
    }
  }
}
```

- `layer`: `map`, `objects` (the default) or `tokens`. A plugin adds no layers of its own.
- `snap`: `cell` (the default) or `none`. With `cell`, an object about a cell or larger aligns its
  edges with the grid of a battlemap, and a smaller one is centred in a cell. The table snaps when
  someone places or moves an object, unless the battlemap's "Snap to grid" is off. The server
  stores the position it receives and doesn't check it.
- `carriedByMaps`: whether a battlemap takes the object along when it moves or is scaled. `true`
  carries it like a token, by its centre and sized to the new grid in whole cells.
  `{"keepsSize": true}` carries it like a measurement: scaled with the grid, never rounded to
  cells.
- `unit`: `px` or `cell`, the unit of `minSize`, `maxSize` and the default size.
- `minSize`, `maxSize`, `fixedSize`: the server clamps sizes to these. A `fixedSize` kind keeps
  its default size.
- `defaults`: the size and data a new object starts with.
- `playerFields`: what players may do, below.
- `dataSchema`: the JSON Schema of the object's `data`, a file of the plugin. It is required.

The table stores the kind as `<plugin>:<name>`, here `lantern:handout-card` for the plugin
`lantern`.

## The browser half { #client }

The entry module registers the kind with a class that extends `TableObject` from `@taflor/api`:

```js
import { TableObject } from "@taflor/api";

class HandoutCard extends TableObject {
  renderContent() {
    this.content.textContent = this.data.data.text ?? "";
  }
}

export default {
  activate(ctx) {
    ctx.registry.objectKinds.register("handout-card", {
      Class: HandoutCard,
      label: "kind.handoutCard",
      inspector: [{ id: "text", label: "kind.handoutCard", mount(element, objects, update) {} }],
      menu: (object, selection, at, access) => [],
    });
  },
};
```

`renderContent()` fills `this.content`, the element inside the object, and runs again when the
object's data changes. The element draws no box of its own (no shadow, background or border). A
kind that should look like a card styles it in its plugin's CSS, through a class that
`renderContent()` adds to it. `this.data` is the object as the table has it, with its own data in
`this.data.data`. `inspector` adds fieldsets to the inspector, as
[`ctx.ui.inspector.fieldset`](plugins.md#mounts) does, and `menu` adds a group of entries to the
object's context menu.

A resize keeps the object's aspect ratio unless the user holds ++shift++. With `freeResize: true`
the width and the height resize on their own, and ++shift++ changes nothing, as for a note. The
field is new in Taflor 1.7.

A registration may repeat a manifest field only with the same value. A different value throws,
and the plugin fails to start. The fields `attach`, `container`, `doubleClick`, `accessChanged`
and `ownMenu` reach into the table itself and are for bundled plugins only: a plugin's kind with
one of them is refused. `TableObject` is experimental in plugin API 1.x ([The `@taflor/api`
module](plugins.md#api-module)).

## What players may change { #player-fields }

`playerFields.create: true` lets players create objects of the kind. `playerFields.update` lists
the top-level fields and the paths into `data` (`data.text`) that players may change. The list
counts literally: `x` and `y` aren't implied, so list both if
players should move the objects. `hidden`, `locked`, `layer` and `controlled_by` stay with the
game master even when the list names them.

This holds while the game master hasn't let players edit everything, in the players tab
([Player permissions](../using/player-permissions.md)). With that switch on, players create
objects of every kind and change every field but the game master's on any unlocked object, limited
only by the data schema, the sizes and the layer.

## The data schema { #data-schema }

The server checks every change against the `dataSchema`. It leaves out `data.ext`, the keys a host
or a server extension keeps for the kind, so a schema with `"additionalProperties": false` has to
allow those keys too.

The check runs on every change, so the schema has limits, and the install refuses a schema
outside them:

- JSON Schema draft 2020-12, at most 16 KiB and 16 levels deep
- no `pattern`, `patternProperties`, `unevaluatedItems`, `unevaluatedProperties`, `$id`,
  `$dynamicRef` or keywords outside the specification
- `$ref` only to `#` or `#/$defs/<name>`, without cycles, and at most 512 subschemas when each
  `$ref` counts as the schema it points to
- `enum` and `const` with strings, numbers, booleans and null only, and `uniqueItems` only with a
  `maxItems` of at most 256

One check also has a budget of about 50 ms on a slow server. Data that would take longer is refused
with `payload.too_large`. A hundred objects with a dozen checked fields each stay well below it.
Whole numbers in `data` must lie between -9007199254740991 and 9007199254740991, the range a
browser holds exactly.

## When the plugin is off { #plugin-off }

The server takes objects of a kind only on the tables of a game that has the kind's plugin on. An
object whose plugin is off or removed stays on the table and is sent unchanged, but
players get nothing of what the plugin keeps in `data.ext`. The table draws it
as a plain box with its name and kind, and the server refuses every change to it with
`kind.unavailable`. When the plugin is on again, the object looks as before.

## When the version changes { #version-change }

Objects made with one version of your plugin can meet another. A game updates to a newer version
or rolls back, a game master switches the plugin on again after the objects were changed some
other way, or an imported game brings objects from a game that had the plugin off. Each time a
game's version of your plugin changes, the server checks the game's stored objects of your kinds
against the new version, as if they were new: the kind's `layer`, and the data with your
`defaults.data` under it against the `dataSchema`.

- An object that passes stays as it is, with the default data filled in where it lacked a key.
- An object that fails stays too, with its data unchanged, and is marked `unfit`. It reaches the
  browser with `"unfit": true` and shows as the plain box. Your class, menu entries and inspector
  fieldsets don't get it, so your code never sees data your schema refuses. A game master can
  still move, hide or delete it.
- A change whose data your kind takes clears the mark, and so does a later version that the object
  passes. The game's management page tells the game master how many objects of your plugin are
  unfit.

So a new version can tighten the `dataSchema` without breaking a game: objects that no longer fit
wait as boxes instead of reaching your code. If you want them to keep working, keep the old shape
valid in the new schema, or give the new keys a default in `defaults.data`.

The check holds the game while it runs, so a page does it only for games of a few thousand
objects. In a larger game the page refuses the change and names a command line for the server,
`taflor plugin enable <plugin> --version <version> --game <key>`, which has no such limit.

The table documents a host serves, such as the object list, know the core's kinds and those of
the bundled plugins, and create objects of those kinds only. They list an object of another
plugin's kind under "Other", with the fields every object has. A server extension or the host
can teach them a kind with `api.docs.register_kind` and `register_creator`
([What a host adds](reference/server-api.md#docs-hooks)).
