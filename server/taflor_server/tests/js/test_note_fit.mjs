// Notes fit their text (PHX-2): a paper lower than its text grows until the whole text shows and
// keeps its top edge, one that fits keeps its height, and none ever shrinks; a resize below the
// text's height ends at it. A text label still takes its text's height around its centre. The
// table writes a fit where the user may change the note and shows it on this page only on a fresh
// state and for everyone else, and fits again when an upsert brings the stored height back. A
// note resizes freely (`freeResize`), Shift or not. The node DOM has no layout: each test gives
// the text element the sizes a browser would measure.
import assert from "node:assert/strict";
import test from "node:test";

await import("./dom.mjs");
// A note clears its paper colour from its style: the node DOM's style only sets properties.
const createElement = document.createElement;
document.createElement = (tag) => Object.assign(createElement(tag), { style: { setProperty() {}, removeProperty() {} } });
const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { createObject } = await import("../../static/table/js/objects/registry.js");
const { kindDef } = await import("../../static/table/js/objects/kind.js");

/** The padding and frame a paper puts around its text, in px (what `height - clientHeight` is). */
const PADDING = 28;

/**
 * A note whose text a browser lays out like this: `needs` px of text in a box `height` px high.
 * @param {{height?: number, needs?: number, style?: string, rotation?: number, id?: string}} [options]
 */
function note({ height = 200, needs = 100, style = "papers:sticky", rotation = 0, id = "n1" } = {}) {
  const object = createObject({
    id, kind: "note", x: 100, y: 50, width: 240, height, rotation, layer: "objects", hidden: false, locked: false, controlled_by: [],
    data: { text: "Some text", style },
  });
  object.kindDef = kindDef("note");
  const text = object.content.querySelector(".table-note__text");
  Object.defineProperties(text, {
    isConnected: { value: true },
    // A paper's text fills the paper; a label's is as high as its lines.
    offsetHeight: { get: () => (style === "label" ? needs : object.data.height - PADDING) },
    clientHeight: { get: () => object.data.height - PADDING },
    scrollHeight: { get: () => Math.max(needs, object.data.height - PADDING) },
  });
  return object;
}

test("a paper lower than its text grows until the whole text shows, keeping its top edge", () => {
  assert.deepEqual(note({ height: 120, needs: 300 }).textFit(), { x: 100, y: 50, height: 328 });
});

test("a paper higher than its text keeps its height, and a pixel apart counts as fitting", () => {
  assert.equal(note({ height: 400, needs: 100 }).textFit(), null);
  assert.equal(note({ height: 200, needs: 172 }).textFit(), null);
  assert.equal(note({ height: 200, needs: 173 }).textFit(), null);
  assert.deepEqual(note({ height: 200, needs: 174 }).textFit(), { x: 100, y: 50, height: 202 });
});

test("a turned paper keeps its top edge where it is on the table", () => {
  // Turned a quarter, the top edge is the box's right side: the box grows to the left of it.
  assert.deepEqual(note({ height: 100, needs: 172, rotation: 90 }).textFit(), { x: 50, y: 0, height: 200 });
  // Upside down, the top edge is at the bottom: the box grows upwards.
  assert.deepEqual(note({ height: 100, needs: 172, rotation: 180 }).textFit(), { x: 100, y: -50, height: 200 });
});

test("a resize below the text's height ends at the text's height, one above it stays", () => {
  const object = note({ height: 300, needs: 200 });
  for (const height of [60, 150, 226]) {
    object.data.height = height;
    assert.equal(kindDef("note").afterResize(object).height, 228, `resized to ${height}`);
  }
  object.data.height = 260;
  assert.equal(kindDef("note").afterResize(object), null);
});

test("a text label still takes the height of its text, around its centre", () => {
  assert.deepEqual(note({ style: "label", height: 100, needs: 40 }).textFit(), { y: 80, height: 40 });
  assert.equal(note({ style: "label", height: 41, needs: 40 }).textFit(), null);
});

test("no fit while the note is being edited or its text is not laid out", () => {
  const editing = note({ height: 100, needs: 300 });
  editing.editing = true;
  assert.equal(editing.textFit(), undefined);
  const away = createObject({ id: "n2", kind: "note", x: 0, y: 0, width: 240, height: 100, data: { text: "x" } });
  assert.equal(away.textFit(), undefined);
});

/**
 * A table with `objects`, for a GM or a player who may change nothing, whose frames run when
 * `frame()` is called. `sent` collects what it writes to the server.
 */
function table(objects, { gm = true } = {}) {
  const store = fakeStore({ me: { user_id: 1, is_gm: gm }, table: { id: 1 }, objects });
  const sent = [];
  const sync = { update: (id, patch) => sent.push([id, patch]) };
  const frames = [];
  globalThis.requestAnimationFrame = (run) => frames.push(run);
  const subject = fakeTable({ store, sync });
  const frame = () => frames.splice(0).forEach((run) => run());
  return { subject, store, sent, frame };
}

