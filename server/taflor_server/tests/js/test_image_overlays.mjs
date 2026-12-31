// The plugins' overlays on images and maps (ImageOverlays.js, `ctx.ui.imageOverlay`, SPEC §7.9):
// where their elements lie, when `update` runs, the points and their boxes, who may click what
// through the fog, two plugins on one map, and what a plugin's error or its end leaves behind.
// The testkit's bench runs the core's own class over a small DOM.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
const { imageOverlayBench, mountPlugin } = await import("../../../../testkit/index.js");
const { MAX_BOXES, MAX_POINTS, readPoints, visiblePart } = await import("../../static/table/js/ImageOverlays.js");
const { FogOverlay } = await import("../../static/table/js/objects/fogOverlay.js");
const { maskSize } = await import("../../static/table/js/objects/fog.js");

const manifest = (id = "sea-chart") => ({
  manifestVersion: 2, id, version: "1.0.0", kind: "client", title: { en: "Chart" }, description: { en: "A chart." }, license: "MPL-2.0",
  api: "^1.1", entry: "main.js",
});

/** Start a plugin with one overlay on the bench; `calls` records what the core calls. */
async function start(bench, def = {}, id = "sea-chart") {
  const calls = [];
  const state = { calls, handle: null, el: null, handles: [] };
  const { mount, ...rest } = def;
  state.mounted = await mountPlugin(manifest(id), {
    mounts: bench.mounts,
    plugin: {
      activate(ctx) {
        state.off = ctx.ui.imageOverlay({
          id: "places",
          mount(el, overlay) {
            Object.assign(state, { el, handle: overlay });
            state.handles.push(overlay);
            calls.push(["mount", overlay.object.url]);
            if (mount) return mount(el, overlay, calls);
            return {
              update: (view) => void calls.push(["update", view]),
              click: (point, info) => calls.push(["click", point.id, info.pointerType]),
              hover: (point) => calls.push(["hover", point?.id ?? null]),
              dispose: () => calls.push(["dispose"]),
            };
          },
          ...rest,
        });
      },
    },
  });
  bench.settle();
  state.names = () => calls.map(([name]) => name);
  state.take = () => calls.splice(0);
  return state;
}

test("an overlay is an inert element above the picture and below effect, grid, fog and frame", async () => {
  const bench = imageOverlayBench();
  const { content } = bench.object;
  for (const name of ["table-image-effect", "table-grid", "table-fog", "table-image-frame"]) {
    const layer = new Element("div");
    layer.className = name;
    content.append(layer);
  }
  const plugin = await start(bench);
  assert.deepEqual(content.children.map((child) => child.className || child.tagName),
    ["IMG", "table-image-overlay", "table-image-effect", "table-grid", "table-fog", "table-image-frame"]);
  assert.equal(plugin.el.inert, true);
  assert.equal(plugin.el.getAttribute("aria-hidden"), "true");
  assert.ok(content.classList.contains("has-overlay"));
  plugin.off();
  assert.deepEqual(bench.elements(), []);
  assert.ok(!content.classList.contains("has-overlay"));
});

test("mount gets the object as a frozen copy without its explored fog, then the first update", async () => {
  const bench = imageOverlayBench({ object: { fog: { explored: "abc" }, data: { note: { deep: 1 } } } });
  const { handle, calls, names } = await start(bench);
  assert.deepEqual(names(), ["mount", "update"]);
  assert.equal(handle.object.fog, undefined);
  assert.ok(Object.isFrozen(handle.object.data.note));
  const view = calls[1][1];
  assert.deepEqual([view.width, view.height, view.scale, view.pixelRatio], [1000, 800, 1, 1]);
  assert.deepEqual(view.visible, { x: 0, y: 0, width: 1, height: 1 });
  assert.equal(view.object, handle.object);
});

