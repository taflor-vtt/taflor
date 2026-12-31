// ctx.table (SPEC §7.5, plugins/tableExt.js): the table's id and name and what the plugin keeps on
// it, over the page's store and sync. When `change` runs, who may write, what a refusal looks
// like, and what SyncClient and OfflineSync do with `table.ext`.
import assert from "node:assert/strict";
import test from "node:test";

const { memorySync, mountPlugin, fakeHost, assertOwnNamespace } = await import("../../../../testkit/index.js");
const { Access } = await import("../../static/table/js/access.js");
const { ObjectStore } = await import("../../static/table/js/ObjectStore.js");
const { pluginTable, sameJson } = await import("../../static/table/js/plugins/tableExt.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");

const manifest = (id = "sea-chart") => ({
  manifestVersion: 2, id, version: "1.0.0", kind: "client", title: { en: "Chart" }, description: { en: "A chart." }, license: "MPL-2.0",
  api: "^1.2", entry: "main.js",
});
const TABLE = { id: 7, name: "Ruins", settings: {}, ext: {} };
const state = (table, me = { user_id: 1, is_gm: true, role: "gm" }) => ({ type: "state", me, table, objects: [] });
const refused = (code) => (error) => error instanceof Error && error.code === code;

/** The page's store with a `ctx.table` view over it; `sent` are the writes that reached the sync. */
function page({ role = "gm" } = {}) {
  const access = new Access({ role, me: { user_id: 1, is_gm: role === "gm" } });
  const store = new ObjectStore(access);
  const sent = [];
  const table = pluginTable({ store, access, sync: { setTableExt: async (...args) => void sent.push(args) } });
  let changes = 0;
  table.on("sea-chart", () => { changes += 1; });
  const take = () => { const count = changes; changes = 0; return count; };
  return { access, store, table, sent, take };
}

test("before the first state the table is unknown; then info and the own value, frozen, and one change", () => {
  const { store, table, take } = page();
  assert.deepEqual([table.info(), table.ext("sea-chart"), take()], [null, null, 0]);
  const kept = { hour: 6, layers: { roads: true } };
  store.apply(state({ ...TABLE, ext: { "sea-chart": kept, other: { secret: 1 } } }));
  assert.equal(take(), 1);
  assert.deepEqual(table.info(), { id: 7, name: "Ruins" });
  const value = table.ext("sea-chart");
  assert.deepEqual(value, kept);
  assert.ok(Object.isFrozen(value) && Object.isFrozen(value.layers) && Object.isFrozen(table.info()));
  assert.notEqual(value.layers, kept.layers, "a copy");
  assert.equal(table.ext("constructor"), null, "a plugin id is no property of Object");
});

test("change: another value, a new name and a reconnect that brings one; nothing else", () => {
  const { store, table, take } = page();
  store.apply(state({ ...TABLE, ext: { "sea-chart": { hour: 6, wind: "n" } } }));
  take();
  const value = table.ext("sea-chart");
  const updated = (fields) => store.apply({ type: "table.updated", table: { ...TABLE, ext: { "sea-chart": { hour: 6, wind: "n" } }, ...fields } });

  updated({ settings: { background_color: "#102030" } });
  updated({ ext: { "sea-chart": { hour: 6, wind: "n" }, other: { a: 1 } } });
  // A reconnect with the same value, its keys in the database's order.
  store.apply(state({ ...TABLE, ext: { "sea-chart": { wind: "n", hour: 6 } } }));
  assert.equal(take(), 0);
  assert.equal(table.ext("sea-chart"), value, "the same copy while nothing changed");

  updated({ ext: { "sea-chart": { hour: 7, wind: "n" } } });
  assert.deepEqual([take(), table.ext("sea-chart").hour], [1, 7]);
  store.apply(state({ ...TABLE, ext: { "sea-chart": { hour: 8, wind: "n" } } }));
  assert.deepEqual([take(), table.ext("sea-chart").hour], [1, 8]);
  updated({ ext: {} });
  assert.deepEqual([take(), table.ext("sea-chart")], [1, null]);
  updated({ ext: {}, name: "Crypt" });
  assert.deepEqual([take(), table.info().name], [1, "Crypt"]);
});

