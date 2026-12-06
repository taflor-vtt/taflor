// timeline.mjs (tools/perf, the preload script of the loadtimeline phase): run in a vm context with
// stand-ins for the browser's globals, so the wrappers stay honest without a browser.
import assert from "node:assert/strict";
import { test } from "node:test";
import vm from "node:vm";

import { TIMELINE, TIMELINE_RESULT } from "../../tools/perf/timeline.mjs";

/** Runs for at least `ms` ms (the wrappers measure with performance.now()). */
const busy = (ms) => {
  const end = performance.now() + ms;
  while (performance.now() < end);
};

/**
 * A page: the preload script run in a context with the browser's globals it touches. The script
 * patches prototypes, so the context has its own EventTarget class, and Promise, JSON and Object
 * are the context's own, never this process's.
 */
function page() {
  const frames = [];
  class EventTarget extends globalThis.EventTarget {}
  class Storage {
    setItem() {}
    removeItem() {}
  }
  class Observer {
    constructor(callback) {
      this.callback = callback;
    }
    observe() {}
    disconnect() {}
  }
  class WebSocket extends EventTarget {
    constructor(url) {
      super();
      this.url = url;
    }
  }
  const document = Object.assign(new EventTarget(), { querySelector: () => null, getAnimations: () => [] });
  const window = new EventTarget();
  const context = {
    EventTarget,
    Event,
    MessageEvent,
    URL,
    Storage,
    WebSocket,
    ResizeObserver: class extends Observer {},
    MutationObserver: class extends Observer {},
    IntersectionObserver: class extends Observer {},
    HTMLCanvasElement: class {
      getContext(kind) {
        return kind === "2d" ? {} : null;
      }
    },
    console: { warn() {}, error() {} },
    performance: { now: () => performance.now(), getEntriesByType: () => [] },
    setTimeout,
    setInterval,
    queueMicrotask,
    requestAnimationFrame: (callback) => frames.push(callback),
    document,
    location: { href: "http://127.0.0.1/table/1/" },
    sessionStorage: new Storage(),
  };
  context.window = context;
  // The window's listeners go through the (patched) prototype, as in a browser.
  context.addEventListener = (...args) => window.addEventListener(...args);
  vm.createContext(context);
  vm.runInContext(`(${TIMELINE})()`, context);
  const events = () => JSON.parse(vm.runInContext(TIMELINE_RESULT, context));
  return { context, document, frames, events, run: (code) => vm.runInContext(code, context) };
}

const named = (events, kind) => events.filter(([, event]) => event === kind).map(([, , detail]) => detail);

test("a listener keeps `this`, dedupes, can be removed with the original function, handleEvent objects pass", () => {
  const { context } = page();
  const target = new context.EventTarget();
  const seen = [];
  function listener() {
    seen.push(this);
  }
  target.addEventListener("ping", listener);
  target.addEventListener("ping", listener);
  target.dispatchEvent(new Event("ping"));
  assert.deepEqual(seen, [target]);
  target.removeEventListener("ping", listener);
  target.dispatchEvent(new Event("ping"));
  assert.equal(seen.length, 1);
  const object = { calls: 0, handleEvent() { this.calls += 1; } };
  target.addEventListener("ping", object);
  target.dispatchEvent(new Event("ping"));
  assert.equal(object.calls, 1);
});

test("a function used for two kinds is logged under each, over 30 ms as long, from 1 ms as js", async () => {
  const { context, events } = page();
  const target = new context.EventTarget();
  function work(ms) {
    busy(typeof ms === "number" ? ms : 35);
  }
  target.addEventListener("a", work);
  target.addEventListener("b", work);
  target.dispatchEvent(new Event("a"));
  target.dispatchEvent(new Event("b"));
  // Removing it for "b" leaves "a".
  target.removeEventListener("b", work);
  target.dispatchEvent(new Event("b"));
  await new Promise((resolve) => context.setTimeout(() => resolve(work(5)), 0));
  const long = named(events(), "long").map((detail) => detail.replace(/ [\d.]+ ms$/, "")).filter((detail) => detail.startsWith("listener"));
  assert.deepEqual(long, ["listener a work", "listener b work"]);
  // The timer took about 5 ms: logged with its length (as long only on a very busy machine).
  const timer = /^timer \(\) => resolve\(work\(5\)\) [\d.]+ ms$/;
  assert.ok([...named(events(), "js"), ...named(events(), "long")].some((detail) => timer.test(detail)));
});

