// The units of a battlemap's distance per cell (m, km, ft, mi): one table of factors, the same as
// the server's, and no place that takes an unknown unit for metres without saying so.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

await import("./dom.mjs");
Object.assign(globalThis.window, { setTimeout: (/** @type {() => void} */ callback, delay = 0) => setTimeout(callback, delay) });
const { distanceScale, formatDistance, measureDistance, pxPerMetre, readGrid, readGridDefaults, UNIT_METRES, UNITS } = await import("../../static/table/js/objects/grid.js");
const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");
const { PropLayer } = await import("../../static/table/js/PropLayer.js");
const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

const map = (grid) => ({
  id: "map", kind: "map", layer: "map", name: "", x: 0, y: 0, z: 0, width: 1000, height: 1000, rotation: 0, hidden: false, locked: false, controlled_by: [],
  data: { grid: { enabled: true, size: 50, amount: 1, ...grid } },
});

test("the factors are the server's", () => {
  const [, body] = read("../../protocol.py").match(/^GRID_UNITS = \{(.*)\}$/m);
  const server = Object.fromEntries([...body.matchAll(/"(\w+)": ([\d.]+)/g)].map(([, unit, metres]) => [unit, Number(metres)]));
  assert.deepEqual(server, { ...UNIT_METRES });
  assert.deepEqual(Object.keys(server), UNITS, "and in the same order");
});

test("every unit is read, measured and has a label", () => {
  const labels = read("../../static/table/js/i18n.js");
  for (const unit of UNITS) {
    assert.equal(readGrid({ grid: { unit } }).unit, unit);
    assert.equal(readGridDefaults({ unit, amount: 1000 }).unit, unit);
    assert.match(labels, new RegExp(`"unit\\.${unit}": "`));
    const objects = [map({ unit, amount: 5 })];
    assert.deepEqual(distanceScale(objects, { x: 10, y: 10 }), { perPixel: 0.1, unit });
    const { value } = measureDistance(objects, { x: 0, y: 0 }, { x: 250, y: 0 });
    assert.equal(formatDistance(value, unit), `25 ${unit}`);
  }
  assert.equal(readGrid({ grid: { unit: "yd" } }).unit, "m");
});

test("sizes on the grid follow the unit", () => {
  const close = (actual, wanted) => assert.ok(Math.abs(actual / wanted - 1) < 1e-12, `${actual} is not ${wanted}`);
  for (const [unit, metres] of [["m", 1], ["km", 1000], ["ft", 0.3048], ["mi", 1609.344]]) {
    close(pxPerMetre({ size: 50, amount: 2, unit }), 25 / metres);
    const store = { all: () => [{ data: map({ unit, amount: 2 }) }] };
    close(PropLayer.prototype._gridScale.call(/** @type {any} */ ({ store }), 100, 100), 25 / metres);
  }
});

test("the offline table takes every unit, and a prop keeps the server's smallest size", async () => {
  for (const [unit, width] of [["m", 7500], ["km", 24], ["ft", 24606.3], ["mi", 24]]) {
    const sync = new OfflineSync({
      table: { id: 1 }, me: { user_id: 1, is_gm: true }, objects: [map({ unit, amount: 0.01 })],
      props: [{ identifier: "chest", name: "Chest", size: 1.5 }],
    });
    const errors = [];
    sync.on("message", (message) => message.type === "error" && errors.push(message));
    const id = await sync.create("prop", { x: 500, y: 500, data: { prop: "chest" } });
    const { width: w, height, x } = sync.objects.get(id);
    assert.deepEqual([w, height], [width, width], unit);
    assert.ok(Number.isFinite(x));
    await sync.updateTable({ settings: { grid_defaults: { unit, amount: 1000 } } });
    await new Promise((resolve) => setTimeout(resolve, 5));
    assert.deepEqual(errors, []);
    assert.equal(sync.table.settings.grid_defaults.unit, unit);
  }
});
