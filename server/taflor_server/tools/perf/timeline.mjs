// The loadtimeline phase of perf.mjs and ffperf.mjs: what happens when during a cold load, from the
// page's side and without changes to the product. A preload script (before any of the page's own
// scripts) records into `window.__timeline` [ms since navigation start, event, detail]:
//
//   ws.new        a WebSocket is made (its path). A second one is a reconnect.
//   ws.open, ws.close (code, clean), ws.error
//   ws.message    a message arrived (its "type" and size)
//   ws.handled    the page parsed that message (SyncClient does so when it acts on it: at once, or
//                 at release() while the socket's events are held)
//   plugins       the plugin loader's crash-loop key (sessionStorage "table.activating"): the
//                 plugins being imported or activated, "" when none
//   dom, load     DOMContentLoaded and the load event
//   client        #table-root.tableClient is set (Table.start with the config's debug flag)
//   objects       the first element with data-object-id is in the document
//   frame.first   the first animation frame, frame.gap a gap of more than 40 ms between two (its
//                 length), for the first 2 s
//   paint         the browser's paint entries (first-paint, first-contentful-paint)
//   js, long      a callback that ran 1 ms or more ("long": more than 30 ms), logged when it
//                 started: its kind, function and length. Timed are timers, animation frames, idle
//                 callbacks, event listeners, Resize-, Mutation- and IntersectionObserver callbacks,
//                 queueMicrotask and promise reactions added by then/catch/finally. Only the
//                 outermost callback is logged, with what it runs inside it. Not timed: module
//                 top levels, the continuations of await, and on... handler properties.
//   gl            a canvas asked for a WebGL context: the kind, whether it got one, how long it took
//   console       a console.warn or console.error call: its first words and how long it took
//   ready         the load probe's first rendered state (LOAD_PROBE in the tools)
//   resource      a fetch other than a script (an image, media, style, font, data): its type and
//                 file, logged when it finished. Scripts only from a vendor dir (three.js and its
//                 loaders), with "fetch" when they were requested
//   animations    at the end: the running animations by name and the target's class, counted
//   3d            at the end: "off" when the table turned 3D off (.is-without-3d), otherwise "on"