test("observers, microtasks and promise reactions are timed, and only the outermost callback is logged", async () => {
  const { context, events, run } = page();
  const observer = new context.MutationObserver(function mutated() {
    busy(35);
  });
  assert.ok(observer instanceof context.MutationObserver);
  observer.callback([], observer);
  run("queueMicrotask(function micro() { const end = performance.now() + 35; while (performance.now() < end); })");
  await new Promise((resolve) => setTimeout(resolve, 0));
  await run("Promise.resolve().then(function reacted() { const end = performance.now() + 35; while (performance.now() < end); })");
  await run("Promise.resolve().finally(function settled() { const end = performance.now() + 35; while (performance.now() < end); })");
  // A timer that runs a listener inside it: one entry, the timer's.
  const target = new context.EventTarget();
  target.addEventListener("inner", () => busy(35));
  await new Promise((resolve) => context.setTimeout(function outer() {
    target.dispatchEvent(new Event("inner"));
    resolve();
  }, 0));
  const long = named(events(), "long").map((detail) => detail.replace(/ [\d.]+ ms$/, ""));
  assert.deepEqual(long, ["mutation mutated", "microtask micro", "then reacted", "finally settled", "timer outer"]);
});

test("a throwing callback still throws and is still timed", () => {
  const { context, events } = page();
  const observer = new context.ResizeObserver(function broken() {
    busy(35);
    throw new Error("broken");
  });
  assert.throws(() => observer.callback([], observer), /broken/);
  assert.deepEqual(named(events(), "long").map((detail) => detail.replace(/ [\d.]+ ms$/, "")), ["resize broken"]);
});

test("the socket: made, opened, each message as it arrives and when the page parses it", () => {
  const { context, events, run } = page();
  const socket = new context.WebSocket("/ws/table/1/");
  socket.dispatchEvent(new Event("open"));
  const text = JSON.stringify({ type: "state", objects: [] });
  socket.dispatchEvent(new MessageEvent("message", { data: text }));
  assert.deepEqual(named(events(), "ws.handled"), []);
  // SyncClient parses it when it acts on it: with the page's own JSON.
  run(`JSON.parse(${JSON.stringify(text)})`);
  const kinds = events().map(([, event, detail]) => `${event} ${detail}`.trim()).filter((line) => line.startsWith("ws."));
  assert.deepEqual(kinds, ["ws.new /ws/table/1/", "ws.open", `ws.message state ${text.length} B`, "ws.handled state"]);
});

test("WebGL context requests, console warnings and errors, and whether 3D is off", () => {
  const { context, events, document } = page();
  const canvas = new context.HTMLCanvasElement();
  assert.equal(canvas.getContext("webgl2"), null);
  assert.deepEqual(canvas.getContext("2d"), {});
  context.console.warn("[table] 3D objects cannot be drawn", new Error("Error creating WebGL context."));
  context.console.error(new Error("broken"));
  const lines = events().filter(([, event]) => ["gl", "console", "3d"].includes(event)).map(([, event, detail]) => `${event} ${detail.replace(/ [\d.]+ ms$/, "")}`);
  assert.deepEqual(lines, ["gl webgl2 null", "console warn [table] 3D objects cannot be drawn Error creating WebGL context.", "console error broken", "3d on"]);
  document.querySelector = (selector) => (selector === ".is-without-3d" ? {} : null);
  assert.equal(events().at(-1)[2], "off");
});

test("vendor scripts show when they were requested and when they arrived, other scripts not at all", () => {
  const { context, events } = page();
  const entry = (name, initiatorType, startTime, responseEnd) => ({ name, initiatorType, startTime, responseEnd, transferSize: 2048 });
  context.performance.getEntriesByType = (type) =>
    type === "resource"
      ? [entry("http://127.0.0.1/static/table/js/vendor/three.module.min.js", "other", 100, 140), entry("http://127.0.0.1/static/table/js/Table.js", "script", 10, 20), entry("http://127.0.0.1/media/1/map.jpg", "img", 50, 90)]
      : [];
  const lines = events().filter(([, event]) => ["fetch", "resource"].includes(event)).map(([at, event, detail]) => `${at} ${event} ${detail}`);
  assert.deepEqual(lines, ["90 resource img 1/map.jpg 2 KB", "100 fetch vendor/three.module.min.js", "140 resource other vendor/three.module.min.js 2 KB"]);
});

test("a bound method is timed as a frame callback, listener and promise reaction, under its bound name", async () => {
  const { context, events, frames, run } = page();
  class Loop {
    _tick() {
      busy(35);
    }
  }
  const tick = new Loop()._tick.bind(new Loop());
  context.requestAnimationFrame(tick);
  // frames[0] is the timeline's own frame counter.
  frames.at(-1)(0);
  const target = new context.EventTarget();
  target.addEventListener("move", tick);
  target.dispatchEvent(new Event("move"));
  context.tick = tick;
  await run("Promise.resolve().then(tick)");
  // finally still passes its built-in callbacks to then untimed: only the bound method is logged.
  await run("Promise.resolve().finally(tick)");
  const long = named(events(), "long").map((detail) => detail.replace(/ [\d.]+ ms$/, ""));
  assert.deepEqual(long, ["frame bound _tick", "listener move bound _tick", "then bound _tick", "finally bound _tick"]);
});