test("kinds and match decide which objects get one, and match is asked again when the data change", async () => {
  const image = imageOverlayBench({ object: { kind: "image" } });
  assert.deepEqual((await start(image, { kinds: ["map"] })).names(), []);
  const bench = imageOverlayBench();
  const seen = [];
  const plugin = await start(bench, { match: (object) => (seen.push(object.name), object.name === "Kanuba") });
  assert.deepEqual(plugin.names(), []);
  bench.change({ x: 40 });
  assert.equal(seen.length, 1, "a move doesn't ask again");
  bench.change({ name: "Kanuba" });
  assert.deepEqual(plugin.names(), ["mount", "update"]);
  bench.change({ name: "Elsewhere" });
  assert.deepEqual(plugin.names(), ["mount", "update", "dispose"]);
  assert.ok(plugin.handle.signal.aborted);
});

test("update runs when the view changed and came to rest, and once when the object left the view", async () => {
  const bench = imageOverlayBench();
  const plugin = await start(bench);
  plugin.take();
  bench.look({});
  bench.settle();
  assert.deepEqual(plugin.names(), [], "nothing changed");
  bench.look({ scale: 2, x: 500, y: 0 });
  const [[, view]] = plugin.take();
  assert.equal(view.scale, 2);
  assert.deepEqual(view.visible, { x: 0.5, y: 0, width: 0.5, height: 0.5 });
  bench.look({ x: 5000 });
  assert.equal(plugin.take()[0][1].visible, null);
  bench.look({ x: 6000, scale: 3 });
  assert.deepEqual(plugin.names(), [], "still out of view");
  bench.change({ fog: { explored: "more" } });
  assert.deepEqual(plugin.names(), [], "the fog is not its business");
});

test("a moving object's overlay hears of it once, when it rests", async () => {
  const bench = imageOverlayBench();
  const plugin = await start(bench);
  plugin.take();
  bench.store.interacting.add("map-1");
  for (const x of [10, 20, 30]) {
    bench.object.data = { ...bench.object.data, x };
    bench.store.emit("changed", bench.object);
    bench.store.emit("moved", bench.object);
    bench.overlays.flush();
  }
  assert.deepEqual(plugin.names(), []);
  bench.store.interacting.delete("map-1");
  bench.settle();
  assert.deepEqual(plugin.names(), ["update"]);
  assert.equal(plugin.calls[0][1].object.x, 30);
});

test("while the camera moves nothing is told", async () => {
  const bench = imageOverlayBench();
  bench.overlays.camera.settled = false;
  const plugin = await start(bench);
  assert.deepEqual(plugin.names(), ["mount"]);
  bench.overlays.camera.settled = true;
  bench.look({});
  assert.deepEqual(plugin.names(), ["mount", "update"]);
});

test("a new file ends the overlay at once and mounts a new one", async () => {
  const bench = imageOverlayBench();
  const plugin = await start(bench);
  const first = plugin.el;
  plugin.take();
  bench.object.data = { ...bench.object.data, url: "/other.webp" };
  bench.store.emit("changed", bench.object);
  assert.deepEqual(plugin.names(), ["dispose"]);
  assert.equal(bench.elements().length, 0);
  bench.settle();
  assert.deepEqual(plugin.names(), ["dispose", "mount", "update"]);
  assert.notEqual(plugin.el, first);
  assert.ok(plugin.handles[0].signal.aborted && !plugin.handles[1].signal.aborted);
  bench.remove();
  assert.deepEqual(plugin.names(), ["dispose", "mount", "update", "dispose"]);
});

test("a player has no overlay on a hidden map, the game master has", async () => {
  for (const [role, expected] of [["player", []], ["gm", ["mount", "update"]]]) {
    const bench = imageOverlayBench({ role, object: { hidden: true } });
    assert.deepEqual((await start(bench)).names(), expected);
  }
});

test("a click hits the nearest point within its radius in screen px, a finger from further off", async () => {
  const bench = imageOverlayBench({ scale: 0.5 });
  const plugin = await start(bench);
  plugin.handle.setPoints([{ id: "a", x: 0.5, y: 0.5 }, { id: "b", x: 0.53, y: 0.5, radius: 30 }]);
  plugin.take();
  assert.equal(bench.click(0.51, 0.5), true);
  assert.equal(bench.click(0.525, 0.5), true);
  // 30 px of the screen are 60 of the world: 0.06 of the map.
  assert.equal(bench.click(0.585, 0.5), true);
  assert.equal(bench.click(0.6, 0.5), false);
  assert.equal(bench.click(0.46, 0.5), false, "20 px off a's centre");
  assert.equal(bench.click(0.46, 0.5, { pointerType: "touch" }), true);
  assert.deepEqual(plugin.calls, [["click", "a", "mouse"], ["click", "b", "mouse"], ["click", "b", "mouse"], ["click", "a", "touch"]]);
});

