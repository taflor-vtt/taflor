// Camera's fit (`fitView`): the whole table on a desktop as before, and on a phone a zoom that
// still shows what is on it, around the tokens (M3-14).
import assert from "node:assert/strict";
import test from "node:test";

const { COMPACT_MIN_FIT, fitView } = await import("../../static/table/js/Camera.js");

/** The world point in the viewport's middle, and the zoom, of a fit. */
const shown = (rect, view) => ({
  scale: Math.round(view.scale * 1000) / 1000,
  x: Math.round((rect.width / 2 - view.x) / view.scale),
  y: Math.round((rect.height / 2 - view.y) / view.scale),
});
const MAP = { x: 0, y: 0, width: 2048, height: 1536 };

test("a desktop fits everything with 80 px of margin, as before", () => {
  const rect = { width: 1600, height: 900 };
  assert.deepEqual(shown(rect, fitView(rect, MAP)), { scale: Math.round((740 / 1536) * 1000) / 1000, x: 1024, y: 768 });
  // The focus changes nothing there.
  assert.deepEqual(fitView(rect, MAP, { x: 100, y: 100 }), fitView(rect, MAP));
  // Up to 150 %.
  assert.equal(fitView(rect, { x: 0, y: 0, width: 100, height: 100 }).scale, 1.5);
});

test("a phone doesn't open a wide map at 18 %: it zooms to the floor, around the tokens", () => {
  const rect = { width: 390, height: 844 };
  assert.ok((390 - 160) / 2048 < 0.12, "the old fit");
  // Without tokens: the map's middle.
  assert.deepEqual(shown(rect, fitView(rect, MAP)), { scale: COMPACT_MIN_FIT, x: 1024, y: 768 });
  // Tokens at the left: the view goes there, but not past the map's edge.
  assert.deepEqual(shown(rect, fitView(rect, MAP, { x: 100, y: 700 })), { scale: COMPACT_MIN_FIT, x: 390, y: 768 });
  assert.deepEqual(shown(rect, fitView(rect, MAP, { x: 1200, y: 700 })), { scale: COMPACT_MIN_FIT, x: 1200, y: 768 });
});

test("on a phone a table that fits stays whole, and filling the screen is close enough", () => {
  const rect = { width: 390, height: 844 };
  // Small enough to fit above the floor: fitted with 16 px of margin.
  const small = { x: 0, y: 0, width: 500, height: 400 };
  assert.equal(fitView(rect, small).scale, (390 - 32) / 500);
  // A wide strip: filling the screen's height (81 %) is past the floor, so the floor.
  const strip = { x: 0, y: 0, width: 3000, height: 1000 };
  assert.equal(fitView(rect, strip).scale, COMPACT_MIN_FIT);
  // A huge table: the floor would zoom past filling the screen, so it stops there.
  const huge = { x: 0, y: 0, width: 8000, height: 6000 };
  assert.equal(Math.round(fitView(rect, huge).scale * 1000) / 1000, Math.round((812 / 6000) * 1000) / 1000);
  // A phone held sideways is a phone too: the map fills its width.
  assert.equal(fitView({ width: 844, height: 390 }, MAP).scale, (844 - 32) / 2048);
});
