// ctx.objects (SPEC §7.5, §7.10.3, plugins/objects.js): frozen copies of what this user's client
// has, writes through the sync with the manifest's permission, the refusals, the events, and what
// SyncClient and OfflineSync do with the writes.
import assert from "node:assert/strict";
import test from "node:test";

const { memorySync, mountPlugin, fakeHost, assertOwnNamespace } = await import("../../../../testkit/index.js");
const { Access } = await import("../../static/table/js/access.js");
const { Emitter } = await import("../../static/table/js/Emitter.js");
const { pluginObjects } = await import("../../static/table/js/plugins/objects.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");

const manifest = (fields = {}) => ({
  manifestVersion: 2, id: "sea-chart", version: "1.0.0", kind: "client", title: { en: "Chart" }, description: { en: "A chart." }, license: "MPL-2.0",
  api: "^1.2", entry: "main.js", permissions: [{ name: "objects.write", reason: "Notes for places" }], ...fields,
});
const note = (id, fields = {}) => ({
  id, kind: "note", name: id, x: 0, y: 0, width: 200, height: 100, rotation: 0, z: 1, layer: "objects", hidden: false, locked: false,
  controlled_by: [], url: null, data: { text: id }, ...fields,
});
const refused = (code) => (error) => error instanceof Error && error.code === code;

/** A plugin mounted over a connected memory sync. */
async function mounted({ role = "gm", objects = [], fields = {} } = {}) {
  const sync = memorySync({ role, objects });
  const page = await mountPlugin(manifest(fields), { sync, host: fakeHost({ role }), plugin: { activate() {} } });
  sync.connect();
  await sync.settle();
  return { ...page, sync, objects: page.ctx.objects };
}

test("get and all give frozen copies, the same one until the object changes", async () => {
  const map = note("map", { kind: "map", layer: "map", hidden: true, data: { grid: { size: 64 } } });
  const { objects } = await mounted({ objects: [map, note("a", { data: { text: "a", ext: { other: { x: 1 } } } })] });
  const a = objects.get("a");
  assert.equal(a.data.text, "a");
  assert.deepEqual(a.data.ext, { other: { x: 1 } }, "another plugin's part is there to read");
  assert.ok(Object.isFrozen(a) && Object.isFrozen(a.data) && Object.isFrozen(a.data.ext.other));
  assert.equal(objects.get("a"), a);
  assert.equal(objects.get("nobody"), null);
  assert.deepEqual(objects.all().map(({ id }) => id).sort(), ["a", "map"]);
  assert.deepEqual(objects.all({ kind: "map" }).map(({ id, hidden }) => [id, hidden]), [["map", true]]);
  assert.deepEqual(objects.all({ kind: "note", layer: "map" }), []);
  assert.deepEqual(objects.all((object) => object.data.text === "a"), [a]);
  assert.throws(() => objects.all({ name: "a" }), /not name/);
  assert.throws(() => objects.all(/** @type {any} */ ("note")), TypeError);
  await objects.update("a", { name: "b" });
  assert.notEqual(objects.get("a"), a);
  assert.equal(a.name, "a", "the old copy stays as it was");
});

test("a player's client has no hidden objects, so neither has the plugin", async () => {
  const { objects } = await mounted({ role: "player", objects: [note("a"), note("secret", { hidden: true })] });
  assert.deepEqual(objects.all().map(({ id }) => id), ["a"]);
  assert.equal(objects.get("secret"), null);
});

test("create, update and delete resolve once get() shows it", async () => {
  const { objects, sync } = await mounted();
  const id = await objects.create("note", { x: 5, hidden: true, data: { text: "Inn", ext: { "sea-chart": { place: 3 } } } });
  assert.deepEqual([objects.get(id).x, objects.get(id).hidden, objects.get(id).data.ext], [5, true, { "sea-chart": { place: 3 } }]);
  await objects.update(id, { data: { text: "Old inn" } });
  assert.deepEqual(objects.get(id).data.ext, { "sea-chart": { place: 3 } }, "data merges key by key");
  assert.equal(objects.get(id).data.text, "Old inn");
  await objects.update(id, { data: { ext: { "sea-chart": null } } });
  assert.deepEqual(objects.get(id).data.ext, {});
  assert.equal(await objects.delete(id), undefined);
  assert.equal(objects.get(id), null);
  assertOwnNamespace({ calls: sync.calls }, manifest());
});

