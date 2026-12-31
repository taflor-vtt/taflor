// A held press (TouchTaps.startLongPress) fires on the animation frame after its timer, so a
// pointer move that the browser delivers with that frame still cancels it (BS-1: under load the
// timer ran out before the move reached the page, and the GM's drag turned into a ping).
import assert from "node:assert/strict";
import test from "node:test";

await import("./dom.mjs");
const { TouchTaps } = await import("../../static/table/js/TouchTaps.js");

/** Timers and frames that run only when the test says so. */
function clock() {
  const timers = new Map();
  const frames = new Map();
  let next = 1;
  window.setTimeout = (fn) => {
    timers.set(next, fn);
    return next++;
  };
  window.clearTimeout = (id) => timers.delete(id);
  globalThis.requestAnimationFrame = (fn) => {
    frames.set(next, fn);
    return next++;
  };
  globalThis.cancelAnimationFrame = (id) => frames.delete(id);
  const run = (queue) => {
    const due = [...queue.values()];
    queue.clear();
    for (const fn of due) fn();
  };
  return { timers, frames, timeout: () => run(timers), frame: () => run(frames) };
}

/** A table with what a mouse press touches: the pings it made and the drags it abandoned. */
function table() {
  const pings = [];
  const abandoned = [];
  const ids = new Set(["a"]);
  return {
    pings,
    abandoned,
    overlay: { append() {} },
    camera: { rect: { left: 0, top: 0 }, screenToWorld: (x, y) => ({ x, y }) },
    store: { me: { user_id: 1 } },
    selection: { ids, set: (list) => ids.clear() || list.forEach((id) => ids.add(id)) },
    tableMenu: { menuAt: () => null },
    pressGuard: { forget() {} },
    transformer: { abandon: (pointerId) => abandoned.push(pointerId) },
    imageOverlays: { dropPress() {} },
    marquee: { drop() {} },
    ping: (point) => pings.push(point),
  };
}

const press = { pointerId: 1, pointerType: "mouse", clientX: 100, clientY: 100, shiftKey: false };
const move = (dx) => ({ pointerId: 1, clientX: 100 + dx, clientY: 100, shiftKey: false });

test("a move delivered with the frame after the timer still cancels the press", () => {
  const time = clock();
  const t = table();
  const taps = new TouchTaps(/** @type {any} */ (t));
  taps.startLongPress(/** @type {any} */ (press), null);
  // The timer is due, but the move made in time comes with the next frame.
  time.timeout();
  assert.equal(t.pings.length, 0);
  assert.equal(time.frames.size, 1);
  taps.longPressMove(/** @type {any} */ (move(10)));
  assert.equal(taps.press, null);
  assert.equal(time.frames.size, 0, "cancelling the press cancels its frame");
  time.frame();
  assert.deepEqual(t.pings, []);
  assert.deepEqual(t.abandoned, []);
  assert.equal(taps.pressFired, false);
});

test("a press held still pings on the frame after its timer", () => {
  const time = clock();
  const t = table();
  const taps = new TouchTaps(/** @type {any} */ (t));
  taps.startLongPress(/** @type {any} */ (press), null);
  time.timeout();
  // A move inside the tolerance keeps the press.
  taps.longPressMove(/** @type {any} */ (move(1)));
  time.frame();
  assert.deepEqual(t.pings, [{ x: 100, y: 100 }]);
  assert.deepEqual(t.abandoned, [1]);
  assert.equal(taps.pressFired, true);
});

test("a stale frame of an earlier press fires nothing", () => {
  const time = clock();
  const t = table();
  const taps = new TouchTaps(/** @type {any} */ (t));
  taps.startLongPress(/** @type {any} */ (press), null);
  time.timeout();
  const [stale] = time.frames.values();
  // A new press replaces the first one, whose frame callback may still run.
  taps.startLongPress(/** @type {any} */ (press), null);
  stale();
  assert.deepEqual(t.pings, []);
  assert.notEqual(taps.press, null);
});
