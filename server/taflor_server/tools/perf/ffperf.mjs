// T24: frame times in headless Firefox (software WebRender) over WebDriver BiDi.
//
//   node ffperf.mjs --pages "key[~effect+effect]=url,..." [--session KEY] [--cookies host=KEY,...]
//     [--seconds 5] [--rounds 2] [--phases load,idle,pan,drag,wheel] [--loads 5] [--size 1280x720]
//     [--json out.json] [--insecure-certs] [--xvfb]
//
// --xvfb: Firefox runs headful on a private Xvfb (xvfb.mjs) instead of headless. Headless Firefox
// gets no WebGL on a host without a GPU display (the table then turns 3D off); under Xvfb it draws
// WebGL with Mesa. The run checks that pages get a WebGL2 context and stops with exit 1 if not.
// The window is larger than --size (toolbars), and the viewport is --size as without it.
//
// --insecure-certs: this browser's BiDi session accepts any TLS certificate (acceptInsecureCerts),
// for ab.mjs --static prod-h2's self-signed one; nothing outside the session is changed.
//
// Phases as in perf.mjs: load (--loads fresh loads: ms to the first rendered state, JS modules
// and KB), idle, pan (middle-button drag in a circle), drag (a hero token back and forth) and
// wheel (zoom in and out around the middle, a notch every 50 ms), each from the view the page
// opened with (camera.mjs); in-page rAF frame times. The session cookie of a page is the one
// --cookies gives for its host, else --session.
import { writeFileSync } from "node:fs";
import { TIMELINE, TIMELINE_RESULT } from "./timeline.mjs";
import { CAMERA_HOME, CAMERA_SETTLE_MS } from "./camera.mjs";
import { sandbox } from "./sandbox.mjs";
import { startXvfb } from "./xvfb.mjs";

const args = process.argv.slice(2);
const option = (name, fallback) => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 ? args[index + 1] : fallback;
};
const SESSION = option("session", "");
const COOKIES = new Map((option("cookies", "") || "").split(",").filter(Boolean).map((pair) => pair.split("=")));
const LOADS = Number(option("loads", "5"));
const sessionFor = (url) => COOKIES.get(new URL(url).hostname) ?? SESSION;
const SECONDS = Number(option("seconds", "5"));
const ROUNDS = Number(option("rounds", "2"));
const PHASES = option("phases", "idle,pan").split(",");
const [WIDTH, HEIGHT] = option("size", "1280x720").split("x").map(Number);
const PORT = Number(option("port", "9370"));
const pages = option("pages", "").split(",").map((name) => {
  const at = name.indexOf("=");
  const [key, off = ""] = name.slice(0, at).split("~");
  return { key: off ? `${key}~${off}` : key, url: name.slice(at + 1), off: off ? off.split("+") : [] };
});
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// A browser of its own (sandbox.mjs): profile, HOME and runtime dir in one temp dir, no session
// bus; its process group and the dir go with the script.
const XVFB = args.includes("--xvfb");
const box = sandbox("t24-ff-");
let xvfb = null;
process.on("exit", () => {
  box.cleanup();
  xvfb?.stop();
});
if (XVFB) {
  // Room for the window with its toolbars around a --size viewport.
  try {
    xvfb = await startXvfb({ dir: box.root, width: WIDTH + 640, height: HEIGHT + 480 });
  } catch (error) {
    console.error(`ffperf: --xvfb: ${error.message}`);
    process.exit(1);
  }
  console.error(`ffperf: Firefox headful on Xvfb ${xvfb.display}`);
  box.spawn("firefox", ["--profile", box.profile, "--no-remote", `--remote-debugging-port=${PORT}`, `--width=${WIDTH + 320}`, `--height=${HEIGHT + 240}`], {
    ...xvfb.env,
    // X11, never a Wayland compositor of the user's.
    GDK_BACKEND: "x11",
    MOZ_ENABLE_WAYLAND: "0",
  });
} else {
  box.spawn("firefox", ["--headless", "--profile", box.profile, "--no-remote", `--remote-debugging-port=${PORT}`, `--width=${WIDTH}`, `--height=${HEIGHT}`]);
}
// A signal ends the run through "exit", so the browser goes too.
for (const [signal, code] of [["SIGINT", 130], ["SIGTERM", 143], ["SIGHUP", 129]]) process.on(signal, () => process.exit(code));