test("points of a turned map turn with it", async () => {
  const bench = imageOverlayBench({ object: { rotation: 90 } });
  const plugin = await start(bench);
  plugin.handle.setPoints([{ id: "a", x: 0.1, y: 0.2, boxes: [{ x: 0.1, y: 0.2, width: 0.2, height: 0.01 }] }]);
  plugin.take();
  assert.equal(bench.click(0.29, 0.205), true);
  assert.equal(bench.click(0.29, 0.25), false);
  // The map's 1000 × 800 turned about its centre at 500, 400: 0.29, 0.205 lies at 736, 190.
  const event = bench.pointer(0.29, 0.205);
  assert.deepEqual([Math.round(event.clientX), Math.round(event.clientY)], [736, 190]);
});

test("boxes count instead of the radius, the earlier point wins, and an exact hit goes first", async () => {
  const bench = imageOverlayBench();
  const plugin = await start(bench);
  const box = (x, y, width = 0.1, height = 0.02) => ({ x, y, width, height });
  plugin.handle.setPoints([
    { id: "port", x: 0.5, y: 0.5, boxes: [box(0.49, 0.49, 0.02, 0.02), box(0.52, 0.49)] },
    { id: "inn", x: 0.6, y: 0.5, boxes: [box(0.6, 0.48, 0.1, 0.04)] },
    { id: "ring", x: 0.3, y: 0.3, radius: 100 },
    { id: "town", x: 0.3, y: 0.3, boxes: [box(0.3, 0.3)] },
  ]);
  plugin.take();
  const at = (x, y, pointerType) => (bench.click(x, y, { pointerType }) ? plugin.take()[0][1] : null);
  assert.equal(at(0.5, 0.5), "port");
  assert.equal(at(0.55, 0.5), "port", "its name is it too");
  assert.equal(at(0.515, 0.5), null, "between its boxes, though near its centre");
  assert.equal(at(0.61, 0.5), "port", "both boxes: the earlier one");
  assert.equal(at(0.65, 0.5), "inn");
  assert.equal(at(0.35, 0.31), "town", "a box goes before a radius, wherever it is in the list");
  assert.equal(at(0.35, 0.33), "ring");
  // A finger may miss a box by 10 px, but an exact hit on another point wins.
  assert.equal(at(0.55, 0.52), null);
  assert.equal(at(0.55, 0.52, "touch"), "port");
  assert.equal(at(0.55, 0.53, "touch"), null);
  assert.equal(at(0.625, 0.485, "touch"), "inn", "on the inn, 5 px off the port's name");
});

test("setPoints checks its list and cuts boxes at the object's edge", () => {
  const point = { id: "a", x: 0.5, y: 0.5 };
  const wrong = [
    [null, /takes a list/], [[{ x: 0, y: 0 }], /needs an id/], [[point, point], /"a": its id is there twice/],
    [[{ ...point, x: 1.1 }], /fractions from 0 to 1/], [[{ ...point, y: NaN }], /fractions/], [[{ ...point, radius: 0 }], /radius/],
    [[{ ...point, label: 5 }], /label/], [[{ ...point, boxes: {} }], /boxes are a list/],
    [[{ ...point, boxes: [{ x: 0, y: 0, width: -1, height: 1 }] }], /a box is/], [[{ ...point, boxes: [null] }], /a box is/],
    [[{ ...point, boxes: Array(MAX_BOXES + 1).fill({ x: 0, y: 0, width: 1, height: 1 }) }], /at most 16 boxes, not 17/],
    [Array.from({ length: MAX_POINTS + 1 }, (_, i) => ({ ...point, id: `${i}` })), /at most 2000 points/],
  ];
  for (const [list, message] of wrong) assert.throws(() => readPoints(list), (error) => error instanceof TypeError && message.test(error.message));
  const [cut] = readPoints([{ ...point, boxes: [{ x: -0.25, y: 0.75, width: 0.5, height: 0.5 }, { x: 1.5, y: 0, width: 1, height: 1 }] }]);
  assert.deepEqual(cut.boxes, [{ x: 0, y: 0.75, width: 0.25, height: 0.25 }]);
  assert.deepEqual(readPoints([{ ...point, boxes: [] }])[0].boxes, []);
});

