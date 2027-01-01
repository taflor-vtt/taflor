---
id: testing-plugins
summary: "Testing a Taflor plugin with @taflor/testkit: mountPlugin, the manifest validator, the registry and namespace checks, effects and the perf probe, and running the protocol conformance suite against a server or host."
kind: how-to
since: 0.3.0
applies_to: pre-release
---

# Testing a plugin { #testing-plugins }

`@taflor/testkit` starts a plugin the way the table page does: it checks the manifest, registers
the data, then calls `activate(ctx)` with the real context, registries and loader. It does that in
Node, without a browser. Taflor tests every bundled plugin with it, and the kit runs the same checks
on yours.

!!! note "Not published on npm"
    The kit is `testkit/` in the Taflor repository. It isn't published on npm, because it imports
    the table client's modules and Taflor publishes no JavaScript packages from 0.8.0 on. Import
    it by path from a Taflor checkout. It needs Node 22.15 or newer and runs with `node:test`.

## A plugin's tests { #plugin-tests }

These are the tests of the `lantern` example from [Client plugins](plugins.md), in its
`tests/` folder:

```js
--8<-- "plugins/lantern/tests/test_lantern.mjs"
```

Run them with `node --test tests/*.mjs`. Taflor's own checks run them too
(`server/taflor_server/tests/js/test_docs_examples.mjs`), so this page can't drift from what the
kit does.

## What the kit gives you { #kit }

