---
id: plugin-authoring
summary: "Writing a client plugin, a plugin with JavaScript for the table page: the manifest, the entry module and ctx, labels, registries, menus and other mount points, tools and keys, hooks, drawing every frame, the @taflor/api helpers and bundling for release."
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Client plugins { #plugin-authoring }

A client plugin brings JavaScript that runs in the table page: effects, menu entries, tools,
panels and [object kinds](object-kinds.md). Its code can do everything a player's browser can do on
the table page, so it is tier T3, and only an instance admin installs it, after confirming that
they trust the code ([Installing plugins](../hosting/plugins.md#review)).

This guide builds `lantern`, a plugin with a table effect, a menu entry and a tool. It is complete
in the repository under `docs/examples/plugins/lantern/`, and a test starts it through the real
loader (`server/taflor_server/tests/js/test_docs_examples.mjs`), so what you read here runs.
[Your first plugin](first-plugin.md) shows how to install a plugin and how to work on one with a
development link. [Testing a plugin](testing.md) runs it without a browser.

## The folder { #folder }

```text
lantern/
├── table-plugin.json   the manifest
├── main.js             the entry module (client plugins only)
└── i18n/
    ├── en.json         labels; en is required
    └── de.json
```

The folder name is the plugin's `id`: lower case letters, digits and `-`, 2 to 32 characters.
`core` is reserved.

## The manifest { #manifest }

```json
--8<-- "plugins/lantern/table-plugin.json"
```

- `manifestVersion`, `id`, `version` (strict semver), `kind` and `title` (with `en`) are
  required, and a `client` or `system` plugin also needs `api`, the range of plugin API versions
  it works with. Plugin API 1.3 is the current one. `"^1.0"` also runs on older
  versions of Taflor. `"^1.1"` is for plugins that use `ctx.ui.imageOverlay`, `"^1.2"` for those
  that use `ctx.table` or `ctx.objects`, and `"^1.3"` for those that keep secrets with
  [`dataPolicies`](reference/manifest.md#data-policies).
- `permissions` names what the plugin asks to do, each with a reason. An admin reads them at the
  install ([Manifest](reference/manifest.md#permissions)).
- `entry` is the JavaScript module the table loads.
- `contributes` declares, per registry, the short names the plugin registers. Registering a name
  that isn't declared throws.
- `performance` declares the plugin's switches in the Performance tab. `cost` per browser engine
  (`blink`, `gecko`) is `low`, `medium` or `high`. "Reduce effects" covers the key unless it says
  `"reduced": false`.
- `labels` names one flat JSON file per language.
- Unknown fields are refused, with an error naming the field. Extras of your own go in top-level
  fields named `x-<name>`.

The testkit's `manifestProblems` checks a manifest against its schema and checks that every file
it names exists. [Manifest](reference/manifest.md) lists every field.

## The entry module { #entry }

```js
--8<-- "plugins/lantern/main.js"
```

The default export has `activate(ctx)` and, optionally, `deactivate()`. `activate` gets 5 seconds.
If it throws or runs out of time, everything the plugin registered is rolled back. You don't need
a `deactivate` to clean up: every registration returns a function that takes it back, and the
loader takes them all back when the plugin stops. Use `ctx.dispose(fn)` for anything else you set
up (timers, listeners on your own elements).

A plugin imports nothing from the core except `@taflor/api`, which the page maps by that name.
[`ctx`](../glossary.md#ctx) has the rest. Core classes, DOM markup and module internals are not
API.

Another plugin's code is reachable only through its entry, `@plugin/<id>/<entry>` (for example
`@plugin/lantern/main.js`), and only for a plugin your manifest `requires`, because the page maps
only the plugins in the game's lock. Its other modules are not API: once that plugin ships as a bundle, importing one of them by its path would load a
second copy with its own state. If your plugin has helpers for others, export them from its entry.

### Labels { #labels }

`ctx.plugin.t(key, vars)` resolves the plugin's own keys, in the user's language, then English,
then the key itself. `{name}` placeholders take `vars`. A registry def's `label` is a key in the
same namespace: the effect above shows as "Lantern glow".

## Registries { #registries }

`ctx.registry.<name>.register(shortName, def)` adds an entry and returns what removes it. The
table stores `lantern:glow`. Readers fall back to the registry's default for an id they don't know,
so a table keeps working when your plugin is switched off.

Most registries take defs from code. Seven take data files as well, which is how [content
plugins](content-plugins.md#data-files) and skins fill them. The [registry
reference](reference/registries.md) lists all of them with their def shapes.

Two more rules:

- An animated def names a `perfKey`, one of the plugin's own `performance` keys (given short,
  stored as `lantern:glow`) or a core switch.
- Picker groups come from the `groups` registry. Group ids are `<catalogue>-<group>`
  (`effect-magic`). The core registers the groups several plugins share, such as the effect
  groups `effect-weather`, `-nature`, `-water`, `-sky`, `-magic` and `-tech`.

## Menus, the HUD and other mount points { #mounts }

Plugins never get the core's markup. They contribute entries, and where they show something of
their own they get an empty element to fill (`mount(el)`). Every call returns what takes the
entry back.

| mount point | call | notes |
|---|---|---|
| context menu | `ctx.ui.contextMenu.contribute(where, build, {group, order})` | `where`: `"table"`, `"object"`, `"selection"` (two or more objects) or a kind id. `build(target, selection, at, access)` returns items `{label, action, danger?, checked?, separator?}`. Groups in menu order: `sheet`, `dice`, `marker`, `visibility`, `arrange`, `library`, `view`, `combat`, `light`, `plugin` (default), `credits`, `showcase`, `delete`. No menu opens on a read-only table |
| Add menu | `ctx.ui.addMenu.contribute({id, label, icon, group, when?, run(at)})` | groups: `pieces`, `content`, `mark`, `sources` |
| HUD | `ctx.ui.hud.button({id, label, icon, group?, gate?, toggle?, run})` | groups `create`, `settings`, `panels`, `tools` (default), `find` |
| settings dialog | `ctx.ui.settings.tab({id, label, gate?, mount(el) → teardown?})` | after the core's tabs. `mount` runs the first time the tab shows |
| appearance | `ctx.ui.looks.section({id, label, mount(el, prefs) → show?})` | the user's own looks |
| inspector | `ctx.ui.inspector.fieldset(kindOrStar, {id, label, when?, mount(el, objects, update) → show?})` | after the core's fieldsets. `update(patch, final?)` patches the objects the user may edit |
| drawer | `ctx.ui.drawer.open({id, label, gate?, mount(el) → teardown?})` | the side drawer of the pickers, one at a time |
| modal | `ctx.ui.modal({id, isOpen})` | while `isOpen()` is true the table's keys stay off |
| images and maps | `ctx.ui.imageOverlay({id, kinds?, match?, mount(el, overlay) → handlers?})` | an element of yours over the picture, [below](#image-overlays). Since plugin API 1.1 |
| toast | `ctx.ui.notify(message, level)` | `level` `"info"` or `"error"` |

Without `gate` or `when`, an entry shows while the table is not read-only. Labels are your label
keys or plain text. Ids are short names: the core stores them as `<plugin>:<name>`, so the entry
`{id: "tide"}` of the plugin `lantern` is `lantern:tide`. A bare id belongs to the core, and the
mount points refuse it from a plugin. `mount` must be synchronous: a returned promise is not
awaited, and its teardown would be lost.

## Overlays on images and maps { #image-overlays }

With `ctx.ui.imageOverlay` a plugin can draw on images and battlemaps, such as the names of places or a
sharper version of the map for a close zoom. It gets an element for each image or map, and the table
moves, zooms and turns that element with the object. The element lies above the picture and below its
animated effect, grid, fog of war and frame. It is cut at the picture's edge. Each user's browser
draws its own, and nothing is stored on the table. Plugin API 1.1 added it, with Taflor 1.10.

```js
ctx.ui.imageOverlay({
  id: "places",
  kinds: ["map"],
  match: (object) => object.name === "Kesterby",
  mount(el, overlay) {
    const sign = document.createElement("div");
    sign.textContent = "Harbour";
    el.append(sign);
    overlay.setPoints([{ id: "harbour", x: 0.61, y: 0.7, label: "Harbour" }]);
    return {
      update({ scale }) { sign.style.fontSize = `${14 / scale}px`; },
      click(point) { ctx.ui.notify(point.label); },
    };
  },
});
```

`kinds` is `["image", "map"]` by default. `match(object)` gets a frozen copy of the object's data and
says whether it gets the overlay. The table asks again when the data change, but not after a move.
Players get no overlay on what they can't see, such as a hidden map.

`mount(el, overlay)` fills the element once per object. `overlay.object` is the object as it is now,
`overlay.signal` an `AbortSignal` for your requests, and `overlay.setPoints(points)` sets what can be
clicked. `mount` may return these handlers, all optional:

| handler | when it runs |
|---|---|
| `update(view)` | after `mount`, and when the view has changed and come to rest |
| `click(point, {pointerType})` | a click or tap on a point. `pointerType` is `mouse`, `touch` or `pen` |
| `hover(point)` | the mouse or pen is over another point, or over none (`null`) |
| `dispose()` | the overlay ended |

### When update runs { #overlay-update }

`update` never runs while the camera or the object moves. It runs once afterwards, about 200 ms after
the last movement, and also after a change of the window's size, the screen's pixel ratio or the
object's data. It doesn't run when nothing in the view changed. `view` has:

- `object`, and its `width` and `height` in world px. The element's CSS px are world px too.
- `scale`, the CSS px on the screen per world px, from 0.1 to 6, and `pixelRatio`.
- `visible`, the part of the object in view as `{x, y, width, height}` in fractions of its size, or
  `null` when it is out of view. On a turned object it is the smallest box, before the rotation,
  around what shows.

`update` may be async, but the table doesn't wait for it. A slow answer may come after a newer
`update`, so check that it still fits before you draw it.

The overlay ends when the object goes, when `match` says no, when the plugin stops and when the object
gets another file. In the last case `mount` runs again with a new element. At the end `signal` is
aborted, then `dispose` runs and the element goes. A request that rejects because of the abort doesn't
count as an error.

### Points and clicks { #overlay-points }

Nothing in the element gets the pointer. The table finds the points itself, so the map can be dragged
and right-clicked as before. `setPoints` replaces the whole list:

| field | what |
|---|---|
| `id` | text, once per list |
| `x`, `y` | the point in fractions of the object, from 0 to 1, before its rotation |
| `radius` | how far from the point a click still hits, in CSS px on the screen, default 12. A finger gets at least 22 |
| `boxes` | what a click hits instead of the radius: up to 16 boxes `{x, y, width, height}` in fractions of the object, such as a symbol and the name next to it. A finger may miss a box by 10 px |
| `label` | the tooltip |

A list has at most 2000 points. `setPoints` throws a `TypeError` that names the point for a wrong value
or an id that is there twice. A box may reach over the object's edge, for example a long name near it,
and the table cuts it there. A box wholly outside is left out, and a point whose list of boxes is empty
can't be hit.

When several points could be meant, the table decides in this order:

1. A point with a box under the pointer goes before every point with a radius. Of several, the first
   in the list wins.
2. Then comes the point with a radius whose centre is nearest.
3. A finger that hit nothing exactly gets the point it missed by the least.

With overlays of several plugins on one map, the one registered last lies on top, and its points go
first. An exact hit on a lower overlay still goes before a near miss on an upper one.

You can call `setPoints` at any time, also at each zoom while someone hovers or presses. The table
compares the points by `id`: a point that is still there keeps the hand and the tooltip, and a press
that began on it still becomes its click.

A click is a plain left click or a tap. A drag, a held press, a pinch and a click with
++shift++, ++ctrl++, ++alt++ or ++cmd++ aren't clicks on a point, and neither is a click on a token that
lies on it or one while a tool is active. Players and viewers can click points too, also on a
read-only table. Under fog of war they can click a point only when both the point's `x`, `y` and the
spot under the pointer are explored. The game master can click all of them. A click on a point of a
locked map leaves the selection as it is.

Points can't be reached with the keyboard, and screen readers don't read the overlay. Offer the same
places in a list of your own as well, for example in a drawer (`ctx.ui.drawer.open`) with a button for
each place.

!!! warning "The fog hides, it doesn't protect"
    Your code gets the whole object and runs in the player's browser. What players must not know,
    such as the name of a place they haven't found, should not be in the plugin's files or in what
    your server sends them.

### Sharp pictures { #overlay-sharp }

While the camera moves, the browser stretches the picture it has drawn already, so the overlay may be
blurred for a moment. Once the camera rests, the browser draws the element's content again at the
real scale. Text, SVG and `<img>` elements are then as sharp as their files allow, up to the largest
zoom, and you don't need a canvas for them. Taflor's browser test checks this for an `<img>` in Chromium
at scale 6.

For tiles that should match the screen pixel for pixel, mind the browser's layout: it rounds sizes
and positions to 1/64 px, and at scale 6 a tile 42.667 px wide comes out slightly soft. Lay the tiles
out in their own pixels inside one box and scale that box:

```js
ctx.ui.imageOverlay({
  id: "tiles",
  mount(el, { object }) {
    const levelWidth = 8192;
    const box = document.createElement("div");
    box.style.cssText = `position: absolute; transform-origin: 0 0; transform: scale(${object.width / levelWidth})`;
    // Tiles of 256 × 256 px go in here at multiples of 256 px.
    el.append(box);
    return { update({ width }) { box.style.transform = `scale(${width / levelWidth})`; } };
  },
});
```

A `<canvas>` is drawn by you, so give it `scale * pixelRatio` pixels per world px in `update`, and only
for the `visible` part.

[Image overlay](examples/overlay.md) in the examples shows a complete plugin with its tests.

## Tools and keys { #tools }

The table's pointer and keyboard input runs through one ordered tool chain, and the built-in
tools are in it like yours: select and pan in the core, the ruler, the pen and the marker tool
in their bundled plugins.

- The chain asks tools by `slot` (`modal`, `draw`, `object`, `background`), then in registration
  order, the core's first: a press until a `pointerDown` returns `true`, a key until a binding
  takes it, Escape until an `escape` returns `true`.
- A tool with `activate` gets presses, moves and releases only while it is the active tool. A
  tool's `id` is a short name that the core stores as `<plugin>:<name>`, as with mount entries. One
  tool is active at a time. `ctx.tools.activate(id)` switches, and a tool with a `label` also gets a
  HUD button in the `tools` group. A tool in the `modal` slot must have `activate` when it takes
  presses or Escape.
- A key binding is `{key, mod?, run}`: `key` as in `KeyboardEvent.key`, `mod` `ctrl` (⌘ too),
  `alt`, `shift`, combined with `+`, or `any`. Without `mod` the key counts without Ctrl/⌘ and
  Alt. `run` returning `false` leaves the key to the rest of the chain.
- No key reaches the chain while a text field has the focus, a `ui.modal` is open or a tool's
  `modal()` is true.
- `gate(access)` decides whether the tool takes part, by default while the table is not
  read-only. `readOnlyCancel: true` ends the tool when the table turns read-only.

If your binding takes a key that another owner's binding takes, yours stays off: the core keeps
its keys, and of two plugins neither gets it. The conflict is reported to each plugin in it
(`plugin.error`) and in the console. A game's page in the management screens lists the conflicts
its tables reported but doesn't resolve them. So pick keys the table doesn't use, or `alt+`
combinations. The core pans with the arrow keys, ++w++ ++a++ ++s++ ++d++ and ++h++ ++j++ ++k++
++l++, and the bundled plugins take ++m++ (ruler), ++r++ and the digits (dice) and ++ctrl+k++ (GM
info search). [Shortcuts](../using/shortcuts.md) lists every key. That is why `lantern` takes
++n++.

## Hooks { #hooks }

`ctx.hooks` has three roles. The names come from a fixed catalogue ([Hooks](reference/hooks.md)),
and a name outside it, or a hook used in another role, is refused.

```js
// listener: observe; the return value is ignored
ctx.hooks.on("selection.changed", (ids) => { /* ... */ });

// filter: get a value, return it (changed or not); chained by ascending priority
ctx.hooks.filter("object.create", (props, { kind }) => (kind === "note" ? { ...props, name: props.name || "Note" } : props), { priority: 10 });

// provider: an exclusive slot; a second provider is a conflict
ctx.hooks.provide("dice.summary", (roll) => `Total ${roll.total}`);
```

Listener payloads are frozen copies. A filter that throws, or returns `undefined` or a promise, is
skipped. The core doesn't call some of the catalogue's filters yet (`object.create`,
`menu.object`, `menu.table`): a plugin may add them, and they take effect once the core calls
them. Use `ctx.ui.contextMenu` for menu entries meanwhile. Object hooks never fire during drags,
and not while a full state is applied (`table.state` follows it). [Dice beyond the spec](dice.md#client)
explains the dice providers.

## Sharing a value with the table { #table-data }

With `ctx.table` a plugin keeps one JSON object on the table. The game master sets it, the server
stores it with the table, and every client's copy of the plugin hears of the change. Plugin API 1.2
added it, with Taflor 1.11. In this example, the body of an `activate`, the game master sets the time
of day for everyone:

```js
const show = () => {
  const { hour = 12 } = ctx.table.ext() ?? {};
  // draw the map as it looks at this hour
};
ctx.table.on("change", show);

ctx.ui.addMenu.contribute({
  id: "evening",
  label: "menu.evening",
  when: (access) => access.isGm && !access.readOnly,
  run: async () => {
    try {
      await ctx.table.setExt({ ...ctx.table.ext(), hour: 20 });
    } catch (error) {
      ctx.log.warn("the hour was not saved", error.code);
      ctx.ui.notify(ctx.plugin.t("hour.failed"), "error");
    }
  },
});
```

- `ext()` gives the plugin's own value as a frozen copy, or null when it keeps nothing. A plugin
  can't read or write the value of another.
- `setExt(value)` replaces the whole value, so to change one key, spread the old value as above.
  `setExt(null)` removes it. When two game masters write at the same moment, the last write wins.
- `info` is `{id, name}` of the table.
- `activate` runs before the table's data has arrived. Until then `info` and `ext()` are null and
  `setExt` rejects on a table page. `change` fires as soon as the data are there.
- A handler registered later than that, for example when a panel opens, isn't called for the value
  that is already there. Read `ext()` once yourself then.
- `change` fires when the plugin's value or the table's name is another than before, for the game
  master who wrote it too, and after a reconnect that brings a new value. It doesn't fire for other
  changes to the table, such as its cloth or the value of another plugin.
- Only a game master can write. For anyone else `setExt` rejects with the code `role.denied`. [The
  reference](reference/plugin-api.md#table) lists the other codes. Nothing is queued while the table
  is offline. With the code null there was no answer, and if the connection broke off, the value may
  have been saved.

!!! warning "Players receive the value"
    The server sends the value to everyone at the table, players and viewers too, whatever your
    plugin shows them. Don't keep secrets in it.

## Reading and changing objects { #objects }

`ctx.objects` gives a plugin the [objects](../glossary.md#object) on the table, and lets it create,
change and delete them. Plugin API 1.2 added it, with Taflor 1.11. In this example, the body of an
`activate`, the game master adds a hidden note about the lighthouse next to the first map:

```js
const noteAbout = (place) =>
  ctx.objects.all((object) => object.data.ext?.[ctx.plugin.id]?.place === place)[0];

ctx.ui.addMenu.contribute({
  id: "lighthouse",
  label: "menu.lighthouse",
  when: (access) => access.isGm && !access.readOnly,
  run: async () => {
    const [map] = ctx.objects.all({ kind: "map" });
    if (!map || noteAbout("lighthouse")) return;
    try {
      await ctx.objects.create("note", {
        x: map.x + map.width,
        y: map.y,
        hidden: true,
        data: {
          text: "The keeper is dead.",
          ext: { [ctx.plugin.id]: { place: "lighthouse" } },
        },
      });
    } catch (error) {
      ctx.log.warn("the note was not created", error.code);
      ctx.ui.notify(ctx.plugin.t("note.failed"), "error");
    }
  },
});
```

The manifest has to ask for the permission, or `create`, `update` and `delete` reject with
`role.denied`. Reading needs none:

```json
"permissions": [{"name": "objects.write", "reason": "Adds the game master's notes about places"}]
```

- `get(id)` and `all(filter)` give frozen copies of what this user's client has. A player's client
  has no hidden objects and none in unexplored fog, so a plugin sees them only in the game
  master's browser. `activate` runs before the objects have arrived, and `on("state", fn)` tells
  when they are there.
- `create(kind, fields)` resolves with the new object's id, `update(id, patch)` and `delete(id)`
  with nothing, each as soon as `get` shows the result. One exception: a player's marker placed in
  unexplored fog gets an id, but players don't receive it, so `get` stays null for them.
- The server checks every write like a change the user makes by hand: their role, the
  [player permissions](../using/player-permissions.md), locks, the kind and its data. A plugin in a
  player's browser can't do more than that player.
- `update` takes a patch, so send only what changes. `data` merges key by key, and `data.ext` plugin
  by plugin. A plugin writes its own `data.ext.<plugin id>` only. Sending back the whole `data` of a
  copy is refused as soon as another plugin keeps something in `ext`.
- `added`, `changed` and `removed` tell of every object, the plugin's own writes included. They
  are quiet while a full state arrives, after which `state` fires, and for an object this user is
  dragging.
- Await each write before the next one. Don't write per frame or whenever the camera moves,
  because every write is stored and sent to everyone at the table.

[The reference](reference/plugin-api.md#objects) lists the kinds a plugin can create and the codes
of a refusal.

!!! warning "A write without an answer may have been saved"
    An error whose `code` is null means that there was no answer. Either the write wasn't sent, or
    the connection was lost and the server may have saved it. Nothing is queued. A second `create`
    could then make a second object. Keep a mark in `data.ext`, like `place` above, and look
    for it with `all` once `state` has fired after the reconnect.

!!! warning "Players can read a visible object's data"
    Players get everything in `data.ext` of an object they see, except the keys the manifest's
    [`dataPolicies`](reference/manifest.md#data-policies) keep for the game master. Declare a
    policy for each secret key and each kind of object that has it. A server before Taflor 1.12
    ignores the policies, so a plugin with secrets asks for `"api": "^1.3"`. To hide the whole
    object, create it with `hidden: true`. Once the game master shows it, the players get all of
    its data but the keys with a policy.

## Drawing every frame { #frames }

Plugins don't get per-frame events. Something that has to move each frame asks the shared
scheduler:

```js
const stop = ctx.frame.request((time, dt) => {
  // draw; time and dt in seconds
}, { fps: 30, perfKey: "glow", still: () => { /* one unmoving rendition */ } });
```

It pauses while the page is hidden and while the `perfKey` is off or effects are reduced (then
`still` runs once), caps the callback at `fps`, and measures it: callbacks over 2 ms per frame on
average show up in the Performance tab. Table effects (`tableEffects`) don't need this: the core's
effect engine draws them.

## The `@taflor/api` module { #api-module }

`@taflor/api` is the one core module a plugin imports. Its stable part is small: `API_VERSION`,
`Emitter` and the type definitions (`Plugin`, `PluginContext`, `EffectDef`, ...), which editors
read through JSDoc.

!!! warning "Experimental namespaces"
    The helper namespaces below exist for the bundled plugins and may change within API 1.x,
    until a third-party plugin needs them and they are settled. Use them if they save you work,
    pin the Taflor version you test against, and expect to adapt.

| namespace | for | what |
|---|---|---|
| `effects` | `tableEffects` | particle counts, seeded randomness, sprites, drifting texture layers |
| `frames` | `tokenFrames`, `imageFrames` | `frames.token` draws along a token's outline, `frames.image` the image frame layer's contract and helpers |
| `paths` | `pathStyles`, `pathMotions`, `pathMarkers` | `paths.decor`: stamps along the curve, offset and jittered lines, motions locked to the server clock |
| `pings` | `pingStyles` | the ping's dot and ring markup and shape helpers |
| `kinds` | bundled object kinds | grid helpers, small UI builders, the dice, path and marker helpers, the server clock, the sound gate |
| `TableObject` | object kinds | the base class of a kind's objects |

## Object kinds { #object-kinds }

A client plugin can add kinds of objects to the table, with a class for the browser and limits
the server enforces. [Object kinds](object-kinds.md) describes both halves.

## Shipping one module { #bundling }

Write and test your plugin as plain ES modules, which needs no build step. For a release, bundle
the code into one module per entry. Every module is one more request each time a table loads, and
the install review warns when an entry's graph loads more than 10. The host
installs your files as they are and never bundles them itself.

[esbuild](https://esbuild.github.io/) does it in one command. Pin its version in your own
`package.json`, so the same sources always give the same bytes:

```sh
npx esbuild main.js --bundle --format=esm --outfile=dist/main.js \
  --external:@taflor/api '--external:@plugin/*' \
  --sourcemap --charset=utf8 --legal-comments=inline
```

- `@taflor/api` stays external: the page maps it to the core's module, and a copy inside your
  bundle would have registries and classes of its own. The same holds for `@plugin/*`, the
  entries of plugins you require.
- Leave out `--minify`. Readable code gives readable stack traces in the GM's error reports, and
  Taflor sends the file compressed anyway.
- Point the manifest's `entry` at the bundle (`"entry": "dist/main.js"`) and ship the `.map` next
  to it. Shipping the sources too is up to you.
- The bundle lives in another folder than the sources, so `import.meta.url` changes its base. Use
  it only for files whose path you know relative to the bundle, or not at all.
- Test what you ship: `mountPlugin` with `dir` imports the manifest's `entry`, so it runs the
  bundle (see [Testing a plugin](testing.md)).

Taflor's own bundled plugins are bundled the same way when a release is built: the server runs them
from their bundles in production and from their sources while you develop. The [design
specification](https://lorebase.eu/taflor/taflor/src/branch/main/SPEC.md) (§10.8) describes the
format of those release bundles.
