---
id: plugin-authoring
summary: Writing a client or skin plugin for Taflor - the manifest, the entry module and ctx, registries, menus and other mount points, tools and keys, hooks, per-frame drawing, the experimental @taflor/api helpers and bundling the code into one module for release.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Writing a plugin { #plugin-authoring }

This guide builds two small plugins: `lantern`, a client plugin with a table effect, a menu entry
and a tool, and `ink-cobalt`, a skin that adds an ink without any code. Both are complete in the
repository under `docs/examples/plugins/`, and a test starts them through the real loader
(`server/taflor_server/tests/js/test_docs_examples.mjs`), so what you read here runs.

!!! note "Installing your plugin"
    Since 0.9.0 an instance admin installs plugins from a folder, a zip, a release, a manifest
    URL or a catalogue, and a game's GM installs content packs and skins into their own game where
    the instance allows it ([Installing plugins](installing-plugins.md)). That is the standalone
    server's policy. A host that doesn't set `TABLE_PLUGINS` allows bundled plugins only, so
    nothing can be installed there. Before you install a plugin, [Testing a plugin](testing.md)
    runs it against the same loader, `ctx` and registries the table page uses.

[How plugins fit in](../explanation/plugins.md) explains kinds, tiers, namespaces and loading;
this page is the hands-on part.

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
  required; `api` is required for `client` and `system` plugins. Plugin API 1.0 is the current
  one, so `"^1.0"`.
- `contributes` declares, per registry, the short names the plugin registers. Registering a name
  that isn't declared throws.
- `performance` declares the plugin's switches in the Performance tab: `cost` per engine (`blink`,
  `gecko`) is `low`, `medium` or `high`; "reduce effects" covers the key unless it says
  `"reduced": false`.
- `labels` names one flat JSON file per language.
- Unknown fields are refused, with an error naming the field. Extras of your own go in top-level
  fields named `x-<name>`.

The schema is `manifest/v2.json` in `@taflor/protocol` (`protocol/schemas/manifest/v2.json`); the
testkit's `manifestProblems` checks a manifest against it and checks that every file it names
exists. The schema is also served at https://taflor.org/schemas/manifest/v2.json. With
`"$schema": "https://taflor.org/schemas/manifest/v2.json"` at the top of `table-plugin.json`, an
editor that reads JSON Schemas (VS Code, JetBrains) completes and checks the manifest as you
type.

## The entry module { #entry }

```js
--8<-- "plugins/lantern/main.js"
```

The default export has `activate(ctx)` and, optionally, `deactivate()`. `activate` gets 5 seconds;
if it throws or runs out of time, everything the plugin registered is rolled back. You don't need
a `deactivate` to clean up: every registration returns a function that takes it back, and the
loader takes them all back when the plugin stops. Use `ctx.dispose(fn)` for anything else you set
up (timers, listeners on your own elements).

A plugin imports nothing from the core except `@taflor/api`, which the page maps by that name.
`ctx` has the rest; core classes, DOM markup and module internals are not API.

Another plugin's code is reachable only through its entry, `@plugin/<id>/<entry>` (for example
`@plugin/lantern/main.js`), and only for a plugin your manifest `requires`, because the page maps
only the plugins in the game's lock. Its other modules
are not API: once that plugin ships as a bundle, importing one of them by its path would load a
second copy with its own state. If your plugin has helpers for others, export them from its entry.

### Labels { #labels }

`ctx.plugin.t(key, vars)` resolves the plugin's own keys, in the user's language, then English,
then the key itself. `{name}` placeholders take `vars`. A registry def's `label` is a key in the
same namespace: the effect above shows as "Lantern glow".

## Registries { #registries }

`ctx.registry.<name>.register(shortName, def)` adds an entry and returns what removes it. The
table stores `lantern:glow`. Readers fall back to the registry's default for an id they don't know,
so a table keeps working when your plugin is switched off.

Most registries take defs from code. Data files are limited to seven registries, whose defs the
core keeps inert; since a skin or content plugin has no code, those are all it can fill. The
[registry reference](../reference/registries.md) lists all of them with their def shapes.

