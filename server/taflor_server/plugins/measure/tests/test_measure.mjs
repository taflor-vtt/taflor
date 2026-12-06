// measure, the first bundled kind plugin (SPEC §7.16 row 8, D21): the kind `measure:measure` with
// its browser half, its table parts through the core-only `attach(table)` and its offline rules.
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);

// A small DOM for the bar and the objects (the core tests' shim).
await import("../../../tests/js/dom.mjs");
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { kindDef } = await import("../../../static/table/js/objects/registry.js");
const { fakeTable, fakeStore } = await import("../../../../../testkit/src/table.js");
const { carriedPatch } = await import("../../../static/table/js/objects/grid.js");
const { OfflineSync } = await import("../../../static/table/js/OfflineSync.js");
const { boxForEnd, MEASURE_KIND, MEASURE_NAME, readMeasure } = await import("../measure.js");
const { MeasureObject } = await import("../MeasureObject.js");

const line = (fields = {}) => ({
  id: "m1", kind: MEASURE_KIND, name: "Measure", x: 0, y: -4, width: 320, height: 8, rotation: 0, z: 1,
  layer: "objects", hidden: false, locked: false, controlled_by: [], data: { shape: "line", color: "#e8b04a" }, ...fields,
});

test("the manifest is valid and declares the kind with its data schema", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  // The manifest declares the kind by its short name.
  const spec = manifest.contributes.objectKinds[MEASURE_NAME];
  assert.equal(spec.layer, "objects");
  assert.ok(existsSync(join(dir, spec.dataSchema)));
});

test("the kind registers as measure:measure with its browser half, and goes with the plugin", async () => {
  assert.deepEqual([MEASURE_NAME, MEASURE_KIND], ["measure", "measure:measure"]);
  // Without the plugin the core has no measure kind: the fallback object.
  assert.equal(kindDef(MEASURE_KIND).Class, null);
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    const bundled = { ...manifest, bundled: true };
    assertRegisteredAsDeclared(registries, bundled);
    assertOwnNamespace({ registries, calls: mounted.sync.calls }, bundled);
    const kind = kindDef(MEASURE_KIND);
    assert.equal(registries.registry("objectKinds").owner(MEASURE_KIND), "measure");
    assert.equal(registries.registry("objectKinds").has(MEASURE_NAME), false, "a bare kind is the core's");
    assert.equal(kind.Class, MeasureObject);
    assert.deepEqual([kind.layer, kind.layerFixed, kind.guides, kind.carried?.keepsSize], ["objects", true, false, true]);
    const object = new MeasureObject(line());
    // The manifest's `maxSize: null` and `fixedSize: false`, merged in: no maximum.
    assert.deepEqual([kind.minSize(object), kind.maxSize(object), kind.fixedSize(object), kind.frame(object)], [8, Infinity, false, false]);
    assert.equal(object.content.classList.contains("table-measure"), true);
    // Its end handle: the pointer sets the extent, the origin stays; other roles aren't its own.
    const drag = kind.dragHandle(object, "measure-end");
    const to = { x: 0, y: 200 };
    assert.deepEqual(drag?.(to), boxForEnd(object.serializeTransform(), readMeasure(object.data.data), to));
    assert.equal(kind.dragHandle(object, "rotate"), null);
    // Carried by a battlemap like a measure (`{keepsSize: true}`, the server's METRIC_KINDS):
    // scaled with the grid's size, never rounded to cells; a token is sized to one cell.
    const map = { id: "bm", kind: "map", layer: "map", x: -500, y: -500, width: 1000, height: 1000, rotation: 0, data: { grid: { enabled: true, size: 100, offsetX: 0, offsetY: 0 } } };
    const after = { ...map, width: 2000, height: 2000, data: { grid: { enabled: true, size: 200, offsetX: 0, offsetY: 0 } } };
    const carried = carriedPatch(line({ x: 0, y: 0, width: 130, height: 8 }), map, after);
    assert.deepEqual([carried.width, carried.height], [260, 16]);
    // Offline: made on the objects layer, never moved off it.
    const offline = kind.offline;
    assert.deepEqual(offline?.create?.({ x: 1 }, { is_gm: true }), { x: 1, layer: "objects" });
    assert.equal(/** @type {any} */ (offline?.create?.({ layer: "map" }, { is_gm: true })).refused.code, "payload.invalid");
    assert.equal(offline?.refuse?.(line(), { layer: "tokens" }), "measures lie on the objects layer");
    assert.equal(offline?.refuse?.(line(), { x: 4 }), null);
  } finally {
    await mounted.unmount();
  }
  assert.equal(kindDef(MEASURE_KIND).Class, null, "unmounted: the fallback again");
});

