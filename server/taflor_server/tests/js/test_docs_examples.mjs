// The example plugins of the docs (docs/examples/plugins/, shown in the pages of docs/extending/ and
// docs/extending/examples/) run: each starts through the testkit as the page's loader starts it,
// registers what its manifest declares, and does what the docs say it does. A docs example that
// stops working fails here, not in a reader's table.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.window.matchMedia ??= () => ({ matches: false, addEventListener() {} });
void Element;
const { assertOwnNamespace, assertRegisteredAsDeclared, mountPlugin, readManifest, runEffect } = await import("../../../../testkit/index.js");
const { Mounts } = await import("../../static/table/js/plugins/mounts.js");
const { Tools } = await import("../../static/table/js/tools.js");
const { Access } = await import("../../static/table/js/access.js");
const { diceKinds, rollSummary } = await import("../../static/table/js/diceResult.js");
const { hooks } = await import("../../static/table/js/plugins/hooks.js");
const { cssId } = await import("../../static/table/js/plugins/ids.js");

// The lantern example's own tests (shown in docs/extending/testing.md) run with these.
await import("../../../../docs/examples/plugins/lantern/tests/test_lantern.mjs");
// The content example's (shown in docs/extending/content-plugins.md).
await import("../../../../docs/examples/plugins/sea-patterns/tests/test_sea_patterns.mjs");
// And the example system's (shown in docs/extending/systems.md): its manifest, schema, dice classes
// and its sheet page against a scripted table.
await import("../../../../docs/examples/plugins/pbta-system/tests/test_pbta_system.mjs");
// The image overlay example's (docs/extending/examples/overlay.md).
await import("../../../../docs/examples/plugins/map-places/tests/test_map_places.mjs");
// And the client half of the server extension example's (docs/extending/first-server-extension.md).
await import("../../../../docs/examples/plugins/clocks/tests/test_clocks.mjs");

const example = (name) => fileURLToPath(new URL(`../../../../docs/examples/plugins/${name}/`, import.meta.url));

test("lantern: its effect, its menu entry and its tool", async () => {
  const dir = example("lantern");
  const manifest = readManifest(dir);
  const mounts = new Mounts();
  const tools = new Tools();
  // The keys the core takes on a real table (Table.js `_mountTools`, the "pan" tool), so a
  // clash with them shows here: the example's key once was `l`, and its tool never worked.
  const panKeys = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "a", "d", "w", "s", "h", "l", "k", "j", " "];
  tools.register("pan", { slot: "modal", keys: panKeys.map((key) => ({ key, mod: "" })) });
  tools.applyAccess(new Access({ role: "gm", me: { user_id: 1, is_gm: true } }));
  const mounted = await mountPlugin(manifest, { dir, mounts, tools });
  try {
    assertRegisteredAsDeclared(mounted.registry, manifest);
    assertOwnNamespace(mounted, manifest);

    // The effect under its persisted id, with its namespaced Performance switch, drawn as the
    // core's engine draws it.
    const glow = mounted.registry.registry("tableEffects").get("lantern:glow");
    assert.equal(glow.perfKey, "lantern:glow");
    const played = runEffect(glow, { frames: 30 });
    assert.equal(played.frames, 30);
    assert.ok(played.calls.get("fillRect") > 0);
    assert.ok(played.avgMs < 2, "well within the 2 ms frame budget");

    // The table menu's entry, which tells where the lantern burns.
    const [entry] = mounts.menuEntries(["table"]).filter((one) => one.owner === "lantern");
    const [item] = entry.def.build({ target: null, selection: [], at: { x: 10.4, y: 20.6 }, access: null, client: {} });
    assert.equal(item.label, "Light a lantern here");
    item.action();
    assert.deepEqual(mounted.notices.at(-1), ["A lantern burns at 10, 21.", "info"]);

    // The tool: in the chain under its persisted id, with a HUD button, switched by its key.
    assert.ok(tools.list().some((one) => one.id === "lantern:lantern" && one.def.slot === "draw"));
    assert.ok(mounts.hudButtons().some((button) => button.owner === "lantern" && button.def.group === "tools"));
    assert.deepEqual(tools.conflicts, []);
    const press = { key: "n", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, preventDefault() {} };
    assert.equal(tools.keyDown(/** @type {any} */ (press)), true);
    assert.equal(mounted.ctx.tools.isActive("lantern"), true);
    mounted.ctx.tools.deactivate("lantern");
    assert.equal(mounted.ctx.tools.activate("lantern"), true);
    assert.equal(mounted.ctx.tools.isActive("lantern"), true);
  } finally {
    await mounted.unmount();
  }
  assert.equal(mounted.registry.registry("tableEffects").get("lantern:glow"), undefined, "everything goes with the plugin");
});

