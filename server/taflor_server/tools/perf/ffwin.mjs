// T26: table frame times in Firefox as the user runs it: a real Wayland window (hardware WebRender,
// the display's own scale and refresh rate), a fresh temporary profile, driven over WebDriver BiDi.
//
//   node ffwin.mjs --session KEY --pages "key[~effect+effect]=url,..." [--seconds 4] [--rounds 2]
//     [--phases idle,pan,wheel] [--profile-markers] [--headless] [--json out.json]
//
// --headless runs headless instead (software WebRender) with layout.css.devPixelsPerPx 1.4 and
// layout.frame_rate 165. The window is maximized. Per phase: rAF frame intervals (avg, p50, p95,
// max, fps) and the share of frames over the 165 Hz budget (>7 ms, i.e. a missed vsync), and with
// --profile-markers the Gecko profiler's marker time per thread and marker name (ms per s).
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const args = process.argv.slice(2);
const option = (name, fallback) => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 ? args[index + 1] : fallback;
};
const SESSION = option("session", "");
const SECONDS = Number(option("seconds", "4"));
const ROUNDS = Number(option("rounds", "2"));
const PHASES = option("phases", "idle,pan,wheel").split(",");
const HEADLESS = args.includes("--headless");
const MARKERS = args.includes("--profile-markers");
const PORT = Number(option("port", "9372"));
const BUDGET = 7;
// --eval "js": run in the page after it settles (A/B variants without editing the code).
const EVAL = option("eval", "");
// --after "js": evaluated in the page after each phase; its value is logged with the result.
const AFTER = option("after", "");
// --shots DIR: a screenshot of each page at rest after loading and 1.5 s after each phase.
const SHOTS = option("shots", "");
const pages = option("pages", "").split(",").map((name) => {
  const at = name.indexOf("=");
  const [key, off = ""] = name.slice(0, at).split("~");
  return { key: off ? `${key}~${off}` : key, url: name.slice(at + 1), off: off ? off.split("+") : [] };
});
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const profile = mkdtempSync(path.join(tmpdir(), "t26-ffwin-"));
const prefs = {
  // Quiet start: no first-run pages, updates or telemetry in the temporary profile.
  "browser.shell.checkDefaultBrowser": false,
  "browser.aboutwelcome.enabled": false,
  "datareporting.policy.dataSubmissionEnabled": false,
  "toolkit.telemetry.reportingpolicy.firstRun": false,
  "app.update.auto": false,
  "browser.startup.homepage_override.mstone": '"ignore"',
  ...(HEADLESS ? { "layout.css.devPixelsPerPx": '"1.4"', "layout.frame_rate": 165 } : {}),
};
writeFileSync(path.join(profile, "user.js"), Object.entries(prefs).map(([k, v]) => `user_pref("${k}", ${v});`).join("\n"));
const firefox = spawn(
  "firefox",
  [...(HEADLESS ? ["--headless", "--width=1828", "--height=1142"] : []), "--profile", profile, "--no-remote", `--remote-debugging-port=${PORT}`],
  { stdio: "ignore", env: { ...process.env, MOZ_ENABLE_WAYLAND: "1", MOZ_REMOTE_ALLOW_SYSTEM_ACCESS: "1" } },
);
const cleanup = () => {
  firefox.kill("SIGKILL");
  rmSync(profile, { recursive: true, force: true });
};
process.on("exit", cleanup);
process.on("SIGINT", () => process.exit(1));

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
await send("session.new", { capabilities: {} });
const evaluate = async (context, expression) => {
  const result = await send("script.evaluate", { expression, target: { context }, awaitPromise: true, resultOwnership: "none" });
  if (result.type === "exception") throw new Error(JSON.stringify(result.exceptionDetails).slice(0, 500));
  return result.result?.value;
};
const chromeContext = (await send("browsingContext.getTree", { "moz:scope": "chrome" })).contexts[0].context;
const chrome = (expression) => evaluate(chromeContext, expression);
if (!HEADLESS) {
  await chrome("window.maximize()");
  await sleep(1500);
}
const gfx = JSON.parse(await chrome("JSON.stringify({ lm: window.windowUtils.layerManagerType, dpr: window.devicePixelRatio })"));
console.error(JSON.stringify(gfx));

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

