// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// Registry and namespace assertions: a plugin registers what it declares, under its own names.
import assert from "node:assert/strict";
import test from "node:test";

import { assertOwnNamespace, assertRegisteredAsDeclared, declaredIds, memorySync, Registries } from "../index.js";

const plugin = {
  id: "sea-pack",
  contributes: { tableEffects: ["calm", "swell"], objectKinds: { buoy: {} }, clothPatterns: { data: "data/patterns.json" } },
  performance: [{ key: "waves", cost: { blink: "low", gecko: "low" } }],
};

/** The registries after the plugin registered `effects` (short names) and its manifest's switches. */
function registered(effects = ["calm", "swell"]) {
  const registries = new Registries();
  registries.registerPerformance(plugin, plugin.performance);
  const view = registries.forPlugin({ ...plugin, performance: ["waves"] });
  for (const name of effects) view.tableEffects.register(name, { perfKey: "waves" });
  view.objectKinds.register("buoy", { Class: class {} });
  return { registries, view };
}

test("the declared ids are the persisted ones", () => {
  assert.deepEqual(declaredIds(plugin), new Map([
    ["tableEffects", new Set(["sea-pack:calm", "sea-pack:swell"])],
    ["objectKinds", new Set(["sea-pack:buoy"])],
    ["performance", new Set(["sea-pack:waves"])],
  ]));
  // A bundled plugin's ids are prefixed as well (N1): bare ids are the core's.
  assert.deepEqual(declaredIds({ ...plugin, bundled: true }).get("objectKinds"), new Set(["sea-pack:buoy"]));
});

test("registered as declared passes; a missing or an undeclared one fails", () => {
  assertRegisteredAsDeclared(registered().registries, plugin);
  assert.throws(() => assertRegisteredAsDeclared(registered(["calm"]).registries, plugin), /tableEffects: declared but not registered: sea-pack:swell/);
  const { registries } = registered();
  // Past the plugin's view, e.g. through a leaked core registry.
  registries.registry("pingStyles").register("sea-pack:anchor", {}, "sea-pack");
  assert.throws(() => assertRegisteredAsDeclared(registries, plugin), /pingStyles: registered but not declared: sea-pack:anchor/);
  // A content data file brings names the manifest doesn't list.
  registries.registry("clothPatterns").register("sea-pack:sand", {}, "sea-pack");
  assert.throws(() => assertRegisteredAsDeclared(registries, plugin), (error) => !/clothPatterns/.test(error.message));
});

test("its own namespace: registry entries and ext writes", async () => {
  const { registries } = registered();
  assertOwnNamespace({ registries }, plugin);
  registries.registry("tokenFrames").register("porthole", {}, "sea-pack");
  assert.throws(() => assertOwnNamespace({ registries }, plugin), /tokenFrames: porthole is outside its namespace/);
  // A bundled base plugin's ids are `<plugin>:<name>` too (N1). A bare id is the core's.
  const bundled = { id: "token-frames", bundled: true, contributes: { tokenFrames: ["rope"] } };
  const core = new Registries();
  core.forPlugin(bundled).tokenFrames.register("rope", {});
  assertOwnNamespace({ registries: core }, bundled);
  core.registry("tokenFrames").register("crystal", {}, "token-frames");
  assert.throws(() => assertOwnNamespace({ registries: core }, bundled), /tokenFrames: crystal is outside its namespace/);

  const sync = memorySync({ objects: [{ id: "n1", kind: "note", x: 0, y: 0, width: 50, height: 50, data: {} }] });
  sync.update("n1", { data: { ext: { "sea-pack": { tide: 1 } } } });
  await sync.create("note", { x: 0, y: 0, width: 50, height: 50, data: { ext: { "sea-pack": {} } } });
  assertOwnNamespace({ calls: sync.calls }, plugin);
  sync.update("n1", { data: { ext: { "dice-pack": { roll: 6 } } } });
  assert.throws(() => assertOwnNamespace({ calls: sync.calls }, plugin), /update: data.ext.dice-pack is another plugin's/);
});