Rules worth knowing:

- An animated def names a `perfKey`, one of the plugin's own `performance` keys (given short,
  stored as `lantern:glow`) or a core switch.
- Picker groups come from the `groups` registry. Group ids are `<catalogue>-<group>`
  (`effect-magic`); the core registers the groups several plugins share, such as the effect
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
tools (select and pan in the core; the ruler, the pen and the marker tool in their bundled
plugins) are in it like yours.

- The chain asks tools by `slot` - `modal`, `draw`, `object`, `background` - then in registration
  order, the core's first: a press until a `pointerDown` returns `true`, a key until a binding
  takes it, Escape until an `escape` returns `true`.
- A tool with `activate` gets presses, moves and releases only while it is **the** active tool. A
  tool's `id` is a short name that the core stores as `<plugin>:<name>`, as with mount entries. One
  tool is active at a time; `ctx.tools.activate(id)` switches, and a tool with a `label` also gets a
  HUD button in the `tools` group. A tool in the `modal` slot must have `activate` when it takes
  presses or Escape.
- A key binding is `{key, mod?, run}`: `key` as in `KeyboardEvent.key`, `mod` `ctrl` (⌘ too),
  `alt`, `shift`, combined with `+`, or `any`. Without `mod` the key counts without Ctrl/⌘ and
  Alt. `run` returning `false` leaves the key to the rest of the chain.
- No key reaches the chain while a text field has the focus, a `ui.modal` is open or a tool's
  `modal()` is true.
- `gate(access)` decides whether the tool takes part (default: while the table is not
  read-only); `readOnlyCancel: true` ends it when the table turns read-only.

**Key conflicts.** If your binding takes a key that another owner's binding takes, yours stays
off: the core keeps its keys, and of two plugins neither gets it. The conflict is reported to
each plugin in it (`plugin.error`) and in the console. A game's page in the management screens
lists the conflicts its tables reported but doesn't resolve them, so pick keys the core doesn't use,
or `alt+` combinations.

## Hooks { #hooks }

`ctx.hooks` has three roles. The names come from a fixed catalogue
([Hooks](../reference/hooks.md)); a name outside it, or a hook used in another role, is refused.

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
them. It calls `token.overlays` since 0.8.0. Use `ctx.ui.contextMenu` for menu entries meanwhile. Object hooks never fire during drags, and not while a full state is applied (`table.state`
follows it). The dice providers are explained in [Systems and dice](systems.md).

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

## A skin: data and CSS, no code { #skin }

A pack without JavaScript is a `skin` (T1), not a `client` plugin. It can fill the registries that
take data files and bring CSS. `ink-cobalt` adds one ink for text labels:

```json
--8<-- "plugins/ink-cobalt/table-plugin.json"
```

```json
--8<-- "plugins/ink-cobalt/inks.json"
```

```css
--8<-- "plugins/ink-cobalt/inks.css"
```

The data file maps short names to defs; the stored id, and so the value in the DOM, is
`ink-cobalt:cobalt`. A skin may not declare `entry`, `sheets`, `frames` or `csp`: the manifest
schema refuses them (on the server and in the testkit), and the page's loader refuses a skin that
names an entry. Data for any registry outside the data-file list is refused by the server and the
loader.

A table skin is a skin plugin too: a `skins` data file sets the core's colours, sizes and heading
font, each value checked against its token's type (see [skin tokens](../reference/registries.md#skin-tokens)
and the `harbour-skin` example). The host picks the table's skin by its id in the page config
(`host.theme.skin`, such as `harbour-skin:harbour`). The table page then sets the skin's tokens on
the table, links its `stylesheet` and marks the table's root with `data-skin="harbour-skin--harbour"`
for the skin's own CSS. Select it as `.table-root[data-skin="harbour-skin--harbour"]`, as the
example's `harbour.css` does: the dice cards and the dice panel carry a `data-skin` of their own,
for the dice skins, and the attribute selector outweighs a plugin's rule of the same shape, whose
stylesheet may be linked after the skin's. A skin that registers late applies then, and one whose plugin stops is
taken off again. An id that no plugin registers keeps the core's look, with one warning in the
console. The skin's `defaults` (a token frame and a cloth pattern, each by its full id such as
`cloth-patterns:planks`) fill in what nobody chose: the frame of members who chose none, the
pattern of a table whose pattern was never set. A choice made on purpose wins. A skin's CSS may also colour the dice effects with
`--dice-<event>` (`one`, `six`, `explode`, `crit`, `megacrit`): write them as `#rrggbb`, since a
translucent colour or any other value falls back to the event's own colour.