test("a handle's drag that throws counts against the plugin and moves nothing", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    const object = new MeasureObject(line({ data: { shape: "line", color: "#e8b04a" } }));
    // A broken object (no transform): the plugin's own code throws in its drag.
    const broken = Object.assign(Object.create(MeasureObject.prototype), { data: object.data, serializeTransform() { throw new Error("no box"); } });
    assert.equal(kindDef(MEASURE_KIND).dragHandle(broken, "measure-end"), null);
    const errors = mounted.logged.filter(([level]) => level === "error").map((entry) => entry.slice(1).map(String).join(" "));
    assert.ok(errors.some((one) => one.includes("dragHandle") && one.includes("no box")), "reported as the plugin's error");
    assert.equal(mounted.state, "active", "one error is within its budget");
  } finally {
    await mounted.unmount();
  }
});

test("offline, through the kind's rules: on the objects layer only; the general checks still run", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  // OfflineSync answers on the next tick: real timers instead of the DOM shim's.
  const shimTimeout = window.setTimeout;
  window.setTimeout = /** @type {any} */ ((/** @type {() => void} */ run, /** @type {number} */ ms) => setTimeout(run, ms));
  try {
    const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
    const player = { user_id: 2, is_gm: false };
    const own = line({ id: "own", controlled_by: [2] });
    const sync = new OfflineSync({ table: { id: 1 }, me: player, objects: [structuredClone(own)] });
    /** @type {any[]} */
    const errors = [];
    sync.on("message", (message) => message.type === "error" && errors.push(message));
    const made = await sync.create(MEASURE_KIND, { x: 0, y: 0, width: 128, height: 8, data: { shape: "line", color: "#e8b04a" } });
    assert.equal(sync.objects.get(/** @type {string} */ (made))?.layer, "objects", "without a layer: on the objects layer");
    assert.equal(await sync.create(MEASURE_KIND, { layer: "map", x: 0, y: 0, width: 128, height: 8 }), null);
    await settle();
    assert.deepEqual(errors.map((error) => [error.code, error.message]), [["payload.invalid", "measures lie on the objects layer"]]);
    // A player: the general checks first (the layer and the lock are the GM's), their data passes.
    errors.length = 0;
    sync.update("own", { layer: "tokens" });
    sync.update("own", { locked: true });
    sync.update("own", { data: { shape: "circle", color: "#e8b04a" } });
    await settle();
    assert.deepEqual(errors.map((error) => error.code), ["role.denied", "role.denied"]);
    assert.deepEqual([sync.objects.get("own")?.layer, sync.objects.get("own")?.locked, sync.objects.get("own")?.data.shape], ["objects", false, "circle"]);
    // The GM may move objects between layers, but a measure the kind keeps on its own.
    const gm = new OfflineSync({ table: { id: 1 }, objects: [structuredClone(own)] });
    /** @type {any[]} */
    const refused = [];
    gm.on("message", (message) => message.type === "error" && refused.push([message.code, message.message]));
    gm.update("own", { layer: "tokens" });
    gm.update("own", { x: 40, data: { shape: "rect", color: "#e8b04a" } });
    await settle();
    assert.deepEqual(refused, [["payload.invalid", "measures lie on the objects layer"]]);
    assert.deepEqual([gm.objects.get("own")?.layer, gm.objects.get("own")?.x, gm.objects.get("own")?.data.shape], ["objects", 40, "rect"]);
  } finally {
    window.setTimeout = shimTimeout;
    await mounted.unmount();
  }
});