test("through the fog a player hits a point only where its centre and the pointer are explored", async () => {
  for (const role of ["player", "viewer", "gm"]) {
    // Explored is the left half.
    const bench = imageOverlayBench({ role, explored: (x) => x < 0.5 });
    const plugin = await start(bench);
    plugin.handle.setPoints([
      { id: "seen", x: 0.4, y: 0.2, boxes: [{ x: 0.3, y: 0.15, width: 0.4, height: 0.1 }] },
      { id: "fogged", x: 0.6, y: 0.6, boxes: [{ x: 0.4, y: 0.55, width: 0.4, height: 0.1 }] },
    ]);
    const gm = role === "gm";
    assert.equal(bench.click(0.45, 0.2), true, role);
    assert.equal(bench.click(0.6, 0.2), gm, `${role}: the name reaches into the fog`);
    assert.equal(bench.click(0.45, 0.6), gm, `${role}: the place lies in the fog`);
    bench.hover(0.45, 0.6);
    assert.equal(bench.object.element.title, gm ? "Map" : "");
  }
});

test("the fog comes back under a resting mouse: hand and tooltip go, at once or with the decoded mask", async (t) => {
  const frames = [];
  const { requestAnimationFrame } = globalThis;
  globalThis.requestAnimationFrame = (fn) => frames.push(fn);
  t.after(() => { globalThis.requestAnimationFrame = requestAnimationFrame; });
  const nextFrame = () => frames.splice(0).forEach((fn) => fn(0));
  for (const decoded of [false, true]) {
    let clear = true;
    const bench = imageOverlayBench({ role: "player", explored: () => clear });
    const plugin = await start(bench);
    const { element } = bench.object;
    plugin.handle.setPoints([{ id: "a", x: 0.5, y: 0.5, label: "Port" }]);
    bench.hover(0.5, 0.5);
    nextFrame();
    assert.equal(element.title, "Port");
    plugin.take();
    let drawn = () => {};
    if (decoded) bench.object.fogDrawn = new Promise((resolve) => { drawn = resolve; });
    else clear = false;
    bench.store.emit("changed", bench.object);
    nextFrame();
    if (decoded) {
      assert.equal(element.title, "Port", "the old mask still shows");
      clear = false;
      drawn();
      await new Promise(setImmediate);
      nextFrame();
    }
    assert.deepEqual(plugin.names().filter((name) => name === "hover"), ["hover"]);
    assert.equal(element.title, "Map");
    assert.ok(!element.classList.contains("is-over-point"));
  }
});

test("the fog layer answers by the mask it shows, and by none before it", () => {
  const fog = new FogOverlay();
  assert.equal(fog.exploredAt(100, 100, 10, 10), false);
  const { cols, rows } = maskSize(100, 100);
  const bits = new Uint8Array(Math.ceil((cols * rows) / 8));
  bits[0] = 1;
  fog._drawn = /** @type {any} */ ({ mask: { cols, rows, bits } });
  assert.equal(fog.exploredAt(100, 100, 0, 0), true);
  assert.equal(fog.exploredAt(100, 100, 50, 50), false);
  assert.equal(fog.exploredAt(100, 100, -1, 0), false);
});

