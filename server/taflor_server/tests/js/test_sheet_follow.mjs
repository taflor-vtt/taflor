// A sheet opened for a token follows that token on a real table (SPEC §7.14): Table hands the
// panel the token's object shape as the server confirmed it, so a change of its data outside
// data.ext reaches CharacterPanel.followToken, and its tokenData at attach time is that shape too.
import assert from "node:assert/strict";
import test from "node:test";

await import("./dom.mjs");
globalThis.window.requestAnimationFrame ??= () => 0;
const { Table } = await import("../../static/table/js/Table.js");

/** A store that emits its events and keeps the confirmed shapes, as ObjectStore does. */
function store() {
  const listeners = new Map();
  return {
    confirmed: new Map(),
    on: (event, fn) => listeners.set(event, [...(listeners.get(event) ?? []), fn]),
    emit: (event, object) => (listeners.get(event) ?? []).forEach((fn) => fn(object)),
  };
}

test("the panel follows a token by its confirmed object shape", () => {
  const followed = [];
  const panel = { followToken: (id, shape) => followed.push([id, shape]), refreshPage() {} };
  const self = { store: store() };
  Table.prototype._followPanelVitals.call(self, /** @type {any} */ (panel));
  const shape = { id: "t9", kind: "token", x: 0, y: 0, data: { health: { value: 3, max: 5 }, ext: {} }, source: { provider: "docs", kind: "actor", id: "a" } };
  self.store.confirmed.set("t9", shape);
  self.store.emit("changed", { id: "t9", kind: "token", data: shape });
  assert.deepEqual(followed, [["t9", shape]]);
  // What the panel's token signature reads: the data inside the shape.
  assert.deepEqual(followed[0][1].data.health, { value: 3, max: 5 });
});