test("a change handler sees the access of the same state", () => {
  const { access, store, table } = page({ role: "player" });
  const seen = [];
  table.on("sea-chart", () => seen.push(access.may("token", "move")));
  const settings = { player_permissions: { token: { move: false } } };
  store.apply(state({ ...TABLE, settings, ext: { "sea-chart": {} } }, { user_id: 1, is_gm: false, role: "player" }));
  assert.deepEqual(seen, [false]);
});

test("setExt: only a GM's goes out, as JSON, and never what isn't an object", async () => {
  for (const role of ["player", "viewer"]) {
    const { table, sent } = page({ role });
    await assert.rejects(table.setExt("sea-chart", { hour: 1 }), refused("role.denied"));
    assert.deepEqual(sent, []);
  }
  const { access, table, sent } = page();
  await table.setExt("sea-chart", { hour: 1, gone: undefined });
  await table.setExt("sea-chart", null);
  assert.deepEqual(sent, [["sea-chart", { hour: 1 }], ["sea-chart", null]]);
  const round = {};
  round.self = round;
  // undefined would arrive as "no value", which removes it.
  for (const value of [undefined, 3, "six", [1], () => {}, round, { big: 1n }]) await assert.rejects(table.setExt("sea-chart", value), refused("payload.invalid"));
  access.setLocked(true);
  assert.equal(access.readOnly, true);
  await assert.rejects(table.setExt("sea-chart", {}), refused(null));
  assert.equal(sent.length, 2);
});

