// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// mountPlugin(): one plugin started by the real loader and context, over the kit's fakes.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { assertOwnNamespace, assertRegisteredAsDeclared, fakeHost, memorySync, mountPlugin } from "../index.js";
import { Hooks } from "../../server/taflor_server/static/table/js/plugins/hooks.js";
import { sourcesHash } from "../../scripts/bundle/sources.mjs";

const manifest = {
  manifestVersion: 2,
  id: "sea-pack",
  version: "1.2.0",
  kind: "client",
  title: { en: "Sea pack" },
  api: "^1.0",
  entry: "main.js",
  contributes: { tableEffects: ["calm"] },
  performance: [{ key: "waves", cost: { blink: "low", gecko: "medium" } }],
};

/** A plugin folder with these files; removed after the test. */
function folder(t, files) {
  const dir = mkdtempSync(join(tmpdir(), "testkit-mount-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  for (const [path, content] of Object.entries(files)) {
    mkdirSync(join(dir, path, ".."), { recursive: true });
    writeFileSync(join(dir, path), typeof content === "string" ? content : JSON.stringify(content));
  }
  return dir;
}

test("activate gets a real ctx; what it registers is the plugin's, under its namespace", async () => {
  let got = null;
  const disposed = [];
  const mounted = await mountPlugin(manifest, {
    settings: { tide: "high" },
    plugin: {
      activate(ctx) {
        got = ctx;
        ctx.registry.tableEffects.register("calm", { perfKey: "waves" });
        ctx.frame.request(() => {}, { perfKey: "waves" });
        ctx.dispose(() => disposed.push("dispose"));
      },
      deactivate: () => disposed.push("deactivate"),
    },
  });
  assert.equal(mounted.state, "active");
  assert.equal(mounted.ctx, got);
  assert.ok(Object.isFrozen(got));
  assert.deepEqual([got.plugin.id, got.plugin.version, got.plugin.settings], ["sea-pack", "1.2.0", { tide: "high" }]);
  assert.deepEqual([got.me.role, got.me.isGm, got.me.userId], ["gm", true, 1]);
  assert.equal(mounted.registry.registry("tableEffects").get("sea-pack:calm")?.perfKey, "sea-pack:waves");
  assert.ok(mounted.registry.performance.has("table-effect"), "the core's switches are there");
  assertRegisteredAsDeclared(mounted.registry, manifest);
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, manifest);
  mounted.probe.run(30);
  mounted.probe.assertWithinBudget("sea-pack");

  await mounted.unmount();
  assert.deepEqual(disposed, ["deactivate", "dispose"]);
  assert.equal(mounted.registry.registry("tableEffects").has("sea-pack:calm"), false);
  assert.equal(mounted.registry.performance.has("sea-pack:waves"), false);
  assert.throws(() => got.dispose(() => {}), /the plugin was stopped/);
});

test("each mount has its own registries, host and sync; emit reaches the sync", async () => {
  const plugin = { activate: (ctx) => ctx.registry.tableEffects.register("calm", { perfKey: "table-effect" }) };
  const one = await mountPlugin(manifest, { plugin });
  const two = await mountPlugin(manifest, { plugin, host: fakeHost({ role: "player", userId: 5 }) });
  assert.notEqual(one.registry, two.registry, "no R-5 clash between tests");
  assert.deepEqual([two.ctx.me.role, two.ctx.me.isGm, two.sync.me.role], ["player", false, "player"]);
  const heard = [];
  two.sync.on("message", (message) => heard.push(message.type));
  two.emit({ type: "table.updated", table: {} });
  assert.deepEqual(heard, ["table.updated"]);
  assert.equal(two.messages.at(-1).type, "table.updated");
  const sync = memorySync();
  assert.equal((await mountPlugin(manifest, { plugin, sync })).sync, sync);
});

test("from its folder: the entry, @taflor/api, labels and data files", async (t) => {
  const dir = folder(t, {
    "table-plugin.json": "{}",
    "main.js": `import { API_VERSION } from "@taflor/api";
      export default { activate(ctx) { ctx.registry.tableEffects.register("calm", { perfKey: "waves", api: API_VERSION, label: ctx.plugin.t("effect.calm") }); } };`,
    "labels/en.json": { "effect.calm": "Calm sea" },
    "data/patterns.json": { sand: { label: "Sand" } },
  });
  const withFiles = { ...manifest, labels: { en: "labels/en.json" }, contributes: { ...manifest.contributes, clothPatterns: { data: "data/patterns.json" } } };
  const mounted = await mountPlugin(withFiles, { dir });
  const effect = mounted.registry.registry("tableEffects").get("sea-pack:calm");
  assert.deepEqual([effect.api, effect.label], ["1.0.0", "Calm sea"]);
  assert.deepEqual(mounted.registry.registry("clothPatterns").get("sea-pack:sand"), { label: "Sand" });
  assertRegisteredAsDeclared(mounted.registry, withFiles);
  // The manifest is checked against the folder first.
  await assert.rejects(mountPlugin({ ...manifest, entry: "gone.js" }, { dir }), /"gone.js" is not a file of the plugin/);
});

