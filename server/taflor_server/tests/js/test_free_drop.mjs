// Where the token picker's click places a token (grid.js freeDrop): the cell under the point,
// or the nearest cell no token takes, so tokens placed one after the other don't stack (S060).
// A drop still goes where it is dropped.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.HTMLElement ??= Element;
const { freeDrop, snapDrop } = await import("../../static/table/js/objects/grid.js");
const { TokenPicker } = await import("../../static/table/js/TokenPicker.js");

/** A snapping battlemap at x/y with cells of `size`. */
const map = (x = 0, y = 0, size = 64, rotation = 0) => ({
  id: "map", kind: "image", layer: "map", x, y, width: 1280, height: 1280, rotation, z: 0,
  data: { grid: { enabled: true, size, snap: true } },
});
/** A token whose centre is cx/cy. */
const token = (cx, cy, size = 64) => ({
  id: `t${cx},${cy}`, kind: "token", layer: "tokens", x: cx - size / 2, y: cy - size / 2, width: size, height: size, rotation: 0, z: 1, data: {},
});

test("a free cell under the point is the one snapDrop gives", () => {
  const objects = [map()];
  assert.deepEqual(freeDrop(objects, { x: 100, y: 100 }), snapDrop(objects, { x: 100, y: 100 }));
  assert.deepEqual(freeDrop(objects, { x: 100, y: 100 }), { x: 96, y: 96 });
});

test("a taken cell gives the nearest free cell of that grid", () => {
  // The S060 map: grid lines at -480 + 64n and -358.4 + 64n.
  const objects = [map(-480, -358.4), token(0, -6.4)];
  const first = snapDrop(objects, { x: -30, y: -30 });
  assert.deepEqual({ x: Math.round(first.x * 100) / 100, y: Math.round(first.y * 100) / 100 }, { x: 0, y: -6.4 });
  const spot = freeDrop(objects, { x: -30, y: -30 });
  assert.notDeepEqual(spot, first);
  // One cell away, on the grid.
  assert.equal(Math.hypot(spot.x - first.x, spot.y - first.y), 64);
  for (const [value, line] of [[spot.x, -480], [spot.y, -358.4]]) {
    const off = (((value - 32 - line) % 64) + 64) % 64;
    assert.ok(Math.min(off, 64 - off) < 1e-6, `${value} is off the grid`);
  }
  // Placed one after the other, three tokens take three cells.
  const placed = [...objects];
  const centres = [];
  for (let index = 0; index < 3; index++) {
    const at = freeDrop(placed, { x: -30, y: -30 });
    centres.push(`${at.x},${at.y}`);
    placed.push(token(at.x, at.y));
  }
  assert.equal(new Set([...centres, "0,-6.4"]).size, 4);
});

test("a token off the grid takes the cell its centre lies in", () => {
  const objects = [map(), token(110, 90)];
  assert.notDeepEqual(freeDrop(objects, { x: 100, y: 100 }), { x: 96, y: 96 });
});

test("the cells of a rotated map are followed", () => {
  const objects = [map(0, 0, 64, 90)];
  const first = freeDrop(objects, { x: 640, y: 640 });
  const next = freeDrop([...objects, token(first.x, first.y)], { x: 640, y: 640 });
  assert.equal(Math.round(Math.hypot(next.x - first.x, next.y - first.y)), 64);
});

test("without a snapping battlemap, one token side (100) apart around the point", () => {
  assert.deepEqual(freeDrop([], { x: 5, y: 7 }), { x: 5, y: 7 });
  const spot = freeDrop([token(5, 7, 100)], { x: 5, y: 7 });
  assert.equal(Math.hypot(spot.x - 5, spot.y - 7), 100);
});

test("the picker's click asks freeDrop, a drop snapDrop", async () => {
  const created = [];
  const sources = [{ provider: "p", kind: "character", id: "7", name: "Hound" }];
  const tokens = { list: async () => ({ kinds: [], sources }), portrait: async () => null };
  const viewport = new Element("div");
  const picker = new TokenPicker({
    root: new Element("div"),
    viewport,
    camera: { center: () => ({ x: 10.4, y: 20.6 }), screenToWorld: () => ({ x: 300, y: 400 }) },
    sync: { create: (kind, values) => created.push([kind, values]) },
    tokens,
    onError: (message) => assert.fail(message),
    snapDrop: (at) => ({ x: at.x + 1, y: at.y + 1 }),
    freeDrop: (at) => ({ x: at.x + 1000, y: at.y }),
  });
  await picker.load();
  const [item] = picker.list.querySelectorAll(".table-token-picker__item");
  item.click();
  for (const listener of viewport.listeners.drop) {
    listener({
      preventDefault() {},
      clientX: 0,
      clientY: 0,
      dataTransfer: { types: ["application/x-taflor-token-source"], getData: () => JSON.stringify(sources[0]) },
    });
  }
  const source = { provider: "p", kind: "character", id: "7" };
  assert.deepEqual(created, [
    ["token", { x: 1010, y: 21, source }],
    ["token", { x: 301, y: 401, source }],
  ]);
});