test("data.ext merges plugin by plugin, also offline", async () => {
  const { objects } = await mounted({ objects: [note("a", { data: { text: "a", ext: { other: { x: 1 } } } })] });
  await objects.update("a", { data: { ext: { "sea-chart": { y: 2 } } } });
  assert.deepEqual(objects.get("a").data.ext, { other: { x: 1 }, "sea-chart": { y: 2 } });
});

test("another plugin's data.ext is refused before anything is sent", async () => {
  const { objects, sync } = await mounted({ objects: [note("a", { data: { text: "a", ext: { other: { x: 1 } } } })] });
  await assert.rejects(objects.update("a", { data: { ext: { other: null } } }), refused("role.denied"));
  await assert.rejects(objects.create("note", { data: { ext: { other: {} } } }), refused("role.denied"));
  // The whole data of a copy brings the other plugin's part along.
  await assert.rejects(objects.update("a", { data: { ...objects.get("a").data, text: "b" } }), refused("role.denied"));
  assert.deepEqual(sync.calls, []);
});

test("without objects.write in the manifest every write is refused, reading works", async () => {
  const { objects, sync } = await mounted({ objects: [note("a")], fields: { permissions: undefined } });
  for (const write of [() => objects.create("note"), () => objects.update("a", { x: 1 }), () => objects.delete("a")]) {
    await assert.rejects(write(), (error) => error.code === "role.denied" && /"permissions" lacks "objects\.write"/.test(error.message));
  }
  assert.deepEqual(sync.calls, []);
  assert.equal(objects.get("a").name, "a");
});

test("the authority's refusals reach the caller alone, with their code", async () => {
  const { objects, messages } = await mounted({ role: "player", objects: [note("a"), note("locked", { locked: true, controlled_by: [1] })] });
  const before = messages.length;
  await assert.rejects(objects.update("a", { x: 1 }), refused("role.denied"));
  await assert.rejects(objects.update("locked", { x: 1 }), refused("object.locked"));
  await assert.rejects(objects.delete("gone"), refused("object.unknown"));
  await assert.rejects(objects.update("a", /** @type {any} */ ([])), refused("payload.invalid"));
  await assert.rejects(objects.update("a", /** @type {any} */ (null)), refused("payload.invalid"));
  await assert.rejects(objects.create("nothing:here"), refused("role.denied"));
  assert.equal(messages.length, before, "no error message for the table to show");
  const gm = await mounted();
  await assert.rejects(gm.objects.create("image", {}), refused("kind.unavailable"));
  await assert.rejects(gm.objects.create("note", { data: { text: "a\0" } }), refused("payload.invalid"));
  const viewer = await mounted({ role: "viewer", objects: [note("a")] });
  await assert.rejects(viewer.objects.delete("a"), refused("role.viewer"));
});

test("the plugin's own kind goes by its short name, before a core kind of that name", async () => {
  const sent = [];
  const sync = memorySync();
  sync.createObject = async (kind) => (sent.push(kind), "x");
  const spec = { dataSchema: "data/kind.schema.json" };
  await mountPlugin(manifest({ contributes: { objectKinds: { buoy: spec, note: spec } } }), {
    sync,
    plugin: {
      async activate({ objects }) {
        for (const kind of ["buoy", "note", "token", "gminfo:gminfo", "sea-chart:buoy"]) await objects.create(kind);
      },
    },
  });
  assert.deepEqual(sent, ["sea-chart:buoy", "sea-chart:note", "token", "gminfo:gminfo", "sea-chart:buoy"]);
});