test("clocks: the game master's table menu adds clocks through the server extension", async () => {
  const dir = example("clocks");
  const manifest = readManifest(dir);
  const mounts = new Mounts();
  const mounted = await mountPlugin(manifest, { dir, mounts });
  const sent = [];
  mounted.sync.sendMessage = (type, payload) => (sent.push([type, payload]), Promise.resolve({ id: "c1" }));
  try {
    const [entry] = mounts.menuEntries(["table"]).filter((one) => one.owner === "clocks");
    const items = entry.def.build({ target: null, selection: [], at: { x: 10.4, y: 20.6 }, access: null, client: {} });
    assert.deepEqual(items.map((item) => item.label), [4, 6, 8].map((n) => `Add a clock with ${n} segments`));
    await items[1].action();
    assert.deepEqual(sent, [["x.clocks.add", { x: 10, y: 21, segments: 6 }]]);
  } finally {
    await mounted.unmount();
  }
});

test("ink-cobalt: a skin brings data and CSS, no code", async () => {
  const dir = example("ink-cobalt");
  const manifest = readManifest(dir);
  assert.equal(manifest.entry, undefined);
  const mounted = await mountPlugin(manifest, { dir });
  try {
    assertRegisteredAsDeclared(mounted.registry, manifest);
    assert.equal(mounted.registry.registry("noteInks").get("ink-cobalt:cobalt").label, "ink.cobalt");
    // The page writes the id into data-note-ink as cssId() makes it ("--" for ":"), and the
    // example's stylesheet selects that value: with the stored id it would match no element.
    const { readFileSync } = await import("node:fs");
    const css = readFileSync(new URL("inks.css", `file://${dir}`), "utf8");
    assert.ok(css.includes(`[data-note-ink="${cssId("ink-cobalt:cobalt")}"]`), css);
  } finally {
    await mounted.unmount();
  }
});

test("harbour-skin: a table skin from a data file, every token checked", async () => {
  const dir = example("harbour-skin");
  const manifest = readManifest(dir);
  assert.equal(manifest.entry, undefined);
  const mounted = await mountPlugin(manifest, { dir });
  try {
    assertRegisteredAsDeclared(mounted.registry, manifest);
    const harbour = mounted.registry.registry("skins").get("harbour-skin:harbour");
    assert.equal(harbour.tokens["--table-accent"], "#2f8f9d");
    assert.match(harbour.stylesheet, /harbour-skin\/harbour\.css\?v=0\.1\.0$/);
  } finally {
    await mounted.unmount();
  }
});

test("pbta-moves: the dice tray's summary line and chips come from its providers", async () => {
  const dir = example("pbta-moves");
  // A mounted plugin's hooks are its own (mountPlugin passes no table hooks), so its providers
  // are handed on to the page's hooks, which the dice tray and the dice log ask.
  const plugin = (await import(new URL("main.js", `file://${dir}`).href)).default;
  const page = hooks.forPlugin({ id: "pbta-moves" });
  const offs = [];
  const wrapped = {
    activate: (ctx) => plugin.activate({
      ...ctx,
      hooks: { ...ctx.hooks, provide: (name, impl) => (offs.push(page.provide(name, impl)), ctx.hooks.provide(name, impl)) },
    }),
  };
  const mounted = await mountPlugin(readManifest(dir), { dir, plugin: wrapped });
  const roll = (total, faces, ext = {}) => ({ total, dice: faces.map((value) => ({ value, sides: 6, exploded: false })), classes: [], ext });
  try {
    assert.equal(rollSummary(roll(11, [5, 6])), "strong hit");
    assert.equal(rollSummary(roll(8, [3, 5], { pbta: { move: "Go aggro" } })), "Go aggro: weak hit, at a cost");
    assert.equal(rollSummary(roll(4, [1, 3])), "miss");
    assert.deepEqual(diceKinds(roll(7, [6, 1]), roll(7, [6, 1]).dice), ["success", "fail"]);
  } finally {
    await mounted.unmount();
    for (const off of offs) off();
  }
  assert.equal(rollSummary(roll(11, [5, 6])), null, "without the plugin, no line");
});

// The short snippets of the extending pages (```js blocks that are not included from a file) run as
// the body of a plugin's `activate(ctx)`, with the real context.
test("every inline js snippet of the extending pages runs in activate(ctx)", async () => {
  const { readFileSync } = await import("node:fs");
  const docs = new URL("../../../../docs/extending/", import.meta.url);
  const AsyncFunction = (async () => {}).constructor;
  let ran = 0;
  for (const page of ["plugins.md", "systems.md", "dice.md", "testing.md"]) {
    const text = readFileSync(new URL(page, docs), "utf8");
    for (const [, code] of text.matchAll(/^```js\n([\s\S]*?)^```$/gm)) {
      if (code.includes("--8<--") || /^\s*import /m.test(code)) continue;
      const manifest = {
        manifestVersion: 2, id: "docs-snippet", version: "0.1.0", kind: "client", title: { en: "Snippet" }, api: "^1.2", entry: "main.js",
        permissions: [{ name: "objects.write", reason: "The docs' notes" }],
        performance: [{ key: "glow", cost: { blink: "low", gecko: "low" } }],
      };
      const mounted = await mountPlugin(manifest, { plugin: { activate: new AsyncFunction("ctx", code) } });
      await mounted.unmount();
      ran++;
    }
  }
  assert.ok(ran >= 2, `ran ${ran} snippets`);
});