let ws;
for (let i = 0; i < 60 && !ws; i++) {
  await sleep(500);
  try {
    const socket = new WebSocket(`ws://127.0.0.1:${PORT}/session`);
    await new Promise((resolve, reject) => {
      socket.onopen = resolve;
      socket.onerror = reject;
    });
    ws = socket;
  } catch {}
}
if (!ws) throw new Error("Firefox did not start");
let id = 0;
const pending = new Map();
ws.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.id && pending.has(message.id)) {
    const { resolve, reject } = pending.get(message.id);
    pending.delete(message.id);
    if (message.type === "error") reject(new Error(`${message.error}: ${message.message}`));
    else resolve(message.result);
  }
};
const send = (method, params = {}) =>
  new Promise((resolve, reject) => {
    const i = ++id;
    pending.set(i, { resolve, reject });
    ws.send(JSON.stringify({ id: i, method, params }));
  });
await send("session.new", { capabilities: args.includes("--insecure-certs") ? { alwaysMatch: { acceptInsecureCerts: true } } : {} });
const evaluate = async (context, expression) => {
  const result = await send("script.evaluate", { expression, target: { context }, awaitPromise: true, resultOwnership: "none" });
  if (result.type === "exception") throw new Error(`page: ${result.exceptionDetails?.text}`);
  return result.result?.value;
};

const PROBE = `(() => {
  const probe = { frames: [], stop: false };
  let last = 0;
  const step = (time) => {
    if (last) probe.frames.push(time - last);
    last = time;
    if (!probe.stop) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
  window.__probe = probe;
})()`;

/** Mouse actions along `points(t)` for --seconds with `button` held. */
async function drag(context, button, points) {
  // Pointer moves must stay in the viewport.
  const inside = ([x, y]) => ({ x: Math.round(Math.min(Math.max(x, 1), WIDTH - 2)), y: Math.round(Math.min(Math.max(y, 1), HEIGHT - 2)) });
  const actions = [{ type: "pointerMove", ...inside(points(0)), duration: 0 }, { type: "pointerDown", button }];
  const steps = Math.round((SECONDS * 1000) / 16);
  for (let i = 0; i <= steps; i++) actions.push({ type: "pointerMove", ...inside(points((i * 16) / 1000)), duration: 16 });
  actions.push({ type: "pointerUp", button });
  await send("input.performActions", { context, actions: [{ type: "pointer", id: "mouse", parameters: { pointerType: "mouse" }, actions }] });
}

// The same probes as perf.mjs (LOAD_PROBE, MODULES, TOKEN).
const LOAD_PROBE = `() => {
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
}`;
const MODULES = `(() => {
  const scripts = performance.getEntriesByType("resource").filter((entry) => /\\.m?js(\\?|$)/.test(new URL(entry.name).pathname));
  // How the modules came (nextHopProtocol: "h2", "http/1.1"), by count.
  const protocols = {};
  for (const entry of scripts) protocols[entry.nextHopProtocol || "?"] = (protocols[entry.nextHopProtocol || "?"] ?? 0) + 1;
  return JSON.stringify({ ready: window.__load?.ready ?? null, modules: scripts.length, bytes: scripts.reduce((sum, entry) => sum + (entry.encodedBodySize || entry.transferSize || 0), 0), protocols });
})()`;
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

/** A tab with the page's session cookie and effects switch, not navigated yet. */
async function tab(page) {
  const { context } = await send("browsingContext.create", { type: "tab" });
  await send("browsingContext.setViewport", { context, viewport: { width: WIDTH, height: HEIGHT } });
  const origin = new URL(page.url).origin;
  await send("browsingContext.navigate", { context, url: `${origin}/static/table/css/table.css`, wait: "complete" });
  const session = sessionFor(page.url);
  if (session) await send("storage.setCookie", { cookie: { name: "sessionid", value: { type: "string", value: session }, domain: new URL(page.url).hostname } });
  await evaluate(context, page.off.length ? `localStorage.setItem("table.effectsOff", ${JSON.stringify(JSON.stringify(page.off))})` : `localStorage.removeItem("table.effectsOff")`);
  return context;
}

/**
 * --loads fresh loads as in loadPhase, each with the timeline preload script (timeline.mjs): what
 * happened when, from navigation start to the first rendered state and 500 ms on.
 */