test("what is no click: a drag, a held press, a modifier, another button, another point, a pinch", async () => {
  const bench = imageOverlayBench();
  const plugin = await start(bench);
  plugin.handle.setPoints([{ id: "a", x: 0.5, y: 0.5 }, { id: "b", x: 0.5, y: 0.6 }]);
  plugin.take();
  const { overlays, object, pointer } = bench;
  const attempt = (down = {}, between = () => {}, up = pointer(0.5, 0.5)) => {
    overlays.press(pointer(0.5, 0.5, down), object);
    between();
    return overlays.release({ ...up, ...(down.pointerType ? { pointerType: down.pointerType } : {}) });
  };
  assert.equal(attempt(), true);
  assert.equal(attempt({}, () => overlays.move(pointer(0.503, 0.5, { buttons: 1 }))), false, "3 px are a drag");
  assert.equal(attempt({ pointerType: "touch" }, () => overlays.move(pointer(0.509, 0.5, { pointerType: "touch" }))), true, "9 px are a finger's tap");
  assert.equal(attempt({ pointerType: "touch" }, () => overlays.move(pointer(0.51, 0.5, { pointerType: "touch" }))), false);
  assert.equal(attempt({}, undefined, pointer(0.5, 0.5, { timeStamp: 600 })), false);
  for (const field of ["shiftKey", "ctrlKey", "altKey", "metaKey"]) assert.equal(attempt({ [field]: true }), false, field);
  assert.equal(attempt({ button: 2 }), false);
  assert.equal(attempt({ isPrimary: false }), false);
  assert.equal(attempt({}, undefined, pointer(0.5, 0.6)), false);
  assert.equal(attempt({}, () => overlays.dropPress()), false);
  overlays.press(pointer(0.5, 0.5), null);
  assert.equal(overlays.release(pointer(0.5, 0.5)), false, "a token lies on it");
  assert.equal(plugin.names().filter((name) => name === "click").length, 2);
});

test("hover tells each change once, and sets the hand and the tooltip", async () => {
  const bench = imageOverlayBench();
  const plugin = await start(bench);
  const { element } = bench.object;
  plugin.handle.setPoints([{ id: "a", x: 0.5, y: 0.5, label: "Port" }, { id: "b", x: 0.5, y: 0.6 }]);
  plugin.take();
  bench.hover(0.5, 0.5);
  bench.hover(0.501, 0.5);
  assert.ok(element.classList.contains("is-over-point"));
  assert.equal(element.title, "Port");
  bench.hover(0.5, 0.6);
  assert.equal(element.title, "Map", "no label: the object's name");
  bench.hover(0.2, 0.2);
  assert.ok(!element.classList.contains("is-over-point"));
  bench.hover(0.5, 0.5);
  bench.hover();
  bench.overlays.busy = () => true;
  bench.hover(0.5, 0.5);
  assert.deepEqual(plugin.calls, [["hover", "a"], ["hover", "b"], ["hover", null], ["hover", "a"], ["hover", null]]);
});

test("new points under a hover or a press: the same id stays the same point", async () => {
  const bench = imageOverlayBench();
  const plugin = await start(bench);
  const { element } = bench.object;
  const list = (radius, label) => [{ id: "a", x: 0.5, y: 0.5, radius, label }, { id: "b", x: 0.8, y: 0.5 }];
  plugin.handle.setPoints(list(10, "Port"));
  bench.hover(0.5, 0.5);
  plugin.take();
  const titles = [];
  let title = element.title;
  Object.defineProperty(element, "title", { get: () => title, set: (value) => titles.push((title = value)) });
  plugin.handle.setPoints(list(20, "Port"));
  bench.overlays.hoverNow();
  assert.deepEqual([plugin.names(), titles], [[], []], "neither the hand nor the tooltip is touched");
  plugin.handle.setPoints(list(20, "The port"));
  assert.deepEqual(titles, ["The port"]);
  // The press goes on over a new list, and the click brings the new point.
  bench.overlays.press(bench.pointer(0.5, 0.5), bench.object);
  plugin.handle.setPoints(list(30, "Harbour"));
  assert.equal(bench.overlays.release(bench.pointer(0.5, 0.5)), true);
  assert.deepEqual(plugin.take(), [["click", "a", "mouse"]]);
  // Gone under the press, it is no click; gone under the pointer, the hover ends.
  bench.overlays.press(bench.pointer(0.5, 0.5), bench.object);
  plugin.handle.setPoints([]);
  assert.equal(bench.overlays.release(bench.pointer(0.5, 0.5)), false);
  bench.overlays.hoverNow();
  assert.deepEqual(plugin.take(), [["hover", null]]);
  assert.equal(title, "Map");
});

