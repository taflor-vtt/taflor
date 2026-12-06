// T24 perf harness: frame times of table pages in headless Chromium (GPU through ANGLE, see --angle).
//
//   node perf.mjs --pages scene,pattern [--base http://127.0.0.1:8124] [--session KEY]
//     [--cookies host=KEY,...] [--player-cookies host=KEY,...] [--tables 1,2] [--seconds 5]
//     [--swiftshader] [--dpr 1] [--rounds 2] [--json out.json] [--loads 5]
//     [--phases load,dicetab,idle,pan,drag,wheel,roll,cursors,census] [--trace] [--eval "js run before measuring"]
//     [--angle default|gl-egl|vulkan|...] (or $CHROME_ANGLE) [--spki <base64 sha256>]
//
// --spki trusts the one TLS key with that SPKI hash (Chrome's --ignore-certificate-errors-spki-list)
// in this browser only: ab.mjs --static prod-h2 passes its self-signed certificate's.
//
// A page spec is `key[~effect+effect][=url]` (effects switched off through localStorage
// `table.effectsOff`); without a url, `scene` and `pattern` are the seeded tables at
// `<base>/<id>/` (--tables). The session cookie of a page is the one --cookies gives for its
// host, else --session (for --base's host); servers on other ports of the same host share
// cookies, so an A/B runs its two servers on two hosts (127.0.0.1, 127.0.0.2).
//
// Every page opens in a fresh browser context, settles 4 s, then each phase runs for --seconds,
// each from the view the page opened with (camera.mjs; the camera goes back there in between):
//   load     --loads fresh navigations (cache off): ms to the first rendered state (the store
//            has the objects and they are in the DOM, the next frame), JS module count and KB
//   dicetab  --loads fresh pages (cache off), each opening Settings → Dice once: ms from the
//            click until the skin swatches in sight are drawn and the 3D picture is rendered
//   loadtimeline  --loads cold loads as in load (only when --phases names it), each with the
//            preload script of timeline.mjs: when the socket opened, its messages arrived and were
//            handled, each plugin started, and the first rendered state, as ffperf.mjs does too
//   loadtrace  --loads cold loads as in load, each traced (only when --phases names it): where
//            the time from navigation start to the first rendered state goes on the page's main
//            thread (self time per trace event), what the CPU profiler sampled there by source
//            (core, plugins, vendor; inside plugins' activate(); in the plugin loader) and when
//            the first and last module arrived; self time per JS function (file:function:line, bundles
//            through their source maps) and the time in plugin code by where it was entered
//   idle     nothing happens
//   pan      middle-button drag in a circle (the camera pans)
//   drag     a hero token is dragged back and forth
//   wheel    zoom in and out (SECONDS × 20 notches, one every 50 ms; ends where it started)
//   roll     a dice tray roll with effects (crit, megacrit) and a toss of a placed die, in turns
//   cursors  a second session (--player-cookies) moves its pointer, so ghost cursors render
//   census   running endless animations whose target is not shown (SPEC §13.4: none allowed)
// Per frame phase: frame intervals (rAF; avg, p50, p95, max, fps), long tasks (count, total ms),
// Performance.getMetrics deltas per second (task, script, layout, style), and with --trace the
// sums of the main-thread paint / layout / style / composite events and of raster on all
// threads, per s. Pages run alternately for --rounds rounds (the order reversed every other
// round), so machine load hits all alike.
import { writeFileSync } from "node:fs";
import { decodeMappings, shortFrame, summariseLoadTrace } from "./loadtrace.mjs";
import { TIMELINE, TIMELINE_RESULT } from "./timeline.mjs";
import { CAMERA_HOME, CAMERA_SETTLE_MS } from "./camera.mjs";
import { sandbox } from "./sandbox.mjs";

