// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// fakeTable(): a real Table prototype without the DOM; fakeStore(): the real store, filled.
import assert from "node:assert/strict";
import test from "node:test";

import { fakeStore, fakeTable, inert, mountPlugin, TABLE_FIELDS } from "../index.js";
import { TableObject } from "../../server/taflor_server/static/table/js/objects/TableObject.js";

test("every constructor field exists; the real methods run on the fakes", () => {
  const table = fakeTable();
  for (const field of TABLE_FIELDS) assert.ok(field in table, field);
  assert.equal(typeof table._snap, "function", "Table.prototype's methods");
  assert.equal(table.store.access, table.access);
  assert.deepEqual([...table.selection.ids], []);
});

test("overrides win, getters included; the store's rows get their kind", () => {
  const store = fakeStore({ me: { user_id: 4, is_gm: true }, objects: [{ id: "t", kind: "token", data: {} }] });
  const table = fakeTable({ store, isMaster: true });
  assert.equal(table.isMaster, true);
  assert.equal(table.access.isGm, true);
  assert.equal(store.get("t").kindDef.id, "token");
  assert.equal(table.hud.notify("ignored"), undefined, "an inert component accepts any call");
  const hud = inert({ shown: 1 });
  assert.equal(hud.shown, 1);
  assert.equal(typeof hud.anything.deeper, "function");
});

test("with a mounted kind plugin's registries, the store's rows get the plugin's kind", async () => {
  const manifest = {
    manifestVersion: 2, id: "sea-pack", version: "1.0.0", kind: "client", title: { en: "Sea pack" }, api: "^1.0",
    entry: "main.js", contributes: { objectKinds: { buoy: { dataSchema: "kinds/buoy.json" } } },
  };
  class Buoy extends TableObject {}
  const mounted = await mountPlugin(manifest, { plugin: { activate: (ctx) => { ctx.registry.objectKinds.register("buoy", { Class: Buoy, label: "Buoy" }); } } });
  try {
    const rows = () => [{ id: "b", kind: "sea-pack:buoy", data: {} }, { id: "t", kind: "token", data: {} }];
    const store = fakeStore({ objects: rows(), registries: mounted.registry });
    assert.equal(store.get("b").kindDef.id, "sea-pack:buoy");
    assert.equal(store.get("b").kindDef.Class, Buoy);
    assert.equal(store.get("t").kindDef.id, "token", "the core's kinds are there too");
    // The page's registries never saw the mounted plugin: there the buoy is the fallback.
    assert.equal(fakeStore({ objects: rows() }).get("b").kindDef.Class, null);
  } finally {
    await mounted.unmount();
  }
});