`mountPlugin(manifest, options)` starts one plugin. With `dir` (the plugin's folder) it imports the
entry and reads labels and data files from there, and `@taflor/api` resolves to the core's API
module. It returns:

| field | what |
|---|---|
| `ctx` | the plugin's context, as `activate` got it |
| `activated` | what `activate` returned, awaited (the page's loader drops it) |
| `registry` | the registries, with the core's entries and the plugin's (`registry.registry("tableEffects")`) |
| `notices` | what the GM was told (`ctx.ui.notify`, failures), `[message, level]` |
| `logged`, `reports` | console lines, and the `plugin.error` reports the page would send |
| `sync`, `messages` | the in-memory sync (`memorySync()`): what the plugin wrote and what the "server" answered |
| `state`, `reason` | `"active"`, or why not (with `allowFailure: true` it doesn't throw) |
| `unmount()` | stops it as the page does: `deactivate`, then the rollback. Throws if `deactivate` failed |

Options include `host` (a `fakeHost({...})`: role, user, capabilities, providers), `settings`,
`timeoutMs`, `sync` (a `memorySync({role, table, objects})`), and `mounts` and `tools` to inspect what the plugin contributed to menus, the HUD and
the tool chain (`new Mounts()` and `new Tools()` of the client).

The kit starts the plugin before the table's state arrives, as the page does, so
[`ctx.table`](plugins.md#table-data) is empty at first. `mounted.sync.connect()` and
`await mounted.sync.settle()` deliver the state. `mounted.sync.table.ext` is what the "server" keeps,
and `mounted.emit({type: "table.updated", table})` plays a change by someone else.

[`ctx.objects`](plugins.md#objects) works on the same sync: `memorySync({objects})` gives the table
its first objects, and `mounted.sync.calls` lists every write as `["create", kind, fields]`,
`["update", id, patch]` or `["delete", id]`. The kit refuses what the server would refuse by role,
lock, permission and kind. It doesn't check `data` against a kind's keys or its `dataSchema`, so try
those on a real table.

With `bundle: true` (and `dir`), the kit starts the plugin from its bundle in `<dir>/_bundle/`
instead of its source entry (SPEC §10.8). Pass a path instead of `true` to take the bundle from
another folder that holds its `bundle.json`, such as one that `bundle-plugins.mjs --out DIR`
wrote. The kit reads `bundle.json` first and throws if the bundle is missing, belongs to another
plugin, lacks a file or is stale, that is, built from sources that have changed since. So a test
never runs an old bundle by mistake. For Taflor's bundled plugins, `scripts/bundle` builds the
bundles, and its equivalence test mounts every code plugin both ways and compares what each
registers. For your own plugin, build with your bundler first and mount the result the same way.

The checks:

- `manifestProblems(manifest, {dir})` - one line per problem, as the server words them: the
  schema, and every file the manifest names exists inside the folder. `assertValidManifest`
  throws instead.
- `assertRegisteredAsDeclared(registries, manifest)` - the plugin registered exactly the names its
  `contributes` declares, under its namespace, its `performance` keys included.
- `assertOwnNamespace(mounted, manifest)` - nothing written outside the plugin's namespace: no
  registry entry under another id, no `data.ext.<other>` in its object writes, no other plugin's
  value on the table.
- `runEffect(def, {frames})` - plays a `tableEffects` def on a fake canvas as the core's engine
  does, and returns `{frames, avgMs, maxMs, calls}`.
- `perfProbe({budgetMs})` - a frame scheduler on simulated frames that times `ctx.frame` callbacks
  for real: `run(frames)`, `stat(owner)`, `assertWithinBudget(owner)`. `mountPlugin` uses one,
  `mounted.probe`.
- `playerData(manifest, object)` - the object's `data` as a player gets it, without the keys the
  manifest's [`dataPolicies`](reference/manifest.md#data-policies) keep for the game master.
- `imageOverlayBench({object, role, scale, explored})` - a table with one map for
  [`ctx.ui.imageOverlay`](plugins.md#image-overlays). Pass its `mounts` to `mountPlugin` and call
  `settle()`. Then `look({x, y, scale})` moves the camera, `click(x, y)` and `hover(x, y)` point at a
  spot of the map, `change(patch)` changes it and `elements()` are the overlays. It draws nothing, so
  whether a picture is sharp shows only in a browser.
- `fakeTable()`, `fakeStore()`, `fakeCamera()` - a real `Table` prototype without the DOM, for
  bundled kinds that attach to the table.

## Token overlays { #overlays }

`drawOverlays(token)` draws a token's overlays as the table page does, on the kit's small DOM
(`Element`, `installDom()`). It reads the overlay defs from the page's registries, so mount the
plugin there:

```js
import { drawOverlays, mountPlugin, pageRegistries, readManifest } from "@taflor/testkit";

const mounted = await mountPlugin(manifest, { dir, registries: pageRegistries });
const drawn = drawOverlays({ id: "t-1", kind: "token", name: "Wren", data: { wounds: 2 } });
assert.equal(drawn.element("wound-marks:wounds").textContent, "2");
assert.equal(drawn.shown("left").length, 1);
await mounted.unmount();
```

`element(id)` is an overlay's element by its id, `shown(slot)` the shown elements of `above`,
`right` or `left`. Pass `{into: drawn.overlays}` to draw the same token again after a change,
as the page does. `hideSwitches()`, `hideSwitchLabel(switch)` and `overlayLabel(...)` give the
GM's switches and their text, with the plugin's own labels. `server/taflor_server/tests/js/
test_standalone_characters.mjs` tests the standalone server's overlays this way.

A mounted plugin has hooks of its own: a test that wants the page's dice tray to ask its
`dice.summary` provider hands the provider on, as `test_docs_examples.mjs` does for the
`pbta-moves` example of [Dice beyond the spec](dice.md).

## The protocol conformance suite { #conformance }

The conformance suite is for servers and hosts, not plugins: it checks that a table authority
answers the protocol as specified. The scenarios live in `@taflor/protocol`
(`protocol/conformance/v3/<capability>/*.yaml`, format in `protocol/conformance/FORMAT.md`): a
fixture with seats, objects, explored fog, documents and a combat, then steps that `send`,
`expect`, `never` and `expectClose`. A server or host claims a capability only if it passes that
capability's scenarios.

Two runners exist:

- Python, in-process, against `taflor_server`: `taflor_server.testing.conformance.run_scenario`.
  `server/taflor_server/tests/test_conformance.py` runs every scenario on the test host, and
  `server/taflor_server/standalone/tests/test_conformance.py` on the standalone host. A host that
  replaces Taflor's (PhaseSix, for example) runs the same tests with its own host class and a
  `seat(table, user, role)` function that gives a user a role the way the host does.
- JavaScript: `runScenario(scenario, target)` of `protocol/conformance.js`, with
  `loadScenarios()` and the message validators. The client plays every scenario against its
  offline authority, `OfflineSync`
  (`server/taflor_server/tests/js/test_conformance_offline.mjs`), which lists the scenarios only a
  server can pass, with the reason.

A network runner against any running server is planned for a later 1.x release.