/** A viewport stand-in: its classes, pointer capture and listeners (which `fire` calls). */
function fakeViewport() {
  /** @type {Map<string, Function[]>} */
  const listeners = new Map();
  const classes = new Set();
  const captured = new Set();
  return {
    classList: {
      toggle: (/** @type {string} */ name, /** @type {boolean} */ on) => (on ? classes.add(name) : classes.delete(name)),
      contains: (/** @type {string} */ name) => classes.has(name),
      add: (/** @type {string} */ name) => classes.add(name),
      remove: (/** @type {string} */ name) => classes.delete(name),
    },
    setPointerCapture: (/** @type {number} */ id) => captured.add(id),
    releasePointerCapture: (/** @type {number} */ id) => captured.delete(id),
    hasPointerCapture: (/** @type {number} */ id) => captured.has(id),
    addEventListener: (/** @type {string} */ type, /** @type {Function} */ fn) => listeners.set(type, [...(listeners.get(type) ?? []), fn]),
    removeEventListener: (/** @type {string} */ type, /** @type {Function} */ fn) => listeners.set(type, (listeners.get(type) ?? []).filter((one) => one !== fn)),
    fire: (/** @type {string} */ type, /** @type {any} */ event) => (listeners.get(type) ?? []).forEach((fn) => fn(event)),
    listening: (/** @type {string} */ type) => (listeners.get(type) ?? []).length,
    focus() {},
    contains: (/** @type {unknown} */ node) => node === "on the table",
  };
}

/** A pointer event on the table. @param {Record<string, any>} [fields] */
const pointer = (fields = {}) => ({
  type: "pointerdown", pointerId: 1, isPrimary: true, pointerType: "mouse", button: 0, buttons: 1, clientX: 0, clientY: 0,
  shiftKey: false, altKey: false, ctrlKey: false, metaKey: false, target: { closest: () => null }, defaultPrevented: false,
  preventDefault() { this.defaultPrevented = true; }, ...fields,
});

/** A key on the table. @param {string} key */
const keyDown = (key) => ({ key, code: `Key${key.toUpperCase()}`, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false,
  defaultPrevented: false, target: null, preventDefault() { this.defaultPrevented = true; } });

/**
 * A GM's table with the plugin started into its tool chain and mount points and attached, as on
 * the page: what its ruler drew (`lines`), sent (`sent`) and created, its window listeners.
 */
async function attachedTable() {
  /** @type {[string, ...any[]][]} */
  const lines = [];
  /** @type {[string, ...any[]][]} */
  const sent = [];
  /** @type {Map<string, Function>} */
  const windowListeners = new Map();
  const shim = { add: window.addEventListener, remove: window.removeEventListener };
  window.addEventListener = /** @type {any} */ ((/** @type {string} */ type, /** @type {Function} */ fn) => windowListeners.set(type, fn));
  window.removeEventListener = /** @type {any} */ ((/** @type {string} */ type, /** @type {Function} */ fn) => windowListeners.get(type) === fn && windowListeners.delete(type));
  const store = fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 } });
  const viewport = fakeViewport();
  const overlay = document.createElement("div");
  const table = fakeTable({
    store,
    overlay,
    viewport,
    sync: {
      create: (/** @type {any[]} */ ...args) => sent.push(["create", ...args]),
      update() {}, delete() {},
      ruler: (/** @type {any[]} */ ...args) => sent.push(["ruler", ...args]),
      rulerClear: () => sent.push(["rulerClear"]),
    },
    rulers: {
      show: (/** @type {any[]} */ ...args) => lines.push(["show", ...args]),
      offerKeep: (/** @type {string} */ key, /** @type {() => void} */ keep) => lines.push(["offerKeep", key, keep]),
      fade: (/** @type {any[]} */ ...args) => lines.push(["fade", ...args]),
      remove: (/** @type {any[]} */ ...args) => lines.push(["remove", ...args]),
      objects: () => [],
    },
    // The core's tools before the ruler, idle (a read-only table cancels them).
    transformer: { isActive: false, cancel() {} },
    marquee: { active: false, drop() {} },
    taps: { press: null, trackTap() {}, cancelLongPress() {}, startLongPress() {} },
    mapPanel: { fitting: false, handlePointerDown: () => false, cancelFit() {} },
    touch: { touching: false },
  });
  table.camera.isPanning = false;
  table.tools.applyAccess(table.access);
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries, tools: table.tools, mounts: table.mounts });
  table._attachKinds();
  const restore = async () => {
    await mounted.unmount();
    window.addEventListener = shim.add;
    window.removeEventListener = shim.remove;
  };
  return { table, mounted, viewport, overlay, lines, sent, windowListeners, restore };
}

