// The bundled plugin gminfo through @taflor/testkit (SPEC §7.7, D21): its kind `gminfo:gminfo`
// with the manifest's half merged in, GM-only, and its table parts, which `attach` builds on
// a table and its detach takes down again (also when the plugin stops).
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

await import("../../../tests/js/dom.mjs");
globalThis.window.requestAnimationFrame ??= () => 0;
globalThis.window.cancelAnimationFrame ??= () => {};
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { kindDef } = await import("../../../static/table/js/objects/registry.js");
const { fakeStore, fakeTable } = await import("../../../tests/js/fakes.mjs");
const { FallbackObject } = await import("../../../static/table/js/objects/FallbackObject.js");
const { attached } = await import("../main.js");
const { GM_INFO_KIND, GM_INFO_NAME } = await import("../GmInfoObject.js");

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
const plugin = { ...manifest, bundled: true };

test("the manifest: a client plugin with code, its stylesheets and its kind", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "client");
  assert.deepEqual(manifest.styles, ["gminfo.css", "gminfo-search.css"]);
  // The manifest declares the kind by its short name.
  assert.deepEqual(Object.keys(manifest.contributes.objectKinds), [GM_INFO_NAME]);
});

test("its kind: gminfo:gminfo, the manifest's box and layer, GM-only, edited in its own card", async () => {
  assert.deepEqual([GM_INFO_NAME, GM_INFO_KIND], ["gminfo", "gminfo:gminfo"]);
  assert.equal(registries.registry("objectKinds").has(GM_INFO_KIND), false, "the core has no GM info any more");
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assertRegisteredAsDeclared(mounted.registry, plugin);
    const kind = kindDef(GM_INFO_KIND);
    assert.equal(registries.registry("objectKinds").owner(GM_INFO_KIND), "gminfo");
    assert.equal(registries.registry("objectKinds").has(GM_INFO_NAME), false, "a bare kind is the core's");
    assert.deepEqual([kind.layer, kind.snaps({}), kind.carried], ["objects", false, null]);
    const pin = { kind: GM_INFO_KIND, data: {} };
    assert.deepEqual([kind.minSize(pin), kind.maxSize(pin), kind.fixedSize(pin)], [32, 32, true]);
    // The container is the plugin's layer on the table, named after the plugin, not a kind.
    assert.deepEqual([kind.gmOnly, kind.readOnlyClick, kind.noInspector, kind.container, kind.ownMenu], [true, true, true, "gminfo", true]);
    assert.equal(kind.frame(pin), false);
    assert.equal(typeof kind.offline.create, "function");
  } finally {
    await mounted.unmount();
  }
  assert.equal(registries.registry("objectKinds").has(GM_INFO_KIND), false);
});

test("attach builds its table parts and detach takes them down, also when the plugin stops", async () => {
  const table = fakeTable();
  table._attachKinds();
  const mounts = table.mounts;
  const owned = () => [
    ...["hud", "addMenu", "contextMenu"].flatMap((name) => mounts[name].ids().filter((id) => mounts[name].owner(id) === "gminfo").map((id) => `${name}:${id}`)),
    ...table.tools.list().filter((tool) => tool.owner === "gminfo").map((tool) => `tool:${tool.id}`),
  ];
  assert.deepEqual(owned(), []);
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    const parts = attached.get(table);
    assert.ok(parts, "attached on the table that was there before");
    assert.equal(table.containers.get("gminfo"), parts.gmInfos.layer);
    assert.equal(table.chrome.size, 1);
    assert.equal(table.accessFollowers.size, 1);
    assert.deepEqual(owned().sort(), [
      "addMenu:gminfo:gminfo", "contextMenu:gminfo:gminfo", "contextMenu:gminfo:gminfo-add", "contextMenu:gminfo:gminfo-convert", "hud:gminfo:gm-search", "tool:gminfo:gm-search", "tool:gminfo:gminfo-card",
    ]);
    assert.equal(mounts.hud.get("gminfo:gm-search").gate(/** @type {any} */ ({ seesHidden: false })), false, "the search is for who sees hidden things");
    const tools = table.tools.list().map((tool) => tool.id);
    assert.ok(tools.indexOf("gminfo:gm-search") < tools.indexOf("taps"), "Ctrl+K before the taps");
    assert.equal(tools.indexOf("gminfo:gminfo-card") + 1, tools.indexOf("select"), "the card's Escape right before select's");
    // Only who sees hidden things gets the search; the rest of the table follows the access.
    for (const seesHidden of [true, false]) {
      for (const follow of table.accessFollowers) follow(/** @type {any} */ ({ seesHidden, mayManage: seesHidden }));
      assert.equal(parts.search.enabled, seesHidden);
    }
  } finally {
    await mounted.unmount();
  }
  assert.equal(attached.has(table), false, "detached when the plugin stopped");
  assert.equal(table.containers.has("gminfo"), false);
  assert.deepEqual([table.chrome.size, table.accessFollowers.size], [0, 0]);
  assert.deepEqual(owned(), []);
  table._detachKinds();
});

test("the GM's pins become GM info when the plugin comes and fall back when it stops (§7.7)", async () => {
  const row = { id: "g1", kind: GM_INFO_KIND, data: { id: "g1", kind: GM_INFO_KIND, layer: "objects", x: 0, y: 0, width: 32, height: 32, hidden: true, name: "Secret", data: { text: "x" } } };
  const table = fakeTable({ store: fakeStore({ me: { is_gm: true } }) });
  table._attachKinds();
  table.store.upsert(row.data);
  assert.ok(table.store.get("g1") instanceof FallbackObject, "before the plugin: a fallback object");
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    const pin = table.store.get("g1");
    assert.equal(pin.constructor.name, "GmInfoObject");
    assert.deepEqual([pin.data.name, pin.data.data.text], ["Secret", "x"]);
  } finally {
    await mounted.unmount();
  }
  const fallen = table.store.get("g1");
  assert.ok(fallen instanceof FallbackObject, "the plugin stopped: a fallback object, not nothing");
  assert.equal(fallen.data.name, "Secret");
  table._detachKinds();
});

test("the card names the battlemap a GM info lies on, else the table", async () => {
  const { GmInfos } = await import("../GmInfos.js");
  const map = { id: "m", kind: "image", layer: "map", name: "Harbour", x: 0, y: 0, z: 1, width: 500, height: 500, rotation: 0, data: { grid: { enabled: true, size: 50 } } };
  const pin = (/** @type {number} */ x) => ({ data: { id: "g", kind: GM_INFO_KIND, x, y: 100, width: 40, height: 40 } });
  const where = (/** @type {any} */ object) => GmInfos.prototype.where.call(/** @type {any} */ ({ table: { store: { all: () => [{ data: map }] } } }), object);
  assert.equal(where(pin(100)), "Harbour");
  assert.notEqual(where(pin(900)), "Harbour");
});
