// Presses on the points of an image overlay through the table's own input: the tool chain
// (`Table._mountTools`), its pointer listeners (`_bindInput`), the box selection and the finger's
// taps, all real. Each row of "what is a click" that depends on more than ImageOverlays.js itself
// (test_image_overlays.mjs has the rest) is a press here.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.Node ??= /** @type {any} */ (Element);
document.elementFromPoint ??= () => /** @type {any} */ (new Element("div"));
// The camera writes its scale into a style rule of its own (none here).
globalThis.CSSStyleRule ??= /** @type {any} */ (class {});
/** @type {any} */ (document).head ??= new Element("head");
const { fakeTable, imageOverlayBench, inert } = await import("../../../../testkit/index.js");
const { Camera } = await import("../../static/table/js/Camera.js");
const { Marquee } = await import("../../static/table/js/Marquee.js");
const { TouchTaps } = await import("../../static/table/js/TouchTaps.js");

/** A table with the bench's map at 0, 0 (1000 × 800) and a point "port" in its middle. */
function setUp({ role = "gm", locked = true, token = null } = {}) {
  const calls = [];
  const bench = imageOverlayBench({ role, object: { locked } });
  bench.mounts.imageOverlays.register("test:places", {
    kinds: ["map"],
    match: () => true,
    mount: (_el, overlay) => {
      overlay.setPoints([{ id: "port", x: 0.5, y: 0.5 }]);
      return { click: (point) => calls.push(point.id), dispose() {} };
    },
  }, "test");
  bench.settle();
  const map = bench.object;
  map.kindDef = {};
  const objects = [map, ...(token ? [token] : [])];
  const store = bench.store;
  for (const object of objects) store.objects.set(object.id, object);
  const listeners = {};
  const viewport = new Element("div");
  viewport.addEventListener = (type, listener) => (listeners[type] ??= []).push(listener);
  viewport.setPointerCapture = () => {};
  const moves = [];
  const pans = [];
  const opened = [];
  const camera = {
    ...{ rect: { left: 0, top: 0 }, scale: 1, x: 0, y: 0, viewport },
    screenToWorld: (x, y) => ({ x, y }), worldToScreen: (x, y) => ({ x, y }),
    startPan: (event) => pans.push(event.pointerId), endPan() {}, isPanning: false, on: () => () => {},
  };
  store.access = bench.overlays.access;
  const table = fakeTable({
    store, viewport, camera, overlay: new Element("div"), imageOverlays: bench.overlays,
    transformer: inert({ isActive: false, startMove: (_event, id) => moves.push(id), startHandle: () => moves.push("handle"), abandon() {} }),
    mapPanel: inert({ handlePointerDown: () => false, fitting: false }),
    tableMenu: inert({ menuAt: () => null }),
    _guardChrome() {},
    _doubleClickOn: (object) => opened.push(object?.id ?? null),
  });
  table.marquee = new Marquee(table);
  table.taps = new TouchTaps(table);
  table.tools.applyAccess(table.access);
  table._bindInput();
  const send = (type, event) => { for (const listener of listeners[type] ?? []) listener(event); };
  const target = (object, handle = false) => ({
    closest: (selector) => (selector === "[data-object-id]" && object ? { dataset: { objectId: object.id } }
      : selector === "[data-kind]" && object ? { dataset: { kind: object.kind } }
        : selector === "[data-handle]" && handle ? {} : null),
  });
  const event = (fields) => ({
    clientX: 500, clientY: 400, button: 0, buttons: 1, isPrimary: true, pointerId: 1, pointerType: "mouse", timeStamp: 0,
    preventDefault() {}, target: target(map), ...fields,
  });
  /** Press and release, `to` px further right. */
  const press = (fields = {}, to = 0) => {
    const down = event(fields);
    send("pointerdown", down);
    if (to) send("pointermove", { ...down, clientX: down.clientX + to });
    send("pointerup", { ...down, clientX: down.clientX + to });
    return calls.splice(0);
  };
  return { table, map, press, send, event, target, moves, pans, opened, calls };
}

const selected = ({ table }) => [...table.selection.ids];
const token = (x, y, size) => {
  const data = { id: "t", kind: "token", x, y, width: size, height: size, rotation: 0, z: 9, layer: "tokens", locked: false, hidden: false, data: {}, controlled_by: [] };
  return { id: "t", kind: "token", data, kindDef: {}, element: new Element("div"), content: new Element("div") };
};

test("a locked map: the click comes and the selection stays, beside the point it selects as ever", () => {
  for (const pointerType of ["mouse", "touch"]) {
    const t = setUp();
    t.table.selection.set(["other"]);
    assert.deepEqual(t.press({ pointerType }), ["port"], pointerType);
    assert.deepEqual(selected(t), ["other"], pointerType);
    assert.deepEqual(t.press({ pointerType, clientX: 100 }), []);
    assert.deepEqual(selected(t), ["map-1"], pointerType);
  }
});