const args = process.argv.slice(2);
const option = (name, fallback) => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 ? args[index + 1] : fallback;
};
const BASE = option("base", "http://127.0.0.1:8124");
const SESSION = option("session", "");
/** host=KEY,... → Map host → session key */
const hostKeys = (value) => new Map(value ? value.split(",").map((pair) => pair.split("=")) : []);
const COOKIES = hostKeys(option("cookies", ""));
const PLAYER_COOKIES = hostKeys(option("player-cookies", ""));
const LOADS = Number(option("loads", "5"));
const [SCENE_ID, PATTERN_ID] = option("tables", "1,2").split(",");
const SECONDS = Number(option("seconds", "5"));
const DPR = Number(option("dpr", "1"));
const ROUNDS = Number(option("rounds", "2"));
const PHASES = option("phases", "idle,pan,drag").split(",");
const FRAME_PHASES = new Set(["idle", "pan", "drag", "wheel", "roll", "cursors"]);
const TRACE = args.includes("--trace");
const EVAL = option("eval", "");
const CDP_PORT = Number(option("port", "9367"));
const PAGES = {
  scene: `${BASE}/${SCENE_ID}/`,
  pattern: `${BASE}/${PATTERN_ID}/`,
};
const pages = option("pages", "scene,pattern")
  .split(",")
  .map((name) => {
    // key[~effect+effect][=url]: the effects switched off (table.effectsOff) on this page.
    const at = name.indexOf("=");
    const [head, url0] = at >= 0 ? [name.slice(0, at), name.slice(at + 1)] : [name, null];
    const [key, off = ""] = head.split("~");
    const url = url0 || PAGES[key];
    return { key: off ? `${key}~${off}` : key, url, off: off ? off.split("+") : [] };
  });
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// The ANGLE backend: "default" picks one, which headless on a host without a display may not
// manage (no WebGL); gl-egl or vulkan then reach the GPU. The report names the renderer.
const ANGLE = option("angle", process.env.CHROME_ANGLE || "default");
// A browser of its own (sandbox.mjs): profile, HOME and runtime dir in one temp dir, no session
// bus; no keyring (basic password store), no background traffic.
const box = sandbox("t24-perf-");
box.spawn(
  process.env.CHROMIUM || "/usr/bin/chromium",
  [
    "--headless=new",
    `--user-data-dir=${box.profile}`,
    "--password-store=basic",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-networking",
    "--disable-sync",
    `--remote-debugging-port=${CDP_PORT}`,
    "--window-size=1920,1080",
    "--hide-scrollbars",
    ...(option("spki", "") ? [`--ignore-certificate-errors-spki-list=${option("spki", "")}`] : []),
    ...(args.includes("--swiftshader")
      ? ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
      : [`--use-angle=${ANGLE}`, "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]),
    "about:blank",
  ],
);
const cleanup = box.cleanup;
process.on("exit", cleanup);
// A signal ends the run through "exit", so the browser goes too.
for (const [signal, code] of [["SIGINT", 130], ["SIGTERM", 143], ["SIGHUP", 129]]) process.on(signal, () => process.exit(code));

async function browserUrl() {
  for (let i = 0; i < 50; i++) {
    try {
      return (await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`)).json()).webSocketDebuggerUrl;
    } catch {
      await sleep(200);
    }
  }
  throw new Error("Chromium did not start");
}

class Cdp {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.id = 0;
    this.pending = new Map();
    this.listeners = [];
    this.ws.onmessage = (event) => {
      const message = JSON.parse(event.data);
      if (message.id && this.pending.has(message.id)) {
        const { resolve, reject } = this.pending.get(message.id);
        this.pending.delete(message.id);
        if (message.error) reject(new Error(JSON.stringify(message.error)));
        else resolve(message.result);
      } else {
        for (const listener of this.listeners) listener(message);
      }
    };
    this.ready = new Promise((resolve) => (this.ws.onopen = resolve));
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params, sessionId }));
    return new Promise((resolve, reject) => this.pending.set(id, { resolve, reject }));
  }
}

const cdp = new Cdp(await browserUrl());
await cdp.ready;

/** The session key for a page's host: --cookies, else --session on --base's host. */
function sessionFor(url, keys = COOKIES, fallback = SESSION) {
  const host = new URL(url).hostname;
  return keys.get(host) ?? (host === new URL(BASE).hostname ? fallback : "");
}

/**
 * Notes when the table first shows its state: the store has objects and they are in the DOM;
 * `ready` is the time of the frame after that (ms since navigation start).
 */
const LOAD_PROBE = `(() => {
  performance.setResourceTimingBufferSize(5000);
  const probe = (window.__load = { ready: null });
  const check = () => {
    const table = document.getElementById("table-root")?.tableClient;
    const count = table?.store ? table.store.all().length : 0;
    if (count && document.querySelector("[data-object-id]")) {
      requestAnimationFrame((time) => (probe.ready = time));
      return;
    }
    requestAnimationFrame(check);
  };
  requestAnimationFrame(check);
})()`;
/** The scripts the page loaded: count and bytes (encoded). */
const MODULES = `(() => {
  const scripts = performance.getEntriesByType("resource").filter((entry) => /\\.m?js(\\?|$)/.test(new URL(entry.name).pathname));
  // How the modules came (nextHopProtocol: "h2", "http/1.1"), by count.
  const protocols = {};
  for (const entry of scripts) protocols[entry.nextHopProtocol || "?"] = (protocols[entry.nextHopProtocol || "?"] ?? 0) + 1;
  return JSON.stringify({ ready: window.__load?.ready ?? null, modules: scripts.length, bytes: scripts.reduce((sum, entry) => sum + (entry.encodedBodySize || entry.transferSize || 0), 0), protocols });
})()`;

async function openPage(url, off = [], { session = sessionFor(url), probeLoad = false, cacheOff = false, beforeNavigate = null } = {}) {
  const { browserContextId } = await cdp.send("Target.createBrowserContext");
  const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank", browserContextId });
  const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
  const s = (method, params) => cdp.send(method, params, sessionId);
  await s("Page.enable");
  await s("Network.enable");
  await s("Network.setCacheDisabled", { cacheDisabled: cacheOff });
  await s("Performance.enable");
  await s("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1080, deviceScaleFactor: DPR, mobile: false });
  if (session) await s("Network.setCookie", { name: "sessionid", value: session, url });
  await s("Network.setCookie", { name: "django_language", value: "en", url });
  if (probeLoad) await s("Page.addScriptToEvaluateOnNewDocument", { source: LOAD_PROBE });
  if (off.length) {
    await s("Page.addScriptToEvaluateOnNewDocument", {
      source: `localStorage.setItem("table.effectsOff", ${JSON.stringify(JSON.stringify(off))})`,
    });
  }
  if (beforeNavigate) await beforeNavigate(s);
  await s("Page.navigate", { url });
  const close = () => cdp.send("Target.disposeBrowserContext", { browserContextId });
  if (probeLoad) return { s, close };
  await sleep(4000);
  if (EVAL) await s("Runtime.evaluate", { expression: EVAL, awaitPromise: true });
  await sleep(500);
  return { s, close };
}

// Settings → Dice on a page that just loaded: from the click on the HUD's gear until the dice
// section shows its skins, every swatch in sight drawn and the big 3D picture of the current skin
// rendered (DicePanel's previews), then the next frame. ms, or why it never got there in 20 s.
const DICETAB = `new Promise((done) => {
  const button = document.querySelector(".table-hud__settings");
  if (!button) return done({ ms: null, why: "no settings button" });
  const t0 = performance.now();
  button.click();
  const inSight = (element) => {
    const rect = element.getBoundingClientRect();
    let box = { top: 0, bottom: innerHeight };
    for (let up = element.parentElement; up; up = up.parentElement) {
      if (/(auto|scroll|hidden)/.test(getComputedStyle(up).overflowY)) { box = up.getBoundingClientRect(); break; }
    }
    return rect.height > 0 && rect.bottom > box.top && rect.top < box.bottom;
  };
  const check = () => {
    const elapsed = performance.now() - t0;
    const pane = document.querySelector(".table-dice-prefs");
    const panel = document.getElementById("table-root")?.tableClient?.settings?.dicePanel;
    const tiles = pane ? [...pane.querySelectorAll(".table-dice-prefs__skin")].filter((tile) => !tile.hidden && inSight(tile)) : [];
    const drawn = tiles.filter((tile) => tile.querySelector(".table-dice-prefs__swatch canvas")).length;
    const stage = pane?.querySelector(".table-dice-prefs__stage-picture");
    const skin = stage?.dataset.skin;
    const rendered = !!(panel && skin && panel._previews?.get(skin) && stage.contains(panel._previews.get(skin)));
    if (tiles.length && drawn === tiles.length && rendered) {
      requestAnimationFrame((time) => done({ ms: time - t0, tiles: tiles.length }));
      return;
    }
    if (elapsed > 20000) return done({ ms: null, why: \`\${tiles.length} tiles, \${drawn} drawn, 3D picture \${rendered ? "" : "not "}rendered\` });
    requestAnimationFrame(check);
  };
  requestAnimationFrame(check);
})`;

/** --loads fresh pages (cache off), each opening Settings → Dice once: ms until the skins show. */
async function dicetabPhase(page) {
  const opens = [];
  const misses = [];
  let tiles = 0;
  for (let i = 0; i < LOADS; i++) {
    const { s, close } = await openPage(page.url, page.off, { cacheOff: true });
    const { result } = await s("Runtime.evaluate", { expression: DICETAB, awaitPromise: true, returnByValue: true });
    const value = result.value || { ms: null, why: result.description || "no result" };
    if (typeof value.ms === "number") {
      opens.push(value.ms);
      tiles = value.tiles;
    } else misses.push(value.why);
    await close();
  }
  const sorted = [...opens].sort((a, b) => a - b);
  return { phase: "dicetab", opens, p50: sorted[Math.floor(sorted.length / 2)] ?? null, failed: misses.length, misses, tiles };
}

/** --loads fresh navigations with the cache off: time to the first rendered state, scripts. */
async function loadPhase(page) {
  const loads = [];
  let modules = 0;
  let bytes = 0;
  let protocols = {};
  for (let i = 0; i < LOADS; i++) {
    const { s, close } = await openPage(page.url, page.off, { probeLoad: true, cacheOff: true });
    let sample = null;
    for (let wait = 0; wait < 300 && !sample?.ready; wait++) {
      await sleep(100);
      const { result } = await s("Runtime.evaluate", { expression: MODULES, returnByValue: true });
      sample = result.value ? JSON.parse(result.value) : null;
    }
    // The scripts of a load that is done: a moment more for late modules.
    await sleep(500);
    const { result } = await s("Runtime.evaluate", { expression: MODULES, returnByValue: true });
    const last = JSON.parse(result.value);
    if (sample?.ready) loads.push(sample.ready);
    modules = last.modules;
    bytes = last.bytes;
    protocols = last.protocols;
    await close();
  }
  const sorted = [...loads].sort((a, b) => a - b);
  return { phase: "load", loads, p50: sorted[Math.floor(sorted.length / 2)] ?? null, failed: LOADS - loads.length, modules, kb: bytes / 1024, protocols };
}

/** The plugin bundles' source maps by bundle URL (null where none could be read). */
const bundleMaps = new Map();

/**
 * Reads the source maps of the plugin bundles in a trace's CPU profiles and returns a resolver of
 * profile frames to source file and line: bundle frames through their map, others as served.
 */
async function frameResolver(events) {
  const urls = new Set();
  for (const event of events) {
    for (const node of event.args?.data?.cpuProfile?.nodes ?? []) {
      if (node.callFrame.url?.includes("/_bundle/")) urls.add(node.callFrame.url);
    }
  }
  for (const url of urls) {
    if (bundleMaps.has(url)) continue;
    let map = null;
    try {
      const at = new URL(url);
      const mapUrl = new URL(`${at.pathname}.map`, at.origin);
      const json = await (await fetch(mapUrl)).json();
      map = { sources: json.sources.map((source) => shortFrame({ url: new URL(source, mapUrl).href, lineNumber: 0 }).file), lines: decodeMappings(json.mappings) };
    } catch {}
    bundleMaps.set(url, map);
  }
  return (frame) => {
    const map = bundleMaps.get(frame.url);
    const segments = map?.lines[frame.lineNumber];
    if (!segments?.length) return shortFrame(frame);
    let found = segments[0];
    for (const segment of segments) if (segment[0] <= frame.columnNumber) found = segment;
    return { file: map.sources[found[1]] ?? shortFrame(frame).file, line: found[2] + 1 };
  };
}

/** The modules' arrival for loadtrace: first request start and last response end, ms since navigation start. */
const ARRIVALS = `(() => {
  const scripts = performance.getEntriesByType("resource").filter((entry) => /\\.m?js(\\?|$)/.test(new URL(entry.name).pathname));
  const plugins = scripts.filter((entry) => /\\/table\\/plugins\\//.test(new URL(entry.name).pathname));
  const last = (list) => (list.length ? Math.max(...list.map((entry) => entry.responseEnd)) : null);
  const ready = window.__load?.ready ?? Infinity;
  const before = scripts.filter((entry) => entry.responseEnd <= ready);
  return JSON.stringify({
    firstStart: scripts.length ? Math.min(...scripts.map((entry) => entry.startTime)) : null,
    lastBeforeReady: last(before),
    modulesBeforeReady: before.length,
    lastPluginEnd: last(plugins),
    plugins: plugins.length,
  });
})()`;

const LOADTRACE_CATEGORIES = [
  "toplevel", "devtools.timeline", "disabled-by-default-devtools.timeline", "v8", "v8.execute",
  "disabled-by-default-v8.compile", "blink.user_timing", "loading", "disabled-by-default-v8.cpu_profiler",
];

/** --loads cold loads (cache off) with the timeline preload script (timeline.mjs), as ffperf.mjs. */
async function loadTimelinePhase(page) {
  const loads = [];
  for (let i = 0; i < LOADS; i++) {
    const { s, close } = await openPage(page.url, page.off, {
      probeLoad: true,
      cacheOff: true,
      beforeNavigate: (session) => session("Page.addScriptToEvaluateOnNewDocument", { source: `(${TIMELINE})()` }),
    });
    let sample = null;
    for (let wait = 0; wait < 300 && !sample?.ready; wait++) {
      await sleep(100);
      const { result } = await s("Runtime.evaluate", { expression: MODULES, returnByValue: true });
      sample = result.value ? JSON.parse(result.value) : null;
    }
    await sleep(500);
    const { result } = await s("Runtime.evaluate", { expression: TIMELINE_RESULT, returnByValue: true });
    loads.push({ ready: sample?.ready ?? null, events: JSON.parse(result.value || "[]") });
    await close();
  }
  return { phase: "loadtimeline", loads };
}

/** --loads cold loads (cache off), each traced from before the navigation to the rendered state. */
async function loadTracePhase(page) {
  const loads = [];
  for (let i = 0; i < LOADS; i++) {
    const events = [];
    const listener = (message) => {
      if (message.method === "Tracing.dataCollected") events.push(...message.params.value);
    };
    let complete;
    const done = new Promise((resolve) => (complete = resolve));
    const finish = (message) => message.method === "Tracing.tracingComplete" && complete();
    cdp.listeners.push(listener, finish);
    const { s, close } = await openPage(page.url, page.off, {
      probeLoad: true,
      cacheOff: true,
      beforeNavigate: (session) => session("Tracing.start", { traceConfig: { includedCategories: LOADTRACE_CATEGORIES }, transferMode: "ReportEvents" }),
    });
    let sample = null;
    for (let wait = 0; wait < 300 && !sample?.ready; wait++) {
      await sleep(100);
      const { result } = await s("Runtime.evaluate", { expression: MODULES, returnByValue: true });
      sample = result.value ? JSON.parse(result.value) : null;
    }
    await sleep(300);
    await s("Tracing.end");
    await done;
    cdp.listeners = cdp.listeners.filter((l) => l !== listener && l !== finish);
    const { result } = await s("Runtime.evaluate", { expression: ARRIVALS, returnByValue: true });
    const arrivals = JSON.parse(result.value);
    await close();
    if (!sample?.ready) {
      loads.push({ error: "never rendered" });
      continue;
    }
    loads.push({ ready: Math.round(sample.ready * 10) / 10, modules: sample.modules, ...arrivals, ...summariseLoadTrace(events, page.url, sample.ready, await frameResolver(events)) });
  }
  return { phase: "loadtrace", loads };
}

/** Running animations that never end and whose target is not shown, by target and name. */
const CENSUS = `(() => {
  const endless = {};
  let total = 0;
  for (const animation of document.getAnimations()) {
    total += 1;
    const timing = animation.effect?.getComputedTiming?.();
    if (animation.playState !== "running" || !timing || timing.endTime !== Infinity) continue;
    // Not opacity: an animation of opacity reads as hidden whenever it passes 0.
    const target = animation.effect.target;
    const shown = target && (target.checkVisibility
      ? target.checkVisibility({ visibilityProperty: true, contentVisibilityAuto: true })
      : target.getClientRects().length > 0);
    if (shown) continue;
    const name = target ? target.tagName.toLowerCase() + [...target.classList].map((c) => "." + c).join("") : "?";
    const key = name + (animation.effect.pseudoElement || "") + " :: " + (animation.animationName || animation.transitionProperty || animation.constructor.name);
    endless[key] = (endless[key] || 0) + 1;
  }
  return JSON.stringify({ total, endless });
})()`;

/**
 * Starts the roll phase in the page: every 1.2 s, in turns, a dice tray roll with effects (as a
 * dice.rolled from the server would bring it) and a toss of a placed die (object.update with
 * fling roll, as the menu's toss sends it).
 */
const ROLLS = `(() => {
  const table = document.getElementById("table-root")?.tableClient;
  const state = (window.__rolls = { rolls: 0, tosses: 0, timer: 0 });
  if (!table) return;
  // A die is "dice:die" from N1 on (protocol 3), "die" before: the tools measure both sides.
  const die = table.store.all().find((object) => ["dice:die", "die"].includes(object.data?.kind) && !object.data.locked);
  // The dice effects' ids as the revision names them.
  const fx = (name) => (die?.data?.kind === "dice:die" ? "dice-effects:" + name : name);
  let turn = 0;
  const tick = () => {
    turn += 1;
    // The first turn does both, so even a short phase has each.
    if ((turn === 1 || turn % 2) && typeof table._onDiceRolled === "function") {
      // A RollResult as a dice system sends it (D13: the core has no d6 rules): exploded faces
      // chain into one die, and the system's classes make it a mega critical.
      const face = (value, exploded) => ({ value, sides: 6, exploded });
      const dice = [face(6, true), face(6, true), face(5, false), face(6, true), face(5, false), face(4, false), face(6, false)];
      table._onDiceRolled({
        type: "dice.rolled", roll_id: "perf-" + turn, at: Date.now(), by_user_id: table.store.me?.user_id ?? null,
        actor: null, foe_token_id: null, header: "Perf", description: "", roll_string: "4d6", modifier: 0,
        total: dice.reduce((sum, d) => sum + d.value, 0), classes: ["megacrit", "crit"], dice, skin: null,
        effects: { megacrit: fx("starfall"), crit: fx("burst"), explode: fx("shockwave"), six: fx("glow") },
        effect_tint: "event", player_color: null,
      });
      state.rolls += 1;
    }
    if ((turn === 1 || !(turn % 2)) && die) {
      const box = die.data;
      table.sync.update(box.id, { x: box.x + (turn % 4 ? 40 : -40), y: box.y, rotation: (box.rotation || 0) + 90 }, { ms: 900, roll: true });
      state.tosses += 1;
    }
  };
  tick();
  state.timer = setInterval(tick, 1200);
})()`;
const ROLLS_STOP = `(() => { const state = window.__rolls; clearInterval(state?.timer); return JSON.stringify({ rolls: state?.rolls ?? 0, tosses: state?.tosses ?? 0 }); })()`;
const GHOSTS = `document.querySelectorAll(".table-ghost-cursors > *").length`;

const PROBE = `(() => {
  const probe = { frames: [], long: [], stop: false };
  let last = 0;
  const step = (time) => {
    if (last) probe.frames.push(time - last);
    last = time;
    if (!probe.stop) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
  probe.observer = new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) probe.long.push(entry.duration);
  });
  probe.observer.observe({ type: "longtask" });
  window.__probe = probe;
})()`;
const COLLECT = `(() => {
  const probe = window.__probe;
  probe.stop = true;
  probe.observer.disconnect();
  return JSON.stringify({ frames: probe.frames, long: probe.long });
})()`;

const metrics = async (s) => {
  const { metrics: list } = await s("Performance.getMetrics");
  return Object.fromEntries(list.map((metric) => [metric.name, metric.value]));
};

async function trace(s, run) {
  const events = [];
  const listener = (message) => {
    if (message.method === "Tracing.dataCollected") events.push(...message.params.value);
  };
  cdp.listeners.push(listener);
  const done = new Promise((resolve) => {
    const finish = (message) => {
      if (message.method === "Tracing.tracingComplete") resolve();
    };
    cdp.listeners.push(finish);
  });
  await s("Tracing.start", {
    traceConfig: {
      includedCategories: ["toplevel", "devtools.timeline", "disabled-by-default-devtools.timeline", "cc", "viz", "gpu"],
    },
    transferMode: "ReportEvents",
  });
  await run();
  await s("Tracing.end");
  await done;
  cdp.listeners = cdp.listeners.filter((l) => l !== listener);
  return events;
}

function traceSums(events) {
  const threads = {};
  for (const event of events) {
    if (event.ph === "M" && event.name === "thread_name") threads[`${event.pid}:${event.tid}`] = event.args.name;
  }
  const sums = {};
  const add = (key, dur) => (sums[key] = (sums[key] || 0) + dur / 1000);
  for (const event of events) {
    if (event.ph !== "X" || !event.dur) continue;
    const thread = threads[`${event.pid}:${event.tid}`] || "?";
    // How busy each thread is: its top-level tasks.
    if (event.name === "ThreadControllerImpl::RunTask" && /CrRendererMain|Compositor|VizCompositorThread|CrGpuMain|Raster/.test(thread)) {
      add(`busy:${thread.replace(/\d+$/, "")}`, event.dur);
    }
    if (thread === "CrRendererMain") {
      if (["Paint", "PaintImage", "Layout", "UpdateLayoutTree", "Layerize", "PrePaint", "Commit", "FunctionCall", "EvaluateScript", "TimerFire", "FireAnimationFrame", "RunTask", "HitTest", "ParseHTML", "Decode Image", "UpdateLayer"].includes(event.name)) add(`main:${event.name}`, event.dur);
    } else if (/Raster|Compositor|VizCompositor|CrGpuMain/.test(thread)) {
      if (/Raster|Draw|Submit|Composite|Tile|ImageDecode/.test(event.name)) add(`${thread.replace(/\d+$/, "")}:${event.name}`, event.dur);
    }
  }
  return sums;
}

/** Moves the mouse along `points(t)` for `seconds`, with `button` held ("none": just moving). */
async function dragPath(s, button, points, seconds) {
  const buttons = button === "middle" ? 4 : button === "none" ? 0 : 1;
  const [x0, y0] = points(0);
  await s("Input.dispatchMouseEvent", { type: "mouseMoved", x: x0, y: y0 });
  if (button !== "none") await s("Input.dispatchMouseEvent", { type: "mousePressed", x: x0, y: y0, button, buttons, clickCount: 1 });
  const start = Date.now();
  while (Date.now() - start < seconds * 1000) {
    const [x, y] = points((Date.now() - start) / 1000);
    await s("Input.dispatchMouseEvent", { type: "mouseMoved", x, y, button, buttons });
    await sleep(16);
  }
  const [x, y] = points(seconds);
  if (button !== "none") await s("Input.dispatchMouseEvent", { type: "mouseReleased", x, y, button, buttons: 0, clickCount: 1 });
}

const TOKEN = `(() => {
  // The GM drags any token: the first shown one whose centre is in the viewport.
  const table = document.getElementById("table-root")?.tableClient;
  for (const element of document.querySelectorAll("[data-object-id]")) {
    const data = table?.store.get(element.dataset.objectId)?.data;
    if (!data || data.kind !== "token" || data.hidden) continue;
    const box = element.getBoundingClientRect();
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    if (box.width && x > 0 && y > 0 && x < innerWidth && y < innerHeight) return JSON.stringify({ x, y, size: box.width });
  }
  return null;
})()`;

async function phase(s, name, pageUrl) {
  await s("Runtime.evaluate", { expression: PROBE });
  const before = await metrics(s);
  const t0 = Date.now();
  let token = null;
  if (name === "drag") {
    const { result } = await s("Runtime.evaluate", { expression: TOKEN, returnByValue: true });
    token = result.value ? JSON.parse(result.value) : null;
  }
  let player = null;
  if (name === "cursors") {
    const page = await openPage(pageUrl, [], { session: sessionFor(pageUrl, PLAYER_COOKIES, "") });
    player = page;
  }
  if (name === "roll") await s("Runtime.evaluate", { expression: ROLLS });
  const run = async () => {
    if (name === "idle" || name === "roll") await sleep(SECONDS * 1000);
    else if (name === "cursors") {
      await dragPath(player.s, "none", (t) => [960 + 400 * Math.cos(t * 1.5), 540 + 250 * Math.sin(t * 3)], SECONDS);
    }
    else if (name === "pan") {
      await dragPath(s, "middle", (t) => [960 + 300 * Math.cos(t * 2), 540 + 200 * Math.sin(t * 2)], SECONDS);
    } else if (name === "wheel") {
      // Zoom in and out around the middle: SECONDS × 20 notches, one every 50 ms, ten in, ten
      // out. A fixed count (as ffperf.mjs), so both sides get the same input and the zoom ends
      // where it started.
      await s("Input.dispatchMouseEvent", { type: "mouseMoved", x: 960, y: 540 });
      for (let tick = 0; tick < SECONDS * 20; tick++) {
        const deltaY = Math.floor(tick / 10) % 2 ? 100 : -100;
        await s("Input.dispatchMouseEvent", { type: "mouseWheel", x: 960, y: 540, deltaX: 0, deltaY });
        await sleep(50);
      }
    } else if (name === "drag" && token) {
      const reach = token.size * 3;
      await dragPath(s, "left", (t) => [token.x + reach * Math.sin(t * 2.5), token.y - reach * Math.abs(Math.sin(t * 1.3))], SECONDS);
    }
  };
  const events = TRACE ? await trace(s, run) : (await run(), null);
  const elapsed = (Date.now() - t0) / 1000;
  let extra = {};
  if (name === "roll") {
    const { result } = await s("Runtime.evaluate", { expression: ROLLS_STOP, returnByValue: true });
    extra = JSON.parse(result.value);
  }
  if (name === "cursors") {
    const { result } = await s("Runtime.evaluate", { expression: GHOSTS, returnByValue: true });
    extra = { ghosts: result.value };
    await player.close();
  }
  const after = await metrics(s);
  const { result } = await s("Runtime.evaluate", { expression: COLLECT, returnByValue: true });
  const { frames, long } = JSON.parse(result.value);
  const sorted = [...frames].sort((a, b) => a - b);
  // No frames: no value (null), not a fast 0.
  const pick = (q) => (sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] : null);
  const avg = frames.reduce((a, b) => a + b, 0) / (frames.length || 1);
  const per = (key) => ((after[key] - before[key]) * 1000) / elapsed;
  return {
    phase: name,
    frames: frames.length,
    fps: frames.length / elapsed,
    avg,
    p50: pick(0.5),
    p95: pick(0.95),
    max: sorted[sorted.length - 1] || 0,
    longCount: long.length,
    longMs: long.reduce((a, b) => a + b, 0),
    scriptMsPerS: per("ScriptDuration"),
    layoutMsPerS: per("LayoutDuration"),
    styleMsPerS: per("RecalcStyleDuration"),
    taskMsPerS: per("TaskDuration"),
    nodes: after.Nodes,
    layers: after.LayerCount,
    trace: events ? Object.fromEntries(Object.entries(traceSums(events)).map(([k, v]) => [k, v / elapsed]).filter(([, v]) => v > 0.5).sort((a, b) => b[1] - a[1])) : undefined,
    tokenFound: name === "drag" ? Boolean(token) : undefined,
    ...extra,
  };
}

/** The WebGL renderer the browser gives pages: which GPU (or software) draws. */
const RENDERER = `(() => {
  const gl = document.createElement("canvas").getContext("webgl");
  if (!gl) return "no WebGL";
  const info = gl.getExtension("WEBGL_debug_renderer_info");
  return info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
})()`;
const results = [];
{
  const { s, close } = await openPage(pages[0].url, [], { probeLoad: true });
  await sleep(1000);
  const { result } = await s("Runtime.evaluate", { expression: RENDERER, returnByValue: true });
  results.push({ phase: "meta", renderer: result.value, angle: args.includes("--swiftshader") ? "swiftshader" : ANGLE });
  console.error(`perf: WebGL renderer ${result.value}`);
  await close();
}
for (let round = 0; round < ROUNDS; round++) {
  // Every other round the other order, so a warm-up or cache effect favours no page.
  for (const page of round % 2 ? [...pages].reverse() : pages) {
    if (PHASES.includes("load")) {
      const result = { page: page.key, round, ...(await loadPhase(page)) };
      results.push(result);
      console.error(JSON.stringify(result));
    }
    if (PHASES.includes("loadtimeline")) {
      const result = { page: page.key, round, ...(await loadTimelinePhase(page)) };
      results.push(result);
      console.error(JSON.stringify(result));
    }
    if (PHASES.includes("loadtrace")) {
      const result = { page: page.key, round, ...(await loadTracePhase(page)) };
      results.push(result);
      console.error(JSON.stringify(result));
    }
    if (PHASES.includes("dicetab")) {
      const result = { page: page.key, round, ...(await dicetabPhase(page)) };
      results.push(result);
      console.error(JSON.stringify(result));
    }
    const rest = PHASES.filter((name) => !["load", "dicetab", "loadtrace", "loadtimeline"].includes(name));
    if (!rest.length) continue;
    const { s, close } = await openPage(page.url, page.off);
    for (const name of rest) {
      // Every phase from the view the page opened with (camera.mjs).
      const { result: view } = await s("Runtime.evaluate", { expression: CAMERA_HOME, returnByValue: true });
      if (view.value === "none") console.error("perf: no camera found, the phases run from wherever the last one left it");
      if (view.value === "moved") await sleep(CAMERA_SETTLE_MS);
      let result;
      if (name === "census") {
        const { result: value } = await s("Runtime.evaluate", { expression: CENSUS, returnByValue: true });
        result = { page: page.key, round, phase: "census", ...JSON.parse(value.value) };
      } else {
        result = { page: page.key, round, ...(await phase(s, name, page.url)) };
      }
      results.push(result);
      console.error(JSON.stringify(result));
      await sleep(500);
    }
    await close();
  }
}

const fmt = (v, d = 1) => (typeof v === "number" ? v.toFixed(d) : "");
const median = (list) => {
  const sorted = [...list].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)];
};
console.log(`\nGPU: ${args.includes("--swiftshader") ? "SwiftShader" : "real"}, 1920x1080 @${DPR}, ${SECONDS}s per phase, ${ROUNDS} rounds (median of rounds)\n`);
console.log("| page | phase | fps | avg ms | p95 ms | max ms | long tasks (ms) | task ms/s | script ms/s | style ms/s | layout ms/s | layers |");
console.log("|---|---|---|---|---|---|---|---|---|---|---|---|");
for (const page of pages) {
  for (const name of PHASES.filter((phase) => FRAME_PHASES.has(phase))) {
    const runs = results.filter((r) => r.page === page.key && r.phase === name);
    const m = (key) => median(runs.map((r) => r[key]));
    console.log(`| ${page.key} | ${name} | ${fmt(m("fps"))} | ${fmt(m("avg"))} | ${fmt(m("p95"))} | ${fmt(m("max"))} | ${fmt(m("longCount"), 0)} (${fmt(m("longMs"), 0)}) | ${fmt(m("taskMsPerS"), 0)} | ${fmt(m("scriptMsPerS"), 0)} | ${fmt(m("styleMsPerS"), 0)} | ${fmt(m("layoutMsPerS"), 0)} | ${fmt(m("layers"), 0)} |`);
  }
}
if (PHASES.includes("load")) {
  console.log(`\nLoad (${LOADS} fresh loads per round, cache off; median of all):\n`);
  console.log("| page | load p50 ms | JS modules | JS KB | failed loads |\n|---|---|---|---|---|");
  for (const page of pages) {
    const runs = results.filter((r) => r.page === page.key && r.phase === "load");
    const all = runs.flatMap((r) => r.loads);
    console.log(`| ${page.key} | ${fmt(median(all))} | ${fmt(median(runs.map((r) => r.modules)), 0)} | ${fmt(median(runs.map((r) => r.kb)), 0)} | ${runs.reduce((n, r) => n + r.failed, 0)} |`);
  }
}
if (PHASES.includes("dicetab")) {
  console.log(`\nSettings → Dice (${LOADS} fresh pages per round, cache off; median of all):\n`);
  console.log("| page | ms to the skins shown, p50 | swatches in sight | missed |\n|---|---|---|---|");
  for (const page of pages) {
    const runs = results.filter((r) => r.page === page.key && r.phase === "dicetab");
    console.log(`| ${page.key} | ${fmt(median(runs.flatMap((r) => r.opens)))} | ${fmt(median(runs.map((r) => r.tiles)), 0)} | ${runs.reduce((n, r) => n + r.failed, 0)} |`);
  }
}
if (PHASES.includes("census")) {
  console.log("\nCensus (running endless animations of hidden targets, last round):");
  for (const r of results.filter((r) => r.phase === "census" && r.round === ROUNDS - 1)) {
    const entries = Object.entries(r.endless);
    console.log(`- ${r.page}: ${r.total} animations, ${entries.length ? entries.map(([k, v]) => `${k} ×${v}`).join("; ") : "no endless hidden ones"}`);
  }
}
if (TRACE) {
  console.log("\nTrace sums, ms per s (last round):");
  for (const r of results.filter((r) => r.round === ROUNDS - 1 && r.trace)) {
    console.log(`- ${r.page} ${r.phase}: ${Object.entries(r.trace).slice(0, 12).map(([k, v]) => `${k} ${v.toFixed(1)}`).join(", ")}`);
  }
}
const out = option("json", "");
if (out) writeFileSync(out, JSON.stringify(results, null, 2));
cleanup();
// Lines larger than the pipe's buffer are written in parts: let stderr drain before exiting.
await new Promise((resolve) => process.stderr.write("", resolve));
process.exit(0);
