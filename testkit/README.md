<!--
SPDX-FileCopyrightText: 2026 The Taflor authors

SPDX-License-Identifier: MPL-2.0
-->

# @taflor/testkit

Test helpers for Taflor table plugins (SPEC §7.15, §13.3). Every bundled plugin's tests use it,
and third-party plugin repositories get the same checks. It runs in Node (22.15 or newer, for
`module.registerHooks`) with `node:test`, without a browser. It is MPL-2.0 and
not published on npm for now: it imports the table client from this repository (`src/client.js`
and `src/table.js` name the modules), so it runs from a Taflor checkout. A plugin author without
one runs Taflor from its container image.

| export | what |
|---|---|
| `fakeHost(options)` | a `ClientHost` (SPEC §3.5) built by the client's own `readClientHost` from a page config: role, user, members, capabilities, language, and the providers (`host.tokens`, `rolls`, `files`, ...) a test names |
| `memorySync(options)` | the client's `OfflineSync` as the authority: answers like the server, role and permission checks included. Adds `messages` (every server message it delivered), `calls` (every write asked of it, `[method, ...args]`, those of `ctx.objects` as `create`, `update` and `delete`) and `settle()` (resolves once the answers asked for so far are delivered) |
| `fakeTable(overrides)`, `fakeStore(state)`, `fakeCamera(fields)`, `inert(fields)`, `TABLE_FIELDS` | a real `Table` prototype without the DOM: every constructor field exists, as a working fake or an inert component that accepts any call. `fakeStore({registries})` gives its rows their kind from those registries (a `mountPlugin`'s `registry`), so a kind the mounted plugin registered is found; without it, from the page's. Moved from the client's `tests/js/fakes.mjs`, which re-exports them |
| `manifestProblems(manifest, {dir})`, `assertValidManifest`, `readManifest(dir)`, `MANIFEST_FILE` | the manifest validator: `@taflor/protocol`'s `manifest/v2.json` with ajv (D9), one line per problem as the server words them. With the plugin's folder, every file the manifest names (`entry`, `styles`, `labels`, data files, `dataSchema`, `types`) must exist inside it, and every schema must compile |
| `assertRegisteredAsDeclared(registries, plugin)` | the plugin registered exactly the names its manifest declares (R-1), under its namespace (`<plugin>:<name>`, object kinds included), its `performance` keys included; a contribution with a data file may bring more |
| `assertOwnNamespace({registries, calls}, plugin)` | nothing written outside the plugin's namespace (§7.11): no registry entry under another id, no `data.ext.<other>` in its object writes, no other plugin's value on the table (`memorySync().calls`) |
| `declaredIds(plugin)`, `ownedIds(registries, owner)` | what those assertions compare |
| `perfProbe({budgetMs})` | a first cut of the perf probe: a `FrameScheduler` on simulated frames (60 per second of frame time) whose callbacks are timed for real. `run(frames)`, `stat(owner)`, `assertWithinBudget(owner)` (the scheduler's 2 ms per frame and owner, no callback that threw); `off` and `hidden` switch perf keys and the page |
| `mountPlugin(manifest, options)` | starts one plugin as the page's loader does (SPEC §7.4): the manifest checked, its Performance switches, labels and data files registered, then `activate(ctx)` with the real context (§7.5), over `fakeHost()`, `memorySync()` and registries of its own. Options: `plugin` (the entry's default export) or `dir` (the plugin's folder: entry, labels and data files are read from it; `@taflor/api` resolves to the core's API module), `host`, `sync`, `settings`, `bundled` (a bundled plugin, as its lock entry says, whose ids are `<plugin>:<name>` like every plugin's), `probe`, `timeoutMs`, `allowFailure`, `registries`, `bundle` (with `dir`: start it from its bundle, `true` for `<dir>/_bundle/` or the path of a `bundle-plugins.mjs --out` folder holding `bundle.json`; throws when the bundle is missing or stale, scripts/bundle), a table's `mounts` and `tools` (its Add entries, HUD buttons and tools go there, as on the page), and `hooks`, the page's `Hooks` (its listeners, filters and providers go there, so the test emits and applies them; without it the plugin gets hooks of its own). Returns `{ctx, activated, registry, emit, messages, sync, host, probe, state, reason, notices, logged, reports, loader, unmount}` (`activated`: what `activate` returned, awaited); throws with the loader's log when the plugin does not start. `unmount()` stops it as the page does (`loader.stop`: `deactivate` within `timeoutMs`, then the rollback) and throws when `deactivate` threw or ran out of time |
| `fakeCanvas(width, height)`, `runEffect(def, options)` | a 2D canvas that draws nothing and counts its context's calls (`document.createElement("canvas")` and `DOMMatrix` where Node has none), and a `tableEffects` def played on it as the core's engine does: `create`, `resize`, `frames` calls of `frame`, `still`; returns `{frames, avgMs, maxMs, calls}` |
| `drawOverlays(token, {into})` | a token's overlays drawn as the page draws them, on the kit's DOM: returns `{overlays, element(id), shown(slot)}`. It reads the defs from `pageRegistries`, so mount the plugin there (`mountPlugin(manifest, {dir, registries: pageRegistries})`). `into` draws the same token again |
| `playerData(manifest, object)` | the object's `data` as a player's client gets it: a copy without the keys under `data.ext.<id>` that the manifest's `dataPolicies` keep for the game master (SPEC §5.3) |
| `imageOverlayBench({object, role, scale, viewport, explored})` | a table with one image or map for a plugin's overlays (`ctx.ui.imageOverlay`, SPEC §7.9), run by the core's own class on the kit's DOM. Pass its `mounts` to `mountPlugin`, then `settle()`. `look({x, y, scale})` moves the camera, `change(patch)` and `remove()` the object, `click(x, y, {pointerType})` and `hover(x, y)` point at a spot in fractions of it, `elements()` are the overlays. `explored(x, y)` is a player's fog |
| `pageRegistries`, `hideSwitches()`, `hideSwitchLabel(switch)`, `overlayLabel({label, owner})` | the page's registries, and the GM's switches for overlays with their text (a label key is read in the owning plugin's labels first, then the core's) |
| `Element`, `Text`, `installDom()` | a small DOM for Node: elements with a parent, children and text nodes (a string appended becomes a `Text`, `textContent` reads all the text inside), classes, a dataset, a title, options, simple selectors and listeners. Nothing parses markup. `installDom()` adds `document.createElement` (a fake canvas for "canvas"), `createElementNS`, `body`, `requestAnimationFrame` and `Option` where they are missing. Moved from the client's `tests/js/dom.mjs` |
| `connectSheet({caps, window, timeout})`, `SheetError` | the page's side of the sheet protocol v1 (SPEC §7.14), for a plugin's sheet page: `src/taflor-sheet.js` has no imports, so a plugin copies it into its `frames` folder and the page imports it as it is. It waits for the table's `hello` from the parent window, answers `ready` with `caps`, and resolves with a sheet: `ref`, `token`, `lang`, `theme`, `get(id)`, `update(id, base, patch)`, `roll(spec, {label, ...})` for its actor, `content` and `getContent(plugin, path)` for the game's content packs (since Taflor 1.8), `docs`, `list(query, {fields, follow})` and `create(doc)` for the other documents of a system with the permission `documents` (since Taflor 1.8), `request(type, payload)`, `send(type, payload)`, `on(event, handler)` and `disconnect()`. A refused request rejects with a `SheetError` that has the error's `code`. Its tests run it against the table's own channel (`tests/test_sheet.mjs`) |
| `fakeSheetTable({docs, system, token, lang, theme, roll, packs, creatable, gm})` | the table behind a sheet page, without a browser: the table client's own side of the sheet protocol over documents and content packs in memory. `window` is the page's, for `connectSheet({window})`, and `open()` loads the frame. `change(id, data)` and `remove(id)` are another user's changes, `reconnect()` a lost connection, `doc(id)` the document as the server has it, `sent` and `notices` what the sheet sent to the server and what it had the table show. `packs: null` is a table before Taflor 1.8. `creatable: [{type, subtype}]` is what the user may create for a system with the permission `documents`, and without it the sheet has its own documents only. A document's `access` is the user's level, and 0 hides it |
| `coreRegistries()`, `Registries` | fresh registries with the core's entries (its Performance switches, object kinds, effect groups, ...), as each mount gets them; the client's registries class |
| `@taflor/testkit/browser`: `launchBrowser({browser})`, `watchConsole(context)`, `openTable(context, url)`, `waitConnected(page)`, `objectIds(page)`, `objectElement(page, id)`, `objectCentre(page, id)`, `objectPosition(page, id)`, `waitForObject(page, id, {present})`, `waitForNewObject(page, before)`, `retryOnNetworkChange(step, {attempts})`, `NETWORK_CHANGED`, `findChromium()`, `playwrightChromium(cache)` | a browser smoke against a running Taflor, with playwright-core (an optional peer dependency, `^1.65.2`: only this entry point imports it). `launchBrowser` starts headless Chromium (the system's, `TAFLOR_CHROMIUM` or Playwright's) or Playwright's Firefox (on Linux under an X display such as `xvfb-run`, or it has no WebGL), `watchConsole` collects every page's console errors and uncaught exceptions for `assertClean(allowed)`, and the rest wait for the table to connect and for objects (`[data-object-id]`) to come, go or move (`objectPosition`: where an object stands on the table, `objectCentre`: on the screen). Chromium fails every load in flight when the machine's network changes (`NETWORK_CHANGED`), such as when a container starts or stops, and a page whose modules were among them never runs: `retryOnNetworkChange` runs such a step again in fresh browser contexts, up to 5 times, and lets any other failure through. The repository's browser smoke uses them (`scripts/browser-smoke.mjs`, run by `scripts/browser-smoke.sh`) |

```js
import test from "node:test";
import { assertRegisteredAsDeclared, mountPlugin, readManifest } from "@taflor/testkit";

const dir = new URL("..", import.meta.url).pathname;

test("it starts and registers what it declares", async () => {
  const manifest = readManifest(dir);
  const mounted = await mountPlugin(manifest, { dir });
  assertRegisteredAsDeclared(mounted.registry, manifest);
  await mounted.unmount();
});
```

Inside this repository a plugin's tests import the kit by its path
(`server/taflor_server/tests/fixtures/plugins/fixture-base/tests/test_main.mjs`). The kit's
own tests are in `tests/`, one file per helper: `npm ci && npm test`. `scripts/check.sh` runs
them, and every plugin's tests, in the client unit.