test("a plugin on the kit's table writes, reads and removes its own value, and hears its own change", async () => {
  const sync = memorySync({ table: { name: "Ruins", ext: { other: { a: 1 } } } });
  const heard = [];
  const mounted = await mountPlugin(manifest(), {
    sync,
    plugin: { activate(ctx) { ctx.table.on("change", () => heard.push(ctx.table.ext())); } },
  });
  const { table } = mounted.ctx;
  assert.ok(Object.isFrozen(table));
  assert.deepEqual([table.info, table.ext()], [null, null], "activate runs before the state");
  sync.connect();
  await sync.settle();
  assert.deepEqual([table.info.name, table.ext(), heard], ["Ruins", null, [null]]);
  await table.setExt({ hour: 6 });
  assert.deepEqual([table.ext(), heard.at(-1)], [{ hour: 6 }, { hour: 6 }], "there once the promise resolves");
  assert.deepEqual(sync.table.ext, { other: { a: 1 }, "sea-chart": { hour: 6 } });
  await table.setExt({ layers: ["roads"] });
  assert.deepEqual(table.ext(), { layers: ["roads"] }, "replaced whole");
  // Another GM's change.
  mounted.emit({ type: "table.updated", table: { ...sync.table, ext: { "sea-chart": { hour: 9 } } } });
  assert.deepEqual(table.ext(), { hour: 9 });
  await table.setExt(null);
  assert.deepEqual([table.ext(), sync.table.ext], [null, { other: { a: 1 } }]);
  assert.equal(heard.length, 5);
  assertOwnNamespace(mounted.sync, manifest());
  assert.throws(() => assertOwnNamespace({ calls: [["setTableExt", "other", {}]] }, manifest()), /table\.ext\.other is another plugin's/);
  assert.throws(() => table.on("changed", () => {}), /no event/);
  assert.throws(() => table.on("change"), /takes a function/);
  await mounted.unmount();
  mounted.emit({ type: "table.updated", table: { ...sync.table, ext: { "sea-chart": { hour: 1 } } } });
  assert.equal(heard.length, 5);
  assert.throws(() => table.setExt({}), /was stopped/);
});

test("a handler that throws counts against the plugin as a hook", async () => {
  const mounted = await mountPlugin(manifest(), { plugin: { activate(ctx) { ctx.table.on("change", () => { throw new Error("no map"); }); } } });
  mounted.sync.connect();
  await mounted.sync.settle();
  assert.deepEqual(mounted.reports.map(({ where, message }) => [where, message]), [["hook", "Error: no map"]]);
});

test("a player's plugin is refused before anything is sent", async () => {
  const host = fakeHost({ role: "player" });
  const { ctx, sync } = await mountPlugin(manifest(), { host, plugin: { activate() {} } });
  await assert.rejects(ctx.table.setExt({}), refused("role.denied"));
  assert.deepEqual(sync.calls, []);
});

test("OfflineSync refuses like the server: the role, the plugin's id, the shape and the size", async () => {
  const gm = memorySync();
  await assert.rejects(memorySync({ role: "player" }).setTableExt("sea-chart", {}), refused("role.denied"));
  await assert.rejects(memorySync({ role: "viewer" }).setTableExt("sea-chart", {}), refused("role.viewer"));
  await assert.rejects(gm.setTableExt("Sea Chart", {}), refused("payload.invalid"));
  await assert.rejects(gm.setTableExt("sea-chart", /** @type {any} */ ([])), refused("payload.invalid"));
  // {"x":"…"} is 8 bytes around the text; the server counts an umlaut as \u00fc, six bytes.
  await gm.setTableExt("sea-chart", { x: "y".repeat(65_536 - 8) });
  await assert.rejects(gm.setTableExt("sea-chart", { x: "y".repeat(65_536 - 7) }), refused("payload.too_large"));
  await assert.rejects(gm.setTableExt("sea-chart", { x: "ü".repeat(11_000) }), refused("payload.too_large"));
  // What the server's database can't store: a NUL character, half a surrogate pair.
  for (const value of [{ x: ["a\0b"] }, { x: "\ud83d" }, { "\0": 1 }]) await assert.rejects(gm.setTableExt("sea-chart", value), refused("payload.invalid"));
  assert.deepEqual(gm.messages.map(({ type }) => type), ["table.updated"], "a refusal is its caller's alone");
});

test("SyncClient sends table.ext with a request; the tagged answer resolves it, an error rejects it", async () => {
  document.addEventListener ??= () => {};
  const sync = new SyncClient({ ws_url: "wss://example.test/ws/table/5/" });
  const sent = [];
  sync._transmit = (message) => (sent.push(message), true);
  const heard = [];
  sync.on("message", (message) => heard.push(message.type));
  const receive = (message) => sync._onMessage(JSON.stringify(message), 0);

  const done = sync.setTableExt("sea-chart", { hour: 6 });
  const { request, ...message } = sent[0];
  assert.deepEqual(message, { type: "table.ext", plugin: "sea-chart", value: { hour: 6 } });
  let resolved = false;
  void done.then(() => { resolved = true; });
  receive({ type: "table.updated", table: TABLE });
  await new Promise(setImmediate);
  assert.equal(resolved, false, "someone else's change is no answer");
  receive({ type: "table.updated", table: TABLE, request });
  await done;
  assert.deepEqual(heard, ["table.updated", "table.updated"], "the store gets the answer too");

  const off = sync.setTableExt("sea-chart", {});
  receive({ type: "error", code: "plugin.disabled", message: "not enabled", request: sent[1].request });
  await assert.rejects(off, refused("plugin.disabled"));
  assert.equal(heard.length, 2, "the refusal is the caller's");
  sync._transmit = () => false;
  await assert.rejects(sync.setTableExt("sea-chart", {}), refused(null));
});

test("sameJson: values, not the order of keys", () => {
  assert.ok(sameJson({ a: [1, { b: null }], c: 2 }, { c: 2, a: [1, { b: null }] }));
  for (const [a, b] of [[{ a: 1 }, { b: 1 }], [{ a: 1 }, { a: 1, b: 1 }], [[1, 2], [2, 1]], [[], {}], [null, {}], [{ a: undefined }, { b: 1 }]]) assert.ok(!sameJson(a, b));
});
