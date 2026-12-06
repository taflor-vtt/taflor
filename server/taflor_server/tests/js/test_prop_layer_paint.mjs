// The 3D layer starts in steps, each after a painted frame (S5-R2b): the objects of the first
// state show before the renderer's set-up, the set-up, the tracking of the objects that waited
// and the first draw each come in a task of their own. Nothing that needs the renderer runs
// before it exists; the dice and props that came meanwhile follow it.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.ResizeObserver ??= /** @type {any} */ (class { observe() {} });

// Timers and frames by hand.
let nextTimer = 0;
/** @type {Map<number, {callback: () => void, delay: number}>} */
const timers = new Map();
/** @type {(() => void)[]} */
let frames = [];
Object.assign(globalThis.window, {
  setTimeout: (/** @type {() => void} */ callback, delay = 0) => {
    timers.set(++nextTimer, { callback, delay });
    return nextTimer;
  },
  clearTimeout: (/** @type {number} */ id) => timers.delete(id),
});
globalThis.requestAnimationFrame = (callback) => frames.push(() => callback(0));
/** Run the timers waiting up to `upTo` ms. */
function runTimers(upTo = Infinity) {
  for (const [id, { callback, delay }] of [...timers]) {
    if (delay > upTo) continue;
    timers.delete(id);
    callback();
  }
}
/** The next frame's callbacks (its paint follows them). */
function runFrame() {
  const due = frames;
  frames = [];
  for (const callback of due) callback();
}
/** A painted frame and the task after it. */
async function paint() {
  runFrame();
  runTimers(0);
  await settle();
}
/** Let promise reactions and the vendor imports run. */
const settle = async () => {
  for (let i = 0; i < 20; i++) await new Promise((resolve) => setImmediate(resolve));
};

const { PropLayer } = await import("../../static/table/js/PropLayer.js");
const on = () => {};
const DIE = { id: "d1", kind: "dice:die", data: { data: {} } };

/** A layer whose renderer set-up is recorded instead of run (node has no WebGL). */
function layer() {
  const world = new Element("div");
  world.insertBefore = () => {};
  const objects = new Map([[DIE.id, DIE]]);
  const props = new PropLayer({
    world: /** @type {any} */ (world),
    viewport: /** @type {any} */ (new Element("div")),
    camera: /** @type {any} */ ({ on }),
    store: /** @type {any} */ ({ on, all: () => [...objects.values()], get: (/** @type {string} */ id) => objects.get(id) }),
    before: /** @type {any} */ (new Element("div")),
    poolsBefore: /** @type {any} */ (new Element("div")),
  });
  /** @type {string[]} */
  const log = [];
  props._setup = () => {
    log.push(`setup (three ${props.three ? "loaded" : "missing"})`);
    props.renderer = /** @type {any} */ ({});
    const entries = new Map();
    props.dice = /** @type {any} */ ({
      entries,
      track(/** @type {any} */ object) {
        entries.set(object.id, object);
        log.push(`die ${object.id}`);
      },
      expect() {},
    });
  };
  // The draw itself needs WebGL: recorded when it would happen.
  const render = props._render;
  props._render = () => {
    if (props._drawing) log.push("draw");
    render.call({ ...props, renderer: null });
  };
  return { props, log };
}

test("three.js loads at the first die; set-up, tracking and first draw each follow a painted frame", async () => {
  timers.clear();
  frames = [];
  const { props, log } = layer();
  props.track(/** @type {any} */ (DIE));
  await settle();
  // three.js is there, the frame not yet: nothing that needs the renderer has run.
  assert.equal(frames.length, 1);
  assert.deepEqual(log, []);
  assert.equal(props.three, null);
  assert.equal(props.dice, null);
  // The frame's callbacks run before its paint: still nothing.
  runFrame();
  await settle();
  assert.deepEqual(log, []);
  // The task after the frame: the set-up alone.
  runTimers(0);
  await settle();
  assert.deepEqual(log, ["setup (three loaded)"]);
  assert.equal(timers.size, 1, "the first frame's fallback is cleared, the second's waits");
  // After the next frame: the die that waited.
  await paint();
  assert.deepEqual(log, ["setup (three loaded)", "die d1"]);
  // After the next: the first draw, in the frame after.
  await paint();
  assert.deepEqual(log, ["setup (three loaded)", "die d1"]);
  runFrame();
  assert.deepEqual(log, ["setup (three loaded)", "die d1", "draw"]);
  assert.equal(timers.size, 0);
  // Started: a later die is tracked at once.
  props.track(/** @type {any} */ ({ ...DIE, id: "d2" }));
  assert.deepEqual(log.at(-1), "die d2");
});

test("without a frame in time, or on a hidden page, the renderer doesn't wait for one", async () => {
  {
    timers.clear();
    frames = [];
    const { props, log } = layer();
    props.track(/** @type {any} */ (DIE));
    await settle();
    // No frame comes: the fallbacks go on, one step each.
    for (let step = 0; step < 3; step++) {
      runTimers();
      await settle();
    }
    assert.deepEqual(log, ["setup (three loaded)", "die d1"]);
    // The draw is a frame's, whenever it comes.
    runFrame();
    assert.deepEqual(log, ["setup (three loaded)", "die d1", "draw"]);
    // The late frames find it done.
    runFrame();
    runTimers();
    await settle();
    assert.deepEqual(log, ["setup (three loaded)", "die d1", "draw"]);
  }
  {
    timers.clear();
    frames = [];
    const { props, log } = layer();
    document.visibilityState = "hidden";
    try {
      props.track(/** @type {any} */ (DIE));
      await settle();
    } finally {
      document.visibilityState = "visible";
    }
    // A hidden page draws in its next frame, once it is shown.
    assert.deepEqual(log, ["setup (three loaded)", "die d1"]);
    runFrame();
    assert.deepEqual(log, ["setup (three loaded)", "die d1", "draw"]);
  }
});