test("a plugin that fails to start throws with the loader's log, or reports its failure", async () => {
  const broken = { activate: (ctx) => {
    ctx.registry.tableEffects.register("calm", { perfKey: "waves" });
    throw new Error("no sea today");
  } };
  await assert.rejects(mountPlugin(manifest, { plugin: broken }), /sea-pack did not start \(failed[^)]*\):\n.*no sea today/s);
  const failed = await mountPlugin(manifest, { plugin: broken, allowFailure: true });
  assert.equal(failed.state, "failed");
  assert.equal(failed.registry.registry("tableEffects").has("sea-pack:calm"), false, "rolled back");
  assert.equal(failed.notices.length, 1, "the GM is told");
  await assert.rejects(mountPlugin(manifest, { plugin: { activate: () => new Promise(() => {}) }, timeoutMs: 20 }), /did not start/);
});

test("unmount is the loader's stop: run.handle cleared, a failing or hanging deactivate fails the test", async () => {
  const mounted = await mountPlugin(manifest, { plugin: { activate() {}, deactivate() {} } });
  const run = mounted.loader.runs.get("sea-pack");
  await mounted.unmount();
  assert.deepEqual([mounted.state, mounted.reason, run.handle], ["stopped", "unmount", null]);
  await mounted.unmount(); // once stopped, nothing more

  const throwing = await mountPlugin(manifest, {
    plugin: {
      activate: (ctx) => ctx.registry.tableEffects.register("calm", { perfKey: "table-effect" }),
      deactivate() {
        throw new Error("left a timer");
      },
    },
  });
  await assert.rejects(throwing.unmount(), /sea-pack: deactivate failed: .*left a timer/);
  assert.equal(throwing.registry.registry("tableEffects").has("sea-pack:calm"), false, "rolled back all the same");

  const hanging = await mountPlugin(manifest, { timeoutMs: 20, plugin: { activate() {}, deactivate: () => new Promise(() => {}) } });
  await assert.rejects(hanging.unmount(), /took longer than 20 ms/);
  assert.equal(hanging.state, "stopped");
});

test("with the page's hooks: the plugin's listeners, filters and providers are there, guarded, gone after unmount", async () => {
  const hooks = new Hooks({ report() {} });
  const seen = [];
  const plugin = {
    activate(ctx) {
      ctx.hooks.on("dice.rolled", (roll) => {
        if (roll.total < 0) throw new Error("no negative rolls");
        seen.push(roll.total);
      });
      ctx.hooks.filter("menu.table", (items) => [...items, "sea-pack"]);
      ctx.hooks.provide("dice.summary", (roll) => `${roll.total} waves`);
    },
  };
  const mounted = await mountPlugin(manifest, { plugin, hooks });
  hooks.emit("dice.rolled", { total: 7 });
  assert.deepEqual(seen, [7]);
  assert.deepEqual(hooks.apply("menu.table", ["core"]), ["core", "sea-pack"]);
  assert.equal(hooks.callProvider("dice.summary", null, { total: 3 }), "3 waves");
  assert.equal(hooks.providerOwner("dice.summary"), "sea-pack");
  // A throwing listener goes through the plugin's guard: logged, the others still run.
  hooks.emit("dice.rolled", { total: -1 });
  assert.equal(mounted.logged.filter(([level]) => level === "error").length > 0, true, "the guard logged it");
  await mounted.unmount();
  hooks.emit("dice.rolled", { total: 9 });
  assert.deepEqual(seen, [7]);
  assert.deepEqual(hooks.apply("menu.table", ["core"]), ["core"]);
  assert.equal(hooks.callProvider("dice.summary", null, { total: 3 }), null);

  // Without the option the plugin's hooks are its own: the test's never reach it.
  const own = await mountPlugin(manifest, { plugin });
  hooks.emit("dice.rolled", { total: 5 });
  assert.deepEqual(seen, [7]);
  await own.unmount();
});

// The option `bundle` (scripts/bundle, bundle format 1): the plugin starts from `_bundle/` when the
// bundle is fresh. These bundles are written by hand: building real ones needs esbuild, which the
// equivalence test in scripts/bundle/tests does for the bundled plugins.
const SOURCE = 'export default { activate(ctx) { ctx.registry.tableEffects.register("calm", { perfKey: "waves", from: "source" }); } };\n';
const BUNDLED = 'export default { activate(ctx) { ctx.registry.tableEffects.register("calm", { perfKey: "waves", from: "bundle" }); } };\n';

/** A plugin folder with a hand-written bundle of its sources in `<bundleDir>` (relative to it). */
function bundledFolder(t, { bundleDir = "_bundle", plugin = manifest.id } = {}) {
  const dir = folder(t, { "table-plugin.json": manifest, "main.js": SOURCE });
  const description = { format: 1, plugin, entry: "main.js", sources: sourcesHash(dir), bundler: "hand", files: ["main.js"] };
  mkdirSync(join(dir, bundleDir), { recursive: true });
  writeFileSync(join(dir, bundleDir, "main.js"), BUNDLED);
  writeFileSync(join(dir, bundleDir, "bundle.json"), JSON.stringify(description));
  return dir;
}

