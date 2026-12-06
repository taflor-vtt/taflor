// Which WebRender backend and DPR does headless Firefox use with these prefs? node ffprobe.mjs [hw|sw] [dpr]
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
const [mode = "hw", dpr = "1.4", headless = "headless"] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const profile = mkdtempSync(path.join(tmpdir(), "t26-ffprobe-"));
const prefs = {
  ...(dpr !== "native" ? { "layout.css.devPixelsPerPx": `"${dpr}"`, "layout.frame_rate": 165 } : {}),
  "gfx.webrender.software": mode === "sw",
  "gfx.webrender.all": mode === "hw",
  "gfx.canvas.accelerated": mode === "hw",
  "layers.acceleration.force-enabled": mode === "hw",
};
writeFileSync(path.join(profile, "user.js"), Object.entries(prefs).map(([k, v]) => `user_pref("${k}", ${v});`).join("\n"));
const argv = [...(headless === "headless" ? ["--headless"] : []), "--profile", profile, "--no-remote", "--remote-allow-system-access", "--remote-debugging-port=9371", "--width=1828", "--height=1142"];
const ff = spawn("firefox", argv, { stdio: "ignore", env: { ...process.env, MOZ_ENABLE_WAYLAND: "1", MOZ_REMOTE_ALLOW_SYSTEM_ACCESS: "1" } });
process.on("exit", () => { ff.kill("SIGKILL"); rmSync(profile, { recursive: true, force: true }); });
let ws;
for (let i = 0; i < 60 && !ws; i++) { await sleep(500); try { const s = new WebSocket("ws://127.0.0.1:9371/session"); await new Promise((a, b) => { s.onopen = a; s.onerror = b; }); ws = s; } catch {} }
let id = 0; const pending = new Map();
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } };
const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
console.log(JSON.stringify((await send("session.new", { capabilities: {} })).result?.capabilities?.browserVersion));
const tree = await send("browsingContext.getTree", { "moz:scope": "chrome" });
console.log("chrome tree", JSON.stringify(tree).slice(0, 300));
const ctx = tree.result?.contexts?.[0]?.context;
const r = await send("script.evaluate", { expression: `JSON.stringify({ lm: window.windowUtils.layerManagerType, remote: window.windowUtils.layerManagerRemote, dpr: window.devicePixelRatio, wr: Services.prefs.getBoolPref("gfx.webrender.software"), status: (() => { try { const g = Cc["@mozilla.org/gfx/info;1"].getService(Ci.nsIGfxInfo); return { adapter: g.adapterDescription, driver: g.adapterDriverVendor, wrStatus: g.getFeatureStatusStr ? g.getFeatureStatusStr("WEBRENDER") : null }; } catch (e) { return String(e); } })() })`, target: { context: ctx }, awaitPromise: false });
console.log(JSON.stringify(r.result?.result ?? r));
process.exit(0);
