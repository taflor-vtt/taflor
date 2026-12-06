// The table converts a large selection (`Table.convertObjects`, the core's `object.convert`) in
// batches of the server's size, one after the other, and stops at a refused one.
import assert from "node:assert/strict";
import test from "node:test";

test("a selection of more than MAX_CONVERT converts in batches, and stops at a refused one", async () => {
  const { fakeStore, fakeTable } = await import("./fakes.mjs");
  // The server's convert.MAX_CONVERT (Table's own copy).
  const MAX_CONVERT = 50;
  const ids = Array.from({ length: 120 }, (_, index) => `n${index}`);
  const objects = ids.map((id) => ({ id, kind: "gminfo:gminfo", data: { id, kind: "gminfo:gminfo", data: {} } }));
  for (const [refusedBatch, converted] of [[null, 120], [1, 50]]) {
    const batches = [];
    const sync = { convert: async (batch) => { batches.push(batch.length); return batches.length - 1 === refusedBatch ? [] : batch; } };
    const notices = [];
    const table = fakeTable({ store: fakeStore({ me: { is_gm: true }, objects }), sync, hud: { notify: (text) => notices.push(text) } });
    const done = await table.convertObjects(ids, "note");
    assert.deepEqual(batches, refusedBatch === null ? [MAX_CONVERT, MAX_CONVERT, 20] : [MAX_CONVERT, MAX_CONVERT]);
    assert.equal(table.selection.size, converted);
    // What was converted goes back to the kind's plugin, which tells the GM (`gminfo`).
    assert.equal(done.length, converted);
    assert.equal(notices.length, 0);
  }
});