const from = (mounted) => mounted.registry.registry("tableEffects").get("sea-pack:calm")?.from;

test("bundle: true starts the plugin from <dir>/_bundle/, without it from its sources", async (t) => {
  const dir = bundledFolder(t);
  assert.equal(from(await mountPlugin(manifest, { dir })), "source");
  const mounted = await mountPlugin(manifest, { dir, bundle: true });
  assert.equal(from(mounted), "bundle");
  assertRegisteredAsDeclared(mounted.registry, manifest);
});

test("bundle: a path takes the bundle from that folder (bundle-plugins.mjs --out)", async (t) => {
  const dir = bundledFolder(t, { bundleDir: "tests/out" });
  assert.equal(from(await mountPlugin(manifest, { dir, bundle: join(dir, "tests/out") })), "bundle");
});

test("bundle: a stale, foreign or missing bundle throws instead of starting", async (t) => {
  const stale = bundledFolder(t);
  writeFileSync(join(stale, "main.js"), SOURCE.replace("source", "edited"));
  await assert.rejects(mountPlugin(manifest, { dir: stale, bundle: true }), /sea-pack: the bundle at .* is stale/);
  const foreign = bundledFolder(t, { plugin: "dice" });
  await assert.rejects(mountPlugin(manifest, { dir: foreign, bundle: true }), /is the bundle of dice/);
  const none = folder(t, { "table-plugin.json": manifest, "main.js": SOURCE });
  await assert.rejects(mountPlugin(manifest, { dir: none, bundle: true }), /sea-pack: no bundle at .*run scripts\/bundle/);
  await assert.rejects(mountPlugin(manifest, { bundle: true }), /bundle needs the plugin's folder/);
});

test("activated: what activate returned, awaited; this stays the plugin", async () => {
  const plugin = {
    tide: "high",
    async activate(ctx) {
      ctx.registry.tableEffects.register("calm", { perfKey: "waves" });
      return { tide: this.tide };
    },
  };
  const mounted = await mountPlugin(manifest, { plugin });
  assert.deepEqual(mounted.activated, { tide: "high" });
  const silent = await mountPlugin(manifest, { plugin: { activate(ctx) { ctx.registry.tableEffects.register("calm", { perfKey: "waves" }); } } });
  assert.equal(silent.activated, undefined);
  const broken = await mountPlugin(manifest, { plugin: /** @type {any} */ ({}), allowFailure: true });
  assert.equal(broken.state, "failed");
  assert.match(broken.logged.flat().map(String).join("\n"), /its entry exports no default \{activate\}/);
});

test("ctx.messages: the manifest's messages through the memory sync, checked like the server", async (t) => {
  const withMessages = {
    ...manifest,
    // Messages speak the protocol: the manifest names its versions.
    protocol: [3],
    messages: [
      { name: "gull-cry", mode: "relay", roles: ["gm", "player"], schema: "cry.json", rate: "2/s" },
      { name: "whisper", mode: "relay", to: "gm", roles: ["player"], schema: "cry.json" },
    ],
  };
  const dir = folder(t, { "cry.json": { type: "string", maxLength: 5 }, "main.js": "export default {};" });
  /** @type {unknown[][]} */
  const heard = [];
  const plugin = {
    /** @param {any} ctx */
    activate(ctx) {
      ctx.messages.on("gull-cry", (/** @type {unknown} */ payload, /** @type {any} */ from) => heard.push([payload, from.by]));
    },
  };
  const mounted = await mountPlugin(withMessages, { plugin, dir });
  const { ctx, sync } = mounted;
  assert.equal(await ctx.messages.send("gull-cry", "kraa"), undefined);
  await sync.settle();
  assert.deepEqual(heard, [["kraa", 1]]);
  assert.deepEqual(sync.calls.at(-1), ["sendMessage", "x.sea-pack.gull-cry", "kraa"]);
  await assert.rejects(ctx.messages.send("gull-cry", "kraaaaa"), (/** @type {any} */ error) => error.code === "payload.invalid");
  await assert.rejects(ctx.messages.send("gull-cry", "k"), (/** @type {any} */ error) => error.code === "rate.limited");
  await assert.rejects(ctx.messages.send("whisper", "k"), (/** @type {any} */ error) => error.code === "role.denied");
  await assert.rejects(ctx.messages.send("shout", "k"), (/** @type {any} */ error) => error.code === "message.unregistered");
  assert.throws(() => ctx.messages.send("No such", 1), /is no message name/);
  // Its listeners go with the plugin.
  await mounted.unmount();
  sync.emit("message", /** @type {any} */ ({ type: "x.sea-pack.gull-cry", payload: "late", by: 2 }));
  assert.equal(heard.length, 1);
});