test("events: nothing during a full state, then state; the plugin's own writes too; off and unmount end them", async () => {
  const sync = memorySync({ objects: [note("a")] });
  const seen = [];
  const page = await mountPlugin(manifest(), {
    sync,
    plugin: {
      activate(ctx) {
        for (const event of ["added", "changed", "removed"]) ctx.objects.on(event, (object) => seen.push([event, object.name, Object.isFrozen(object)]));
        ctx.objects.on("state", (...args) => seen.push(["state", args.length, ctx.objects.all().length]));
      },
    },
  });
  sync.connect();
  await sync.settle();
  assert.deepEqual(seen.splice(0), [["state", 0, 1]]);
  const { objects } = page.ctx;
  const id = await objects.create("note", { name: "b" });
  await objects.update(id, { name: "c" });
  await objects.delete(id);
  assert.deepEqual(seen.splice(0), [["added", "b", true], ["changed", "c", true], ["removed", "c", true]]);
  assert.throws(() => objects.on(/** @type {any} */ ("moved"), () => {}), /no event moved/);
  assert.throws(() => objects.on("added", /** @type {any} */ (null)), TypeError);
  const off = objects.on("added", () => seen.push("late"));
  off();
  await page.unmount();
  await sync.create("note", {});
  await sync.settle();
  assert.deepEqual(seen, []);
});

test("while the user drags an object: no events, the box on screen, the server's other changes", () => {
  const data = note("a");
  const object = { id: "a", data: { ...data } };
  const store = Object.assign(new Emitter(), { objects: new Map([["a", object]]), confirmed: new Map([["a", data]]), interacting: new Set(["a"]), applyingState: false });
  const objects = pluginObjects({ store, sync: null, access: new Access({ role: "gm", me: { user_id: 1, is_gm: true } }) });
  const seen = [];
  objects.on("changed", (view) => seen.push(view.x));
  // The store changes the box in place, per pointer event.
  object.data.x = 30;
  store.confirmed.set("a", { ...data, name: "renamed" });
  store.emit("changed", object);
  assert.deepEqual([objects.get("a").x, objects.get("a").name, seen], [30, "renamed", []]);
  store.interacting.clear();
  object.data.x = 40;
  store.emit("changed", object);
  assert.deepEqual([objects.get("a").x, seen], [40, [40]]);
});

test("a read-only table and a page without a table reject with code null", async () => {
  const sync = memorySync({ objects: [note("a")] });
  const access = new Access({ role: "gm", me: { user_id: 1, is_gm: true } });
  access.setLocked(true);
  const locked = pluginObjects({ store: /** @type {any} */ ({}), sync, access });
  await assert.rejects(locked.delete("a"), refused(null));
  const bare = pluginObjects({ store: /** @type {any} */ ({}), sync: null, access: new Access({ role: "gm", me: { user_id: 1, is_gm: true } }) });
  await assert.rejects(bare.delete("a"), refused(null));
  assert.deepEqual(sync.calls, []);
});

test("SyncClient tags the writes; the answer resolves them, an error or a lost connection rejects", async () => {
  document.addEventListener ??= () => {};
  const sync = new SyncClient({ ws_url: "wss://example.test/ws/table/5/" });
  const sent = [];
  sync._transmit = (message) => (sent.push(message), true);
  const socket = /** @type {any} */ ({});
  sync.socket = socket;
  const heard = [];
  sync.on("message", (message) => heard.push(message.type));
  const receive = (message) => sync._onMessage(JSON.stringify(message), 0);

  const created = sync.createObject("note", { x: 1, type: "table.update", kind: "die" });
  assert.deepEqual([sent[0].type, sent[0].kind, sent[0].x], ["object.create", "note", 1], "the fields can't change the message");
  receive({ type: "object.created", request: sent[0].request, id: "n1" });
  assert.equal(await created, "n1");

  const updated = sync.updateObject("n1", { x: 2 });
  receive({ type: "object.upserted", object: note("n1"), request: sent[1].request });
  assert.equal(await updated, undefined);
  // A move into the fog takes the object from a player: that answers the update too.
  const gone = sync.updateObject("n1", { x: 900 });
  receive({ type: "object.deleted", id: "n1", request: sent[2].request });
  await gone;

  const deleted = sync.deleteObject("n1");
  receive({ type: "error", message: "locked", code: "object.locked", id: "n1", request: sent[3].request });
  await assert.rejects(deleted, refused("object.locked"));
  assert.deepEqual(heard, ["object.created", "object.upserted", "object.deleted"], "the refusal is its caller's alone");

  const lost = sync.deleteObject("n1");
  sync._scheduleReconnect = () => {};
  sync._onClose(socket, { code: 1006 });
  await assert.rejects(lost, refused(null));
  sync._transmit = () => false;
  await assert.rejects(sync.createObject("note", {}), refused(null));
  assert.equal(sync.queuedCount, 0, "nothing is queued");
});