async function loadTimelinePhase(page) {
  const loads = [];
  for (let i = 0; i < LOADS; i++) {
    const context = await tab(page);
    await send("network.setCacheBehavior", { cacheBehavior: "bypass", contexts: [context] }).catch(() => {});
    const scripts = [];
    for (const functionDeclaration of [TIMELINE, LOAD_PROBE]) scripts.push((await send("script.addPreloadScript", { functionDeclaration, contexts: [context] })).script);
    await send("browsingContext.navigate", { context, url: page.url, wait: "none" });
    let sample = null;
    for (let wait = 0; wait < 300 && !sample?.ready; wait++) {
      await sleep(100);
      sample = JSON.parse((await evaluate(context, MODULES).catch(() => "null")) || "null");
    }
    await sleep(500);
    const events = JSON.parse((await evaluate(context, TIMELINE_RESULT).catch(() => "[]")) || "[]");
    loads.push({ ready: sample?.ready ?? null, events });
    for (const script of scripts) await send("script.removePreloadScript", { script });
    await send("browsingContext.close", { context });
  }
  return { phase: "loadtimeline", loads };
}

/** --loads fresh loads (a new tab each, cache bypassed): time to the first rendered state. */
async function loadPhase(page) {
  const loads = [];
  let last = { modules: 0, bytes: 0 };
  let cacheBypass = true;
  for (let i = 0; i < LOADS; i++) {
    const context = await tab(page);
    await send("network.setCacheBehavior", { cacheBehavior: "bypass", contexts: [context] }).catch((error) => {
      // Each load opens a fresh tab, but the HTTP cache is the profile's: later loads may be warm.
      if (cacheBypass) console.error(`ffperf: no cache bypass (${error.message}); loads after the first may be warm`);
      cacheBypass = false;
    });
    const { script } = await send("script.addPreloadScript", { functionDeclaration: LOAD_PROBE, contexts: [context] });
    await send("browsingContext.navigate", { context, url: page.url, wait: "none" });
    let sample = null;
    for (let wait = 0; wait < 300 && !sample?.ready; wait++) {
      await sleep(100);
      sample = JSON.parse((await evaluate(context, MODULES).catch(() => "null")) || "null");
    }
    await sleep(500);
    last = JSON.parse(await evaluate(context, MODULES));
    if (sample?.ready) loads.push(sample.ready);
    await send("script.removePreloadScript", { script });
    await send("browsingContext.close", { context });
  }
  const sorted = [...loads].sort((a, b) => a - b);
  return { phase: "load", loads, p50: sorted[Math.floor(sorted.length / 2)] ?? null, failed: LOADS - loads.length, modules: last.modules, kb: last.bytes / 1024, protocols: last.protocols, cacheBypass };
}

async function wheel(context) {
  // As perf.mjs: a notch every 50 ms, ten in, ten out.
  const actions = [];
  for (let tick = 0; tick * 50 < SECONDS * 1000; tick++) {
    actions.push({ type: "scroll", x: 640, y: 360, deltaX: 0, deltaY: Math.floor(tick / 10) % 2 ? 100 : -100, duration: 0 }, { type: "pause", duration: 50 });
  }
  await send("input.performActions", { context, actions: [{ type: "wheel", id: "wheel", actions }] });
}

async function pan(context) {
  const actions = [{ type: "pointerMove", x: 640 + 200, y: 360, duration: 0 }, { type: "pointerDown", button: 1 }];
  const steps = Math.round((SECONDS * 1000) / 16);
  for (let i = 0; i <= steps; i++) {
    const t = (i * 16) / 1000;
    actions.push({ type: "pointerMove", x: Math.round(640 + 200 * Math.cos(t * 2)), y: Math.round(360 + 130 * Math.sin(t * 2)), duration: 16 });
  }
  actions.push({ type: "pointerUp", button: 1 });
  await send("input.performActions", { context, actions: [{ type: "pointer", id: "mouse", parameters: { pointerType: "mouse" }, actions }] });
}