/** The preload script, as a function declaration (BiDi script.addPreloadScript; CDP wraps it). */
export const TIMELINE = `() => {
  const events = (window.__timeline = []);
  const now = () => Math.round(performance.now() * 10) / 10;
  const log = (event, detail = "") => events.push([now(), event, detail]);
  const parse = JSON.parse;
  // Message texts seen on a socket, until the page parses them.
  const pending = new Map();
  JSON.parse = function (text, ...rest) {
    if (typeof text === "string" && pending.has(text)) {
      log("ws.handled", pending.get(text));
      pending.delete(text);
    }
    return parse.call(this, text, ...rest);
  };
  const Native = window.WebSocket;
  window.WebSocket = new Proxy(Native, {
    construct(target, args) {
      const socket = Reflect.construct(target, args);
      let path = String(args[0]);
      try {
        path = new URL(path, location.href).pathname;
      } catch {}
      log("ws.new", path);
      socket.addEventListener("open", () => log("ws.open"));
      socket.addEventListener("error", () => log("ws.error"));
      socket.addEventListener("close", (event) => log("ws.close", event.code + (event.wasClean ? " clean" : " unclean")));
      socket.addEventListener("message", (event) => {
        let type = "?";
        try {
          type = parse(event.data)?.type ?? "?";
        } catch {}
        const detail = type + " " + (event.data?.length ?? 0) + " B";
        log("ws.message", detail);
        if (typeof event.data === "string") pending.set(event.data, type);
      });
      return socket;
    },
  });
  const { setItem, removeItem } = Storage.prototype;
  Storage.prototype.setItem = function (key, value) {
    if (key === "table.activating") log("plugins", String(value));
    return setItem.call(this, key, value);
  };
  Storage.prototype.removeItem = function (key) {
    if (key === "table.activating") log("plugins", "");
    return removeItem.call(this, key);
  };
  // Callbacks by kind and function: one wrapper each, so a function used for two kinds is
  // logged under each of them.
  const wrappers = new Map();
  let depth = 0;
  const time = (kind, fn) => {
    if (typeof fn !== "function") return fn;
    let byFunction = wrappers.get(kind);
    if (!byFunction) wrappers.set(kind, (byFunction = new WeakMap()));
    if (!byFunction.has(fn)) {
      byFunction.set(fn, function (...args) {
        const outermost = depth === 0;
        depth += 1;
        const start = performance.now();
        try {
          return fn.apply(this, args);
        } finally {
          depth -= 1;
          const length = performance.now() - start;
          if (outermost && length >= 1) {
            const name = fn.name || String(fn).replace(/\\s+/g, " ").slice(0, 80);
            events.push([Math.round(start * 10) / 10, length > 30 ? "long" : "js", kind + " " + name + " " + Math.round(length * 10) / 10 + " ms"]);
          }
        }
      });
    }
    return byFunction.get(fn);
  };
  const wrapped = (kind, fn) => (typeof fn === "function" && wrappers.get(kind)?.get(fn)) || fn;
  for (const [name, kind] of [["setTimeout", "timer"], ["setInterval", "interval"], ["requestAnimationFrame", "frame"], ["requestIdleCallback", "idle"], ["queueMicrotask", "microtask"]]) {
    const native = window[name];
    if (native) window[name] = function (fn, ...rest) { return native.call(this, time(kind, fn), ...rest); };
  }
  const { then, finally: finish } = Promise.prototype;
  // finally hands then its own built-in callbacks, synchronously: those pass through untimed, and
  // the callback given to finally is timed under its own name.
  let inFinally = false;
  Promise.prototype.then = function (fulfilled, rejected) {
    if (inFinally) return then.call(this, fulfilled, rejected);
    return then.call(this, time("then", fulfilled), time("then", rejected));
  };
  Promise.prototype.finally = function (callback) {
    inFinally = true;
    try {
      return finish.call(this, time("finally", callback));
    } finally {
      inFinally = false;
    }
  };
  const { getContext } = HTMLCanvasElement.prototype;
  HTMLCanvasElement.prototype.getContext = function (kind, ...rest) {
    if (!/webgl/i.test(String(kind))) return getContext.call(this, kind, ...rest);
    const start = performance.now();
    const context = getContext.call(this, kind, ...rest);
    events.push([Math.round(start * 10) / 10, "gl", kind + " " + (context ? "ok" : "null") + " " + Math.round((performance.now() - start) * 10) / 10 + " ms"]);
    return context;
  };
  for (const level of ["warn", "error"]) {
    const native = console[level];
    console[level] = function (...args) {
      const start = performance.now();
      try {
        return native.apply(this, args);
      } finally {
        const words = args.map((arg) => (typeof arg === "string" ? arg : typeof arg?.message === "string" ? arg.message : typeof arg)).join(" ").slice(0, 80);
        events.push([Math.round(start * 10) / 10, "console", level + " " + words + " " + Math.round((performance.now() - start) * 10) / 10 + " ms"]);
      }
    };
  }
  const { addEventListener, removeEventListener } = EventTarget.prototype;
  EventTarget.prototype.addEventListener = function (type, listener, ...rest) {
    return addEventListener.call(this, type, time("listener " + type, listener), ...rest);
  };
  EventTarget.prototype.removeEventListener = function (type, listener, ...rest) {
    return removeEventListener.call(this, type, wrapped("listener " + type, listener), ...rest);
  };
  for (const [name, kind] of [["ResizeObserver", "resize"], ["MutationObserver", "mutation"], ["IntersectionObserver", "intersection"]]) {
    const Native = window[name];
    if (Native) window[name] = class extends Native { constructor(fn, ...rest) { super(time(kind, fn), ...rest); } };
  }
  const define = Object.defineProperty;
  Object.defineProperty = function (target, key, descriptor) {
    if (key === "tableClient") log("client");
    return define.call(this, target, key, descriptor);
  };
  const objects = new MutationObserver(() => {
    if (!document.querySelector("[data-object-id]")) return;
    log("objects");
    objects.disconnect();
  });
  objects.observe(document, { childList: true, subtree: true });
  let previous = null;
  const frame = (time) => {
    if (previous === null) log("frame.first");
    else if (time - previous > 40) log("frame.gap", Math.round(time - previous) + " ms");
    previous = time;
    if (time < 2000) requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
  document.addEventListener("DOMContentLoaded", () => log("dom"));
  window.addEventListener("load", () => log("load"));
}`;

/** Evaluated after the load: the timeline with the probe's ready time added, as JSON. */
export const TIMELINE_RESULT = `(() => {
  const events = [...(window.__timeline ?? [])];
  const ready = window.__load?.ready;
  if (ready) events.push([Math.round(ready * 10) / 10, "ready", ""]);
  for (const entry of performance.getEntriesByType("paint")) events.push([Math.round(entry.startTime * 10) / 10, "paint", entry.name]);
  for (const entry of performance.getEntriesByType("resource")) {
    const file = entry.name.split("?")[0].split("/").slice(-2).join("/");
    if (entry.initiatorType === "script" || /\\.m?js(\\?|$)/.test(entry.name)) {
      if (!file.startsWith("vendor/")) continue;
      events.push([Math.round(entry.startTime * 10) / 10, "fetch", file]);
    }
    events.push([Math.round(entry.responseEnd * 10) / 10, "resource", entry.initiatorType + " " + file + " " + Math.round(entry.transferSize / 1024) + " KB"]);
  }
  const running = {};
  for (const animation of document.getAnimations?.() ?? []) {
    if (animation.playState !== "running") continue;
    const target = animation.effect?.target;
    const where = target ? (target.getAttribute?.("class") || target.tagName || "?").toString().split(" ")[0] : "?";
    const key = (animation.animationName || animation.id || animation.constructor.name) + " on " + where;
    running[key] = (running[key] ?? 0) + 1;
  }
  const list = Object.entries(running).sort((a, b) => b[1] - a[1]).slice(0, 15).map(([key, count]) => key + " x" + count).join(", ");
  events.push([Math.round(performance.now() * 10) / 10, "animations", list]);
  events.push([Math.round(performance.now() * 10) / 10, "3d", document.querySelector(".is-without-3d") ? "off" : "on"]);
  events.sort((a, b) => a[0] - b[0]);
  return JSON.stringify(events);
})()`;