test("a map the user may move is selected by the press, and the click comes too", () => {
  for (const pointerType of ["mouse", "touch"]) {
    const t = setUp({ locked: false });
    assert.deepEqual(t.press({ pointerType }), ["port"]);
    assert.deepEqual([selected(t), t.moves], [["map-1"], ["map-1"]]);
  }
});

test("a player's click comes, and their selection stays", () => {
  const t = setUp({ role: "player" });
  t.table.selection.set(["mine"]);
  assert.deepEqual(t.press(), ["port"]);
  assert.deepEqual(selected(t), ["mine"]);
});

test("a read-only table: a still press is a click, a drag pans", () => {
  const t = setUp({ role: "viewer" });
  assert.equal(t.table.access.readOnly, true);
  assert.deepEqual(t.press(), ["port"]);
  assert.deepEqual(t.press({ pointerType: "touch" }), ["port"]);
  assert.deepEqual(t.press({}, 40), []);
  assert.equal(t.pans.length, 3);
});

test("a drag from a point draws the box or pans, and is no click", () => {
  const t = setUp();
  assert.deepEqual(t.press({}, 40), []);
  assert.deepEqual(t.press({ pointerType: "touch" }, 40), []);
  assert.deepEqual(t.pans, [1], "the finger pans");
});

test("Space, the other buttons, handles and an active tool keep the press", () => {
  const t = setUp();
  t.table._spaceHeld = true;
  assert.deepEqual(t.press(), []);
  t.table._spaceHeld = false;
  for (const button of [1, 2]) assert.deepEqual(t.press({ button }), [], `button ${button}`);
  assert.deepEqual(t.press({ target: t.target(t.map, true) }), []);
  assert.deepEqual(t.moves, ["handle"]);
  t.table.tools.register("ruler", { slot: "draw", activate() {}, deactivate() {}, pointerDown: () => true }, "core");
  t.table.tools.activate("ruler");
  assert.deepEqual(t.press(), []);
});

test("a token on the point gets the press, and so does a small one next to a finger", () => {
  const over = setUp({ token: token(480, 380, 40) });
  assert.deepEqual(over.press({ target: over.target(over.table.store.get("t")) }), []);
  assert.deepEqual(selected(over), ["t"]);
  const near = setUp({ token: token(504, 396, 8) });
  assert.deepEqual(near.press({ pointerType: "touch" }), []);
  assert.deepEqual(near.press(), ["port"], "the mouse means the map");
});

test("a double click is two clicks and the table's own double click", () => {
  const t = setUp();
  assert.deepEqual([...t.press(), ...t.press()], ["port", "port"]);
  t.table.taps.lastTapAt = -Infinity;
  t.send("dblclick", t.event({}));
  assert.equal(t.opened.length, 1);
});

test("a long press that fired, a second finger and a lost pointer drop the click", () => {
  const t = setUp();
  const between = (act) => {
    t.send("pointerdown", t.event({}));
    act();
    t.send("pointerup", t.event({}));
    return t.calls.splice(0);
  };
  assert.deepEqual(between(() => t.table.taps._fire(t.table.taps.press)), []);
  assert.deepEqual(between(() => t.table._onPinchStart()), []);
  assert.deepEqual(between(() => t.send("pointercancel", t.event({}))), []);
  assert.deepEqual(between(() => {}), ["port"]);
});

test("the camera tells of a new viewport size and pixel ratio", () => {
  const onWindow = {};
  const queries = [];
  const { addEventListener, matchMedia } = window;
  window.addEventListener = (type, listener) => { onWindow[type] = listener; };
  window.matchMedia = /** @type {any} */ ((text) => {
    const query = { text, matches: false, addEventListener: (_type, listener) => { query.change = listener; } };
    queries.push(query);
    return query;
  });
  try {
    window.devicePixelRatio = 1;
    const camera = new Camera(/** @type {any} */ (new Element("div")), /** @type {any} */ (new Element("div")));
    let told = 0;
    camera.on("resize", () => { told += 1; });
    onWindow.resize();
    assert.equal(told, 1);
    const ratios = () => queries.filter(({ text }) => text.includes("dppx"));
    window.devicePixelRatio = 2;
    ratios().at(-1).change();
    assert.equal(told, 2);
    assert.equal(ratios().at(-1).text, "(resolution: 2dppx)", "it watches for the next one");
  } finally {
    Object.assign(window, { addEventListener, matchMedia });
    delete window.devicePixelRatio;
  }
});