## The `@taflor/api` module { #api-module }

`@taflor/api` is the one core module a plugin imports. Its stable part is small: `API_VERSION`,
`Emitter` and the type definitions (`Plugin`, `PluginContext`, `EffectDef`, ...), which editors
read through JSDoc.

!!! warning "Experimental namespaces"
    The helper namespaces below exist for the bundled plugins and **may change within API 1.x**,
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

An object kind has two halves: what the server enforces is declared in the manifest
(`contributes.objectKinds`: `layer`, sizes, `carriedByMaps`, `defaults`, `playerFields`, and a
JSON Schema for `data`, plus `snap`, which only the browser applies), and the browser half is
registered in code
(`ctx.registry.objectKinds.register(name, {Class, label, ...})`, with a class that extends
`TableObject`). The loader merges the two; a code def that repeats a manifest field with a
different value throws. The bundled `measure`, `paths`, `markers`, `gminfo`, `dice` and `media`
plugins are the worked examples.

The fields that reach into the table itself (`attach`, `container`, `doubleClick`,
`accessChanged`, `ownMenu`) are for bundled plugins only; a plugin's kind with one of them is
refused.

The server takes a kind on the tables of a game that has its plugin on, bundled or installed, and
checks every change against the manifest half, except `snap`. The table aligns an object with the
grid when someone places or moves it there, unless the battlemap's "Snap to grid" is off, and the
server stores the position it receives without checking it. An object keeps the declared `layer`.
Sizes are clamped to `minSize` and `maxSize`, counted in grid cells with `"unit": "cell"`, and a
`fixedSize` kind keeps its default size. `data` must match the `dataSchema`, with `data.ext` left
out, so a schema with `"additionalProperties": false` must also allow the keys a host or a server
extension declares for the kind. A player creates objects of the kind only with
`"playerFields": {"create": true}` and changes only the fields and `data` paths that
`playerFields.update` names. The list counts literally: `x` and `y` aren't implied, so list both if
players should move the objects. `hidden`, `locked`, `layer` and `controlled_by` stay with the GM
even when the list names them. All this holds while the GM doesn't let players edit everything.
With that switch on, players create objects of the kind and change every field but the GM's on any
unlocked one, and only the `dataSchema`, the sizes and the layer limit them. An object whose plugin
is off or gone stays on the table and is sent unchanged, and every change to it is refused with
`kind.unavailable`.

The `dataSchema` runs on every change, so it has limits, and the install refuses a schema outside
them:

- draft 2020-12, at most 16 KB and 16 levels deep
- no `pattern`, `patternProperties`, `unevaluatedItems`, `unevaluatedProperties`, `$id`,
  `$dynamicRef` or keywords outside the specification
- `$ref` only to `#` or `#/$defs/<name>`, without cycles, and at most 512 subschemas when each
  `$ref` counts as the schema it points to
- `enum` and `const` with strings, numbers, booleans and null only, `uniqueItems` only with
  `maxItems` of at most 256.

One check also has a budget of work, about 50 ms on a slow server. Data that would take longer is
refused with `payload.too_large`. A hundred objects with a dozen checked fields each stay below
it. Whole numbers in `data` must lie between -9007199254740991 and 9007199254740991
(`Number.MAX_SAFE_INTEGER`), the range a browser holds exactly.

The table documents a host serves (the object list on PhaseSix, for example) create only the core
and bundled kinds. They list an object of a plugin kind under "Other", with the fields every
object has.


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