/** The WebGL renderer the browser gives pages: which GPU (or software) draws. */
const RENDERER = `(() => {
  const gl = document.createElement("canvas").getContext("webgl");
  if (!gl) return "no WebGL";
  const info = gl.getExtension("WEBGL_debug_renderer_info");
  return info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
})()`;
/** What the table's 3D layer asks for (three.js): a WebGL2 context. */
const WEBGL2 = `Boolean(document.createElement("canvas").getContext("webgl2"))`;
const VIEWPORT = `innerWidth + "x" + innerHeight`;
const results = [];
{
  const context = await tab(pages[0]);
  const renderer = await evaluate(context, RENDERER);
  const webgl2 = await evaluate(context, WEBGL2);
  const viewport = await evaluate(context, VIEWPORT);
  results.push({ phase: "meta", renderer, webgl2, display: XVFB ? "xvfb" : "headless", viewport });
  console.error(`ffperf: WebGL renderer ${renderer}, WebGL2 ${webgl2 ? "yes" : "no"}, viewport ${viewport}`);
  await send("browsingContext.close", { context });
  if (XVFB && !webgl2) {
    console.error("ffperf: --xvfb: pages get no WebGL2 context, so this run would measure the table without 3D; stopping");
    process.exit(1);
  }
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
    const rest = PHASES.filter((name) => name !== "load" && name !== "loadtimeline");
    if (!rest.length) continue;
    const context = await tab(page);
    await send("browsingContext.navigate", { context, url: page.url, wait: "complete" });
    await sleep(5000);
    for (const name of rest) {
      // Every phase from the view the page opened with (camera.mjs).
      const view = await evaluate(context, CAMERA_HOME);
      if (view === "none") console.error("ffperf: no camera found, the phases run from wherever the last one left it");
      if (view === "moved") await sleep(CAMERA_SETTLE_MS);
      const token = name === "drag" ? JSON.parse((await evaluate(context, TOKEN)) || "null") : null;
      await evaluate(context, PROBE);
      const t0 = Date.now();
      if (name === "pan") await pan(context);
      else if (name === "wheel") await wheel(context);
      else if (name === "drag" && token) {
        const reach = token.size * 3;
        await drag(context, 0, (t) => [token.x + reach * Math.sin(t * 2.5), token.y - reach * Math.abs(Math.sin(t * 1.3))]);
      } else await sleep(SECONDS * 1000);
      const elapsed = (Date.now() - t0) / 1000;
      const frames = JSON.parse(await evaluate(context, `(() => { window.__probe.stop = true; return JSON.stringify(window.__probe.frames); })()`));
      const sorted = [...frames].sort((a, b) => a - b);
      // No frames: no value (null), not a fast 0.
      const pick = (q) => (sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] : null);
      const result = { page: page.key, round, phase: name, frames: frames.length, fps: frames.length / elapsed, avg: frames.reduce((a, b) => a + b, 0) / (frames.length || 1), p50: pick(0.5), p95: pick(0.95), max: sorted.at(-1) || 0, tokenFound: name === "drag" ? Boolean(token) : undefined };
      results.push(result);
      console.error(JSON.stringify(result));
    }
    await send("browsingContext.close", { context });
  }
}
const median = (list) => {
  const values = list.filter((value) => typeof value === "number").sort((a, b) => a - b);
  return values.length ? values[Math.floor(values.length / 2)] : NaN;
};
console.log(`\nFirefox ${XVFB ? "headful on Xvfb" : "headless (software WebRender)"}, ${WIDTH}x${HEIGHT}, ${SECONDS}s per phase, ${ROUNDS} rounds (median)\n`);
console.log("| page | phase | fps | avg ms | p95 ms | max ms |\n|---|---|---|---|---|---|");
for (const page of pages) {
  for (const name of PHASES.filter((phase) => phase !== "load" && phase !== "loadtimeline")) {
    const runs = results.filter((r) => r.page === page.key && r.phase === name);
    const m = (key) => median(runs.map((r) => r[key])).toFixed(1);
    console.log(`| ${page.key} | ${name} | ${m("fps")} | ${m("avg")} | ${m("p95")} | ${m("max")} |`);
  }
}
if (PHASES.includes("load")) {
  console.log("\n| page | load p50 ms | JS modules | JS KB | failed loads |\n|---|---|---|---|---|");
  for (const page of pages) {
    const runs = results.filter((r) => r.page === page.key && r.phase === "load");
    const all = runs.flatMap((r) => r.loads);
    console.log(`| ${page.key} | ${all.length ? median(all).toFixed(1) : ""} | ${median(runs.map((r) => r.modules))} | ${median(runs.map((r) => r.kb)).toFixed(0)} | ${runs.reduce((n, r) => n + r.failed, 0)} |`);
  }
}
const out = option("json", "");
if (out) writeFileSync(out, JSON.stringify(results, null, 2));
// Lines larger than the pipe's buffer are written in parts: let stderr drain before exiting.
await new Promise((resolve) => process.stderr.write("", resolve));
process.exit(0);