async function pan(context, width, height) {
  const cx = Math.round(width / 2);
  const cy = Math.round(height / 2);
  const actions = [{ type: "pointerMove", x: cx + 250, y: cy, duration: 0 }, { type: "pointerDown", button: 1 }];
  const steps = Math.round((SECONDS * 1000) / 8);
  for (let i = 0; i <= steps; i++) {
    const t = (i * 8) / 1000;
    actions.push({ type: "pointerMove", x: Math.round(cx + 250 * Math.cos(t * 2)), y: Math.round(cy + 160 * Math.sin(t * 2)), duration: 8 });
  }
  actions.push({ type: "pointerUp", button: 1 });
  await send("input.performActions", { context, actions: [{ type: "pointer", id: "mouse", parameters: { pointerType: "mouse" }, actions }] });
  await send("input.releaseActions", { context });
}

async function wheel(context, width, height) {
  // A wheel notch every 50 ms, in for 0.5 s and out for 0.5 s.
  const actions = [];
  const notches = Math.round((SECONDS * 1000) / 50);
  for (let i = 0; i < notches; i++) {
    actions.push({ type: "scroll", x: Math.round(width / 2), y: Math.round(height / 2), deltaX: 0, deltaY: Math.floor(i / 10) % 2 ? 100 : -100, duration: 0 });
    actions.push({ type: "pause", duration: 50 });
  }
  await send("input.performActions", { context, actions: [{ type: "wheel", id: "wheel", actions }] });
}

const PROFILER_START = `(() => {
  Services.profiler.StopProfiler();
  Services.profiler.StartProfiler(1 << 22, 1, ["markersallthreads", "nostacksampling", "ipcmessages"], ["GeckoMain", "Renderer", "RenderBackend", "Compositor", "WRWorker", "Paint", "SceneBuilder", "DOM Worker"], 0, 0);
  return true;
})()`;
const PROFILER_COLLECT = (from, to) => `(async () => {
  const from = ${from}, to = ${to};
  const profile = await Services.profiler.getProfileDataAsync();
  Services.profiler.StopProfiler();
  const sums = {};
  const walk = (process, label) => {
    const base = process.meta?.startTime ?? 0;
    for (const thread of process.threads || []) {
      const strings = thread.stringTable || [];
      const markers = thread.markers;
      if (!markers) continue;
      const schema = markers.schema;
      for (const row of markers.data) {
        let start = row[schema.startTime];
        let end = row[schema.endTime];
        // Complete intervals only (phase 1); instants and interval halves have a 0 for the other end.
        if (row[schema.phase] !== 1 || start == null || end == null) continue;
        start = Math.max(start + base, from);
        end = Math.min(end + base, to);
        if (end <= start) continue;
        const name = typeof row[schema.name] === "number" ? strings[row[schema.name]] : row[schema.name];
        if (/Awake|^Timer|IPC|Runnable|TTFI|Payload|FRAME_TIME/.test(name) || /Timer|Awake|ProfilerChild/.test(thread.name)) continue;
        const key = (label + ":" + thread.name + ":" + name).replace(/\\s+\\d+$/, "");
        sums[key] = (sums[key] || 0) + (end - start);
      }
    }
    for (const child of process.processes || []) walk(child, child.meta?.processType ?? "child");
  };
  walk(profile, "parent");
  return JSON.stringify(sums);
})()`;