test("without WebGL the set-up fails after the frame too, once, and the props stay boxes", async () => {
  timers.clear();
  frames = [];
  const { props, log } = layer();
  props._setup = () => {
    log.push("setup");
    throw new Error("Error creating WebGL context.");
  };
  const warn = console.warn;
  /** @type {unknown[][]} */
  const warnings = [];
  console.warn = (...args) => warnings.push(args);
  try {
    props.track(/** @type {any} */ (DIE));
    await settle();
    assert.deepEqual(log, [], "not before the frame");
    runFrame();
    runTimers(0);
    await settle();
    assert.deepEqual(log, ["setup"]);
    assert.ok(props.world.classList.contains("is-without-3d"));
    assert.equal(warnings.length, 1);
    // Nothing half set up: a later prop or die doesn't reach for the missing scene.
    assert.equal(props.three, null);
    assert.equal(props.dice, null);
    props.track(/** @type {any} */ ({ ...DIE, id: "d2" }));
    await settle();
    assert.deepEqual(log, ["setup"]);
    assert.equal(warnings.length, 1, "said once");
  } finally {
    console.warn = warn;
  }
});

const THREE = await import("../../static/table/js/vendor/three-0.169.0.module.min.js");
const { propLibrary } = await import("../../static/table/js/props/library.js");

/**
 * A layer over a small store with the events the layer listens to: removing an object (a
 * deletion, or for a player the GM hiding it) and making it again (`ObjectStore.remake`) emit
 * `removed` and `added` as the real store does.
 */
function propLayer() {
  /** @type {Map<string, Set<(payload: any) => void>>} */
  const listeners = new Map();
  /** @type {Map<string, any>} */
  const objects = new Map();
  const store = {
    on: (/** @type {string} */ event, /** @type {(payload: any) => void} */ fn) => {
      if (!listeners.has(event)) listeners.set(event, new Set());
      listeners.get(event)?.add(fn);
    },
    emit: (/** @type {string} */ event, /** @type {any} */ payload) => {
      for (const fn of listeners.get(event) ?? []) fn(payload);
    },
    get: (/** @type {string} */ id) => objects.get(id),
    all: () => [...objects.values()],
    add(/** @type {any} */ object) {
      objects.set(object.id, object);
      store.emit("added", object);
    },
    remove(/** @type {string} */ id) {
      const object = objects.get(id);
      objects.delete(id);
      store.emit("removed", object);
    },
  };
  const world = new Element("div");
  world.insertBefore = () => {};
  const props = new PropLayer({
    world: /** @type {any} */ (world),
    viewport: /** @type {any} */ (new Element("div")),
    camera: /** @type {any} */ ({ on, viewRect: () => ({ x: -1000, y: -1000, width: 2000, height: 2000 }) }),
    store: /** @type {any} */ (store),
    before: /** @type {any} */ (new Element("div")),
    poolsBefore: /** @type {any} */ (new Element("div")),
  });
  props._setup = () => {
    props.renderer = /** @type {any} */ ({});
    props.scene = new THREE.Scene();
    props.dice = /** @type {any} */ ({ entries: new Map(), track() {}, untrack() {}, expect() {} });
  };
  props._render = () => {};
  return { props, store };
}
const LANTERN = { identifier: "lantern", name: "Lantern", model_url: null, procedural: "lantern", preview_url: null, size: 0.12, light: null, credit: null };
/** @param {string} id */
const prop = (id) => ({ id, kind: "prop", data: { x: 0, y: 0, width: 64, height: 64, data: { prop: "lantern" } } });

test("a prop removed, or hidden from a player, between set-up and tracking draws nothing", async () => {
  timers.clear();
  frames = [];
  propLibrary.set({ lantern: LANTERN });
  const { props, store } = propLayer();
  store.add(prop("p1"));
  store.add(prop("p2"));
  await settle();
  await paint();
  // Set up; the props wait for the next frame. Meanwhile p1 is deleted, and the GM hides p2,
  // which reaches a player as a deletion.
  assert.ok(props.three);
  assert.equal(props.entries.size, 0);
  store.remove("p1");
  store.remove("p2");
  await paint();
  assert.equal(props.entries.size, 0, "no mesh for a prop that is gone");
  assert.equal(props.scene.children.length, 0);
});

test("a prop made again between set-up and tracking is drawn from its new object only", async () => {
  timers.clear();
  frames = [];
  propLibrary.set({ lantern: LANTERN });
  const { props, store } = propLayer();
  const old = prop("p1");
  store.add(old);
  await settle();
  await paint();
  // ObjectStore.remake: removed, then added as a new object of the same data.
  store.remove("p1");
  const remade = prop("p1");
  store.add(remade);
  await paint();
  assert.equal(props.entries.size, 1);
  assert.equal(props.entries.get("p1")?.object, remade);
  assert.equal(props.scene.children.length, 1, "one mesh, not one per object");
});

test("a prop removed while three.js still loads draws nothing either", async () => {
  timers.clear();
  frames = [];
  propLibrary.set({ lantern: LANTERN });
  const { props, store } = propLayer();
  store.add(prop("p1"));
  store.remove("p1");
  await settle();
  await paint();
  await paint();
  assert.ok(props.three);
  assert.equal(props.entries.size, 0);
});