test("two plugins lie in the order they registered, and the upper one with a hit gets the click", async () => {
  const bench = imageOverlayBench();
  const below = await start(bench, { match: (object) => object.name === "Both" }, "aa-below");
  const above = await start(bench, {}, "bb-above");
  bench.change({ name: "Both" });
  assert.deepEqual(bench.elements(), [below.el, above.el], "though the upper one was there first");
  below.handle.setPoints([{ id: "low", x: 0.5, y: 0.5 }, { id: "alone", x: 0.2, y: 0.2 }]);
  above.handle.setPoints([{ id: "high", x: 0.505, y: 0.5 }]);
  below.take();
  above.take();
  bench.click(0.5, 0.5);
  bench.click(0.2, 0.2);
  assert.deepEqual([below.take(), above.take()], [[["click", "alone", "mouse"]], [["click", "high", "mouse"]]]);
  bench.hover(0.5, 0.5);
  bench.hover(0.2, 0.2);
  assert.deepEqual([below.take(), above.take()], [[["hover", "alone"]], [["hover", "high"], ["hover", null]]]);
  await above.mounted.unmount();
  assert.deepEqual(bench.elements(), [below.el]);
  bench.click(0.5, 0.5);
  assert.deepEqual(below.names(), ["click"]);
});

test("errors: match and mount leave no overlay, update keeps it, a late rejection counts no more", async () => {
  const none = await start(imageOverlayBench(), { match: () => { throw new Error("match"); } });
  assert.deepEqual(none.names(), []);
  assert.deepEqual(none.mounted.reports.map((report) => report.where), ["render"]);

  const bench = imageOverlayBench();
  const broken = await start(bench, { mount: () => { throw new Error("mount"); } });
  assert.deepEqual(bench.elements(), []);
  assert.ok(broken.handle.signal.aborted);
  bench.change({ name: "Again" });
  assert.deepEqual(broken.names(), ["mount"], "not tried again for this file");
  bench.change({ url: "/new.webp" });
  assert.deepEqual(broken.names(), ["mount", "mount"]);

  let fail;
  const other = imageOverlayBench();
  const flaky = await start(other, { mount: () => ({ update: () => new Promise((_resolve, reject) => { fail = reject; }) }) });
  fail(new Error("first"));
  await new Promise(setImmediate);
  assert.equal(flaky.mounted.reports.length, 1);
  assert.equal(other.elements().length, 1);
  other.look({ scale: 2 });
  flaky.off();
  fail(new Error("aborted"));
  await new Promise(setImmediate);
  assert.equal(flaky.mounted.reports.length, 1);
});

test("a mount that returns a promise or nothing still shows its element", async () => {
  for (const mount of [() => undefined, async () => ({ update() { throw new Error("never"); } })]) {
    const bench = imageOverlayBench();
    const plugin = await start(bench, { mount });
    assert.equal(bench.elements().length, 1);
    assert.equal(plugin.mounted.reports.length, 0);
    plugin.handle.setPoints([{ id: "a", x: 0.5, y: 0.5 }]);
    assert.equal(bench.click(0.5, 0.5), true);
  }
});

test("the plugin's end takes everything, also when its dispose throws", async () => {
  const bench = imageOverlayBench();
  const plugin = await start(bench, { mount: (_el, overlay) => {
    overlay.setPoints([{ id: "a", x: 0.5, y: 0.5, label: "Port" }]);
    return { dispose() { throw new Error("dispose"); } };
  } });
  bench.hover(0.5, 0.5);
  await plugin.mounted.unmount();
  assert.deepEqual(bench.elements(), []);
  assert.ok(plugin.handle.signal.aborted);
  assert.equal(bench.object.element.title, "Map");
  assert.equal(bench.click(0.5, 0.5), false);
  plugin.handle.setPoints([{ id: "a", x: 0.5, y: 0.5 }]);
  assert.equal(bench.click(0.5, 0.5), false, "an ended overlay has no points");
});

