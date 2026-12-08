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
  it works with. Plugin API 1.0 is the current one, so `"^1.0"`.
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

Rules worth knowing:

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
| settings dialog | `ctx.ui.settings.tab({id, label, gate?, mount(el) → teardown?})` | after the core's tabs; `mount` runs the first time the tab shows |
| appearance | `ctx.ui.looks.section({id, label, mount(el, prefs) → show?})` | the user's own looks |
| inspector | `ctx.ui.inspector.fieldset(kindOrStar, {id, label, when?, mount(el, objects, update) → show?})` | after the core's fieldsets; `update(patch, final?)` patches the objects the user may edit |
| drawer | `ctx.ui.drawer.open({id, label, gate?, mount(el) → teardown?})` | the side drawer of the pickers, one at a time |
| modal | `ctx.ui.modal({id, isOpen})` | while `isOpen()` is true the table's keys stay off |
| toast | `ctx.ui.notify(message, level)` | `level` `"info"` or `"error"` |

Without `gate` or `when`, an entry shows while the table is not read-only. Labels are your label
keys or plain text. Ids are short names: the core stores them as `<plugin>:<name>`, so the entry
`{id: "tide"}` of the plugin `lantern` is `lantern:tide`. A bare id belongs to the core, and the
mount points refuse it from a plugin. `mount` must be synchronous: a returned promise is not
awaited, and its teardown would be lost.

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
  the web server usually compresses the file anyway.
- Point the manifest's `entry` at the bundle (`"entry": "dist/main.js"`) and ship the `.map` next
  to it. Shipping the sources too is up to you.
- The bundle lives in another folder than the sources, so `import.meta.url` changes its base. Use
  it only for files whose path you know relative to the bundle, or not at all.
- Test what you ship: `mountPlugin` with `dir` imports the manifest's `entry`, so it runs the
  bundle (see [Testing a plugin](testing.md)).

Taflor's own bundled plugins are bundled the same way when a release is built: the server runs them
from their bundles in production and from their sources while you develop. The format of those
release bundles is described in the [design
specification](https://lorebase.eu/taflor/taflor/src/branch/main/SPEC.md) (§10.8).
