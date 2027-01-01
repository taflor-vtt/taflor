// data.ext on the offline table (SPEC §5.3): every kind takes a plugin's part on create and update,
// like the server (tests/test_ext_every_kind.py), and later changes and conversions keep it.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });
await (await import("./bundled.mjs")).startBundled("dice", "gminfo", "markers", "measure", "media", "paths");
const { registries } = await import("../../static/table/js/plugins/registry.js");
const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");

const nodes = [{ x: 0, y: 0 }, { x: 100, y: 50 }];
/** A new one's data and a later change of the kind's own; null: the kind comes from an upload. */
const KINDS = {
  image: [null, { imageFrame: "none" }],
  map: [null, { grid: { enabled: true, size: 50 } }],
  "media:audio": [null, { playback: { loop: true } }],
  "media:video": [null, { playback: { loop: true } }],
  token: [{}, { shape: "square" }],
  note: [{ text: "a" }, { text: "b" }],
  prop: [{ prop: "crate" }, { light: false }],
  "measure:measure": [{ shape: "line" }, { shape: "cone" }],
  "paths:path": [{ nodes }, { closed: true }],
  "markers:marker": [{}, { group: "effect" }],
  "gminfo:gminfo": [{ text: "a" }, { text: "b" }],
  "dice:die": [{ sides: 20 }, { sides: 6 }],
};
const EXT = { "sea-chart": { place: 3 }, other: { c: [1] } };
const source = { provider: "test", kind: "character", id: "7", name: "Zora", owner_user_id: null, image_url: null };

function offline() {
  const sync = new OfflineSync({
    table: { id: 1 }, me: { user_id: 1, is_gm: true },
    props: [{ identifier: "crate", name: "Crate", size: 1 }], sources: [source],
  });
  const errors = [];
  sync.on("message", (message) => message.type === "error" && errors.push(message));
  return { sync, errors, data: (id) => sync.objects.get(id).data };
}

async function make({ sync }, kind, ext, props = {}) {
  const [data] = KINDS[kind];
  if (data) return sync.create(kind, { x: 0, y: 0, width: 100, height: 100, ...props, data: { ...data, ext } });
  sync.objects.set(kind, { id: kind, kind, name: "", layer: kind === "map" ? "map" : "objects", x: 0, y: 0, width: 100, height: 100, rotation: 0, z: 1, controlled_by: [], data: {} });
  sync.update(kind, { data: { ext } });
  return kind;
}

test("every registered kind is in this test", () => {
  const ids = registries.registry("objectKinds").ids();
  assert.deepEqual([...ids].sort(), Object.keys(KINDS).sort());
});

for (const kind of Object.keys(KINDS)) {
  test(`${kind} keeps data.ext`, async () => {
    const table = offline();
    const id = await make(table, kind, { ...EXT, gone: null });
    assert.deepEqual(table.errors, []);
    assert.deepEqual(table.data(id).ext, EXT);
    table.sync.update(id, { data: KINDS[kind][1] });
    table.sync.update(id, { x: 20 });
    assert.deepEqual(table.data(id).ext, EXT);
    table.sync.update(id, { data: { ext: { "sea-chart": { b: 1 }, other: null } } });
    assert.deepEqual(table.data(id).ext, { "sea-chart": { b: 1 } });
    const [copy] = await table.sync.duplicate([id], 0, 0);
    assert.deepEqual(table.data(copy).ext, { "sea-chart": { b: 1 } });
    assert.deepEqual(table.errors, []);
    table.sync.update(id, { data: { ext: { "Not An Id": 1 } } });
    await new Promise((resolve) => setTimeout(resolve, 5));
    assert.equal(table.errors.length, 1);
  });
}

test("a token of a source, a die's value and conversions keep it", async () => {
  const table = offline();
  const token = await make(table, "token", EXT, { source: { provider: "test", kind: "character", id: "7" } });
  assert.deepEqual(table.data(token).ext, EXT);
  const die = await make(table, "dice:die", EXT);
  table.sync.die(die, "set", 3);
  assert.deepEqual(table.data(die).ext, EXT);
  const note = await make(table, "note", EXT);
  await table.sync.convert([note], "gminfo:gminfo");
  assert.deepEqual(table.data(note), { text: "a", icon: "info", section: false, ext: EXT });
  await table.sync.convert([note], "note");
  assert.deepEqual(table.data(note), { text: "a", ext: EXT });
  assert.deepEqual(table.errors, []);
});