test("attached to a table: the bar in the overlay, the Add entry; detached: gone", async () => {
  const { table, overlay, sent, restore } = await attachedTable();
  try {
    assert.equal(overlay.children.length, 1, "the bar lies in the overlay");
    const entry = table.mounts.addEntries().find((one) => one.id === "measure:measure");
    assert.equal(entry?.owner, "measure");
    assert.equal(entry?.def.when(table.access), true);
    entry?.def.run({ x: 10, y: 20 });
    const [, kind, props] = sent.find(([what]) => what === "create") ?? [];
    assert.equal(kind, MEASURE_KIND);
    assert.deepEqual([props.x, props.width, props.height, props.data], [10, 256, 8, { shape: "line", color: "#e8b04a" }], "four cells of 64 px off the maps");
  } finally {
    await restore();
  }
  assert.equal(overlay.children.length, 0, "detached: the bar is gone");
  assert.equal(table.mounts.addEntries().some((one) => one.id === "measure:measure"), false);
});

test("the ruler: a drawing tool after the grid fit, with its HUD button and key M (S4-E9a)", async () => {
  const { table, viewport, lines, sent, windowListeners, restore } = await attachedTable();
  try {
    const tools = table.tools;
    assert.deepEqual(tools.list().filter((one) => one.def.slot === "draw").map((one) => [one.id, one.owner]), [["map", "core"], ["measure:ruler", "measure"]]);
    const button = table.mounts.hudButtons().find((one) => one.id === "measure:ruler");
    assert.deepEqual([button?.owner, button?.def.group, button?.def.icon, button?.def.label], ["measure", "tools", "ruler", "Measure distances (M)"]);
    assert.equal(button?.def.gate?.(table.access), true);

    // Off, a press is not the ruler's; M turns it on (the button shows it), M again off.
    const ruler = tools.list().find((one) => one.id === "measure:ruler")?.def;
    assert.equal(ruler?.pointerDown?.(/** @type {any} */ (pointer()), { x: 0, y: 0 }), false, "the ruler is off: the press goes on");
    assert.equal(viewport.listening("pointermove"), 0);
    const m = keyDown("m");
    assert.equal(tools.keyDown(/** @type {any} */ (m)), true);
    assert.deepEqual([tools.active, button?.def.toggle?.(), viewport.classList.contains("is-measuring"), m.defaultPrevented], ["measure:ruler", true, true, true]);
    tools.keyDown(/** @type {any} */ (keyDown("M")));
    assert.deepEqual([tools.active, viewport.classList.contains("is-measuring")], [null, false]);

    // On: a left drag measures, in the user's colour; Alt on release keeps it as a measure.
    button?.def.run?.();
    assert.equal(tools.active, "measure:ruler");
    const press = pointer({ clientX: 0, clientY: 0 });
    assert.equal(tools.pointerDown(/** @type {any} */ (press), { x: 0, y: 0 }), true);
    assert.equal(press.defaultPrevented, true);
    assert.equal(viewport.hasPointerCapture(1), true);
    viewport.fire("pointermove", pointer({ type: "pointermove", clientX: 100, clientY: 0 }));
    assert.deepEqual(lines.at(-1), ["show", "local", { from: { x: 0, y: 0 }, to: { x: 100, y: 0 }, by: 1 }]);
    viewport.fire("pointerup", pointer({ type: "pointerup", clientX: 100, clientY: 0, buttons: 0, altKey: true }));
    assert.equal(viewport.hasPointerCapture(1), false);
    const created = sent.filter(([what]) => what === "create");
    assert.deepEqual(created.map(([, kind, props]) => [kind, props.width, props.rotation]), [[MEASURE_KIND, 100, 0]]);
    assert.ok(sent.some(([what]) => what === "rulerClear"), "the others' line goes");
    // Without Alt the line stays a moment with its keep button.
    tools.pointerDown(/** @type {any} */ (pointer()), { x: 0, y: 0 });
    viewport.fire("pointermove", pointer({ type: "pointermove", clientX: 0, clientY: 50 }));
    viewport.fire("pointerup", pointer({ type: "pointerup", clientX: 0, clientY: 50, buttons: 0 }));
    const offer = lines.find(([what]) => what === "offerKeep");
    assert.equal(offer?.[1], "local");
    offer?.[2]();
    assert.equal(sent.filter(([what]) => what === "create").length, 2, "the keep button made the second");

    // While measuring every press is the ruler's: a right click cancels, and opens no menu.
    tools.pointerDown(/** @type {any} */ (pointer()), { x: 0, y: 0 });
    viewport.fire("pointermove", pointer({ type: "pointermove", clientX: 30, clientY: 0 }));
    assert.equal(tools.pointerDown(/** @type {any} */ (pointer({ button: 2, pointerId: 1 })), { x: 0, y: 0 }), true);
    assert.equal(viewport.hasPointerCapture(1), false, "cancelled");
    const menu = { target: "on the table", defaultPrevented: false, propagation: true, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.propagation = false; } };
    windowListeners.get("contextmenu")?.(menu);
    assert.deepEqual([menu.defaultPrevented, menu.propagation], [true, false], "the table's menu stays shut");
    // A primary pointer of another type (a finger while the mouse measures) is swallowed: the
    // measurement goes on, none starts with the finger.
    tools.pointerDown(/** @type {any} */ (pointer()), { x: 0, y: 0 });
    viewport.fire("pointermove", pointer({ type: "pointermove", clientX: 40, clientY: 0 }));
    const finger = pointer({ pointerId: 2, isPrimary: true, pointerType: "touch", clientX: 300 });
    windowListeners.get("pointerdown")?.(finger);
    assert.equal(tools.pointerDown(/** @type {any} */ (finger), { x: 300, y: 0 }), true, "the ruler takes it");
    assert.deepEqual([viewport.hasPointerCapture(1), viewport.hasPointerCapture(2)], [true, false], "the mouse still measures");
    viewport.fire("pointermove", pointer({ type: "pointermove", clientX: 60, clientY: 0 }));
    assert.deepEqual(lines.at(-1), ["show", "local", { from: { x: 0, y: 0 }, to: { x: 60, y: 0 }, by: 1 }]);
    // Another finger cancels (it becomes a pinch before the table sees it).
    windowListeners.get("pointerdown")?.(pointer({ pointerId: 3, isPrimary: false, pointerType: "touch" }));
    assert.equal(viewport.hasPointerCapture(1), false);
    assert.equal(windowListeners.has("pointerdown"), false, "its window listener goes with the measurement");

    // Space held: the press pans (the core's), the ruler leaves it.
    viewport.classList.add("is-space-held");
    assert.equal(ruler?.pointerDown?.(/** @type {any} */ (pointer()), { x: 0, y: 0 }), false);
    viewport.classList.remove("is-space-held");

    // Escape: the measurement, then the ruler, then nothing of the ruler's.
    tools.pointerDown(/** @type {any} */ (pointer()), { x: 0, y: 0 });
    const escape = () => tools.escape(/** @type {any} */ (keyDown("Escape")));
    assert.equal(escape(), true);
    assert.deepEqual([viewport.hasPointerCapture(1), tools.active], [false, "measure:ruler"]);
    assert.equal(escape(), true);
    assert.equal(tools.active, null);

    // A read-only table: the ruler goes off and stays off, its button hides.
    button?.def.run?.();
    table.access.setLocked(true);
    tools.applyAccess(table.access);
    assert.equal(tools.active, null);
    assert.equal(tools.keyDown(/** @type {any} */ (keyDown("m"))), false);
    assert.equal(button?.def.gate?.(table.access), false);
    table.access.setLocked(false);
    tools.applyAccess(table.access);
    button?.def.run?.();
  } finally {
    await restore();
  }
  // Without the plugin: no ruler in the chain, no button; an active ruler went off first.
  assert.equal(table.tools.list().some((one) => one.id === "measure:ruler"), false);
  assert.equal(table.mounts.hudButtons().some((one) => one.id === "measure:ruler"), false);
  assert.equal(viewport.classList.contains("is-measuring"), false);
  assert.equal(windowListeners.has("contextmenu"), false);
});