test("the def is checked when it registers", async () => {
  const bench = imageOverlayBench();
  await mountPlugin(manifest(), { mounts: bench.mounts, plugin: { activate({ ui }) {
    const mount = () => {};
    assert.throws(() => ui.imageOverlay({ id: "Not short", mount }), /not a short name/);
    assert.throws(() => ui.imageOverlay({ id: "a" }), /needs mount/);
    assert.throws(() => ui.imageOverlay({ id: "a", mount, kinds: ["token"] }), /image and map/);
    assert.throws(() => ui.imageOverlay({ id: "a", mount, match: true }), /match is a function/);
  } } });
});

test("the visible part of a turned object is the box around what shows, before its rotation", () => {
  const object = { x: 0, y: 0, width: 100, height: 50, rotation: 90 };
  // Turned, it covers 25..75 × -25..75 of the world.
  const near = (box) => Object.values(box).map((value) => Math.round(value * 1000) / 1000);
  assert.deepEqual(near(visiblePart(object, { x: 0, y: -25, width: 100, height: 50 })), [0, 0, 0.5, 1]);
  assert.equal(visiblePart(object, { x: 0, y: 0, width: 20, height: 20 }), null);
  assert.deepEqual(near(visiblePart({ ...object, rotation: 0 }, { x: -50, y: 10, width: 100, height: 10 })), [0, 0.2, 0.5, 0.2]);
});

test("Replace file… (Table.replaceFile): the old overlay ends, a new one is mounted with the new url, once", async () => {
  const { Table } = await import("../../static/table/js/Table.js");
  const { ObjectStore } = await import("../../static/table/js/ObjectStore.js");
  const { ImageOverlays } = await import("../../static/table/js/ImageOverlays.js");
  const { fakeTable } = await import("../../../../testkit/index.js");
  const bench = imageOverlayBench();
  const data = { ...bench.object.data, controlled_by: [], created_by: 1 };
  const { access, camera } = bench.overlays;
  // The table's own store and map object, not the bench's.
  const store = new ObjectStore(access);
  store.upsert(data);
  const overlays = new ImageOverlays({ store, camera, access, registry: bench.mounts.imageOverlays, afterClick: (fn) => fn() });
  const mounted = [];
  bench.mounts.imageOverlays.register("test:places", {
    kinds: ["map"], match: () => true,
    mount(el, overlay) {
      const one = { el, overlay, url: overlay.object.url, heights: [], ended: 0 };
      mounted.push(one);
      overlay.setPoints([{ id: "port", x: 0.5, y: 0.5 }]);
      return { update: (view) => void one.heights.push(view.height), dispose: () => { one.ended += 1; } };
    },
  }, "test");
  const settle = () => { overlays.restNow(); overlays.flush(); };
  settle();
  assert.deepEqual(mounted.map(({ url }) => url), ["/map.webp"]);

  // The new file has another aspect ratio, so the server changes the height with the url.
  const replaced = { ...data, url: "/new.webp", height: 500 };
  const sent = [];
  const table = fakeTable({
    store, access,
    host: { files: { replace: async (id, file) => { sent.push([id, file]); return replaced; } } },
    replaceDialog: { open: async (_target, send) => { await send("the file"); return true; } },
  });
  await Table.prototype.replaceFile.call(table, store.get("map-1"));
  assert.deepEqual(sent, [["map-1", "the file"]]);
  settle();
  // The broadcast reaches the GM as well, after the answer.
  store.apply({ type: "object.upserted", object: { ...replaced } });
  settle();

  const [before, after] = mounted;
  assert.deepEqual(mounted.map(({ url }) => url), ["/map.webp", "/new.webp"]);
  assert.deepEqual([before.ended, before.overlay.signal.aborted, before.el.parentNode ?? null], [1, true, null]);
  assert.deepEqual([after.ended, after.overlay.signal.aborted, after.heights], [0, false, [500]]);
  assert.notEqual(after.el, before.el);
  assert.equal(overlays.hitAt(store.get("map-1"), 500, 250, false)?.point.id, "port", "the new overlay's points count");
});