const results = [];
for (let round = 0; round < ROUNDS; round++) {
  for (const page of pages) {
    const { context } = await send("browsingContext.create", { type: "tab" });
    await send("browsingContext.activate", { context });
    const origin = new URL(page.url).origin;
    await send("browsingContext.navigate", { context, url: `${origin}/static/table/css/table.css`, wait: "complete" });
    if (SESSION) await send("storage.setCookie", { cookie: { name: "sessionid", value: { type: "string", value: SESSION }, domain: new URL(page.url).hostname } });
    await evaluate(context, page.off.length ? `localStorage.setItem("table.effectsOff", ${JSON.stringify(JSON.stringify(page.off))})` : `localStorage.removeItem("table.effectsOff")`);
    await send("browsingContext.navigate", { context, url: page.url, wait: "complete" });
    await sleep(4000);
    if (EVAL) await evaluate(context, EVAL);
    const [width, height] = JSON.parse(await evaluate(context, "JSON.stringify([innerWidth, innerHeight])"));
    for (const name of PHASES) {
      if (MARKERS) await chrome(PROFILER_START);
      await evaluate(context, PROBE);
      const t0 = Date.now();
      const from = Number(await chrome("Date.now()"));
      if (name === "pan") await pan(context, width, height);
      else if (name === "wheel") await wheel(context, width, height);
      else await sleep(SECONDS * 1000);
      const elapsed = (Date.now() - t0) / 1000;
      const frames = JSON.parse(await evaluate(context, `(() => { window.__probe.stop = true; return JSON.stringify(window.__probe.frames); })()`));
      const to = Number(await chrome("Date.now()"));
      if (AFTER) console.error("AFTER", page.key, name, await evaluate(context, AFTER));
      if (SHOTS) {
        await sleep(1500);
        const { data } = await send("browsingContext.captureScreenshot", { context });
        writeFileSync(path.join(SHOTS, `${page.key.replace(/~.*/, "")}-${name}-r${round}.png`), Buffer.from(data, "base64"));
      }
      const markers = MARKERS ? JSON.parse(await chrome(PROFILER_COLLECT(from, to))) : null;
      const sorted = [...frames].sort((a, b) => a - b);
      const pick = (q) => sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] || 0;
      const result = {
        page: page.key,
        round,
        phase: name,
        size: `${width}x${height}`,
        fps: frames.length / elapsed,
        avg: frames.reduce((a, b) => a + b, 0) / (frames.length || 1),
        p50: pick(0.5),
        p95: pick(0.95),
        max: sorted.at(-1) || 0,
        over: frames.filter((f) => f > BUDGET).length / (frames.length || 1),
        markers: markers
          ? Object.fromEntries(Object.entries(markers).map(([k, v]) => [k, v / elapsed]).filter(([k, v]) => k !== "__debug" && v > 1).sort((a, b) => b[1] - a[1]).slice(0, 80))
          : undefined,
      };
      results.push(result);
      console.error(JSON.stringify({ ...result, markers: undefined }));
      // Back to the start view between phases.
      await sleep(600);
    }
    await send("browsingContext.close", { context });
  }
}
const median = (list) => [...list].sort((a, b) => a - b)[Math.floor(list.length / 2)];
console.log(`\nFirefox ${HEADLESS ? "headless" : "window"} (${gfx.lm}), DPR ${gfx.dpr.toFixed(3)}, ${results[0]?.size}, ${SECONDS}s per phase, ${ROUNDS} rounds (median); over = frames > ${BUDGET} ms\n`);
console.log("| page | phase | fps | avg ms | p50 ms | p95 ms | max ms | over |\n|---|---|---|---|---|---|---|---|");
for (const page of pages) {
  for (const name of PHASES) {
    const runs = results.filter((r) => r.page === page.key && r.phase === name);
    const m = (key, d = 1) => median(runs.map((r) => r[key])).toFixed(d);
    console.log(`| ${page.key} | ${name} | ${m("fps")} | ${m("avg")} | ${m("p50")} | ${m("p95")} | ${m("max")} | ${(Number(m("over", 3)) * 100).toFixed(0)}% |`);
  }
}
if (MARKERS) {
  console.log("\nProfiler marker time, ms per s (last round):");
  for (const r of results.filter((r) => r.round === ROUNDS - 1)) {
    console.log(`- ${r.page} ${r.phase}: ${Object.entries(r.markers).slice(0, 14).map(([k, v]) => `${k} ${v.toFixed(1)}`).join(", ")}`);
  }
}
const out = option("json", "");
if (out) writeFileSync(out, JSON.stringify(results, null, 2));
process.exit(0);