test("a paper's fit after a change is written where the user may change the note", () => {
  const paper = note({ height: 120, needs: 300 });
  const { subject, sent, frame } = table([paper]);
  subject._watchNote(paper);
  frame();
  assert.deepEqual(sent, [["n1", { x: 100, y: 50, height: 328 }]]);
  assert.equal(paper.data.height, 328);
  // The grown height is watched too: it fits now, and nothing more is written.
  subject._watchNote(paper);
  frame();
  assert.equal(sent.length, 1);
});

test("a fresh state and a page that may not change the note show the grown paper, written nowhere", () => {
  const fresh = note({ height: 120, needs: 300 });
  const gm = table([fresh]);
  gm.store.applyingState = true;
  gm.subject._watchNote(fresh);
  gm.store.applyingState = false;
  gm.frame();
  assert.deepEqual([gm.sent, fresh.data.height], [[], 328]);

  const shown = note({ height: 120, needs: 300 });
  const player = table([shown], { gm: false });
  player.subject._watchNote(shown);
  player.frame();
  assert.deepEqual([player.sent, shown.data.height], [[], 328]);
});

test("an upsert that brings the stored height back fits the paper again: shown for a player, written by the GM", () => {
  // The GM moves the note: the server's upsert has the stored height, 120, not the 328 shown.
  const upsert = (paper) => {
    paper.setData({ ...paper.data, x: 300, height: 120 });
  };

  const shown = note({ height: 120, needs: 300 });
  const player = table([shown], { gm: false });
  player.subject._watchNote(shown);
  player.frame();
  assert.equal(shown.data.height, 328);
  upsert(shown);
  player.subject._watchNote(shown);
  player.frame();
  assert.deepEqual([player.sent, shown.data.height], [[], 328]);

  const fresh = note({ height: 120, needs: 300 });
  const gm = table([fresh]);
  gm.store.applyingState = true;
  gm.subject._watchNote(fresh);
  gm.store.applyingState = false;
  gm.frame();
  assert.deepEqual([gm.sent, fresh.data.height], [[], 328]);
  upsert(fresh);
  gm.subject._watchNote(fresh);
  gm.frame();
  assert.deepEqual([gm.sent, fresh.data.height], [[["n1", { x: 300, y: 50, height: 328 }]], 328]);
});

test("a text label is fitted only where the user may change it, and never on a fresh state", () => {
  const label = note({ style: "label", height: 100, needs: 40 });
  const fresh = table([label]);
  fresh.store.applyingState = true;
  fresh.subject._watchNote(label);
  fresh.store.applyingState = false;
  fresh.frame();
  assert.deepEqual([fresh.sent, label.data.height], [[], 100]);

  const other = note({ style: "label", height: 100, needs: 40, id: "n3" });
  const player = table([other], { gm: false });
  player.subject._watchNote(other);
  player.frame();
  assert.deepEqual([player.sent, other.data.height], [[], 100]);

  const gm = table([other]);
  gm.subject._watchNote(other);
  gm.frame();
  assert.deepEqual(gm.sent, [["n3", { y: 80, height: 40 }]]);
});

/**
 * The box a resize with the handle (`hx`, `hy`) gives `object` when the pointer is at `to`
 * (world px, the camera at 1:1), with or without Shift.
 */
async function resized(object, [hx, hy], to, shiftKey = false) {
  const { Transformer } = await import("../../static/table/js/Transformer.js");
  /** @type {any} */
  let compute = null;
  const host = {
    store: { get: () => object },
    canEdit: () => true,
    canEditContent: () => false,
    camera: { screenToWorld: (/** @type {number} */ x, /** @type {number} */ y) => ({ x, y }) },
    _begin: (/** @type {any} */ _event, /** @type {any} */ _objects, /** @type {any} */ fn) => { compute = fn; },
  };
  Transformer.prototype._startResize.call(host, /** @type {any} */ ({}), object.id, hx, hy);
  const { width, height } = compute({ clientX: to[0], clientY: to[1], shiftKey })();
  return { width: Math.round(width), height: Math.round(height) };
}

test("a note resizes freely, with Shift or without; other kinds keep their ratio unless Shift is held", async () => {
  // The paper is 240 x 200 at (100, 50): its bottom edge dragged up to y 150, its corner to (240, 150).
  for (const shift of [false, true]) {
    assert.deepEqual(await resized(note(), [0, 1], [220, 150], shift), { width: 240, height: 100 }, `bottom edge, Shift ${shift}`);
    assert.deepEqual(await resized(note(), [1, 1], [240, 150], shift), { width: 140, height: 100 }, `corner, Shift ${shift}`);
  }
  // A label still resizes its width only.
  assert.deepEqual(await resized(note({ style: "label" }), [1, 1], [240, 150]), { width: 140, height: 200 });
  const image = createObject({ id: "i1", kind: "image", x: 100, y: 50, width: 240, height: 200, rotation: 0, data: {} });
  image.kindDef = kindDef("image");
  assert.deepEqual(await resized(image, [0, 1], [220, 150]), { width: 120, height: 100 });
  assert.deepEqual(await resized(image, [0, 1], [220, 150], true), { width: 240, height: 100 });
});
