// node check.mjs <session> <url> <expression> [screenshot.png]: evaluates an awaited expression on the page after it settles.
import { writeFileSync } from "node:fs";
import { sandbox } from "./sandbox.mjs";
const [session, url, expression, shot] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// A browser of its own (sandbox.mjs): profile, HOME and runtime dir in one temp dir, no session
// bus, the basic password store; the browser's process group and the dir go with the script.
const box = sandbox("t24-check-");
box.spawn("/usr/bin/chromium", ["--headless=new", `--user-data-dir=${box.profile}`, "--password-store=basic", "--no-first-run", "--remote-debugging-port=9369", "--use-angle=default", "--enable-gpu", "--ignore-gpu-blocklist", "--hide-scrollbars", "about:blank"]);
process.on("exit", box.cleanup);
for (const [signal, code] of [["SIGINT", 130], ["SIGTERM", 143], ["SIGHUP", 129]]) process.on(signal, () => process.exit(code));
let ver; for (let i = 0; i < 50 && !ver; i++) { try { ver = await (await fetch("http://127.0.0.1:9369/json/version")).json(); } catch { await sleep(200); } }
const ws = new WebSocket(ver.webSocketDebuggerUrl); await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = new Map();
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id) { pending.get(m.id)?.(m); pending.delete(m.id); } };
const send = (method, params = {}, sessionId) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params, sessionId })); });
const { result: { browserContextId } } = await send("Target.createBrowserContext");
const { result: { targetId } } = await send("Target.createTarget", { url: "about:blank", browserContextId });
const { result: { sessionId } } = await send("Target.attachToTarget", { targetId, flatten: true });
const s = (m, p) => send(m, p, sessionId);
await s("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
await s("Network.setCookie", { name: "sessionid", value: session, url: "http://127.0.0.1:8124" });
await s("Page.navigate", { url }); await sleep(5000);
const r = await s("Runtime.evaluate", { returnByValue: true, awaitPromise: true, expression });
console.log(JSON.stringify(r.result.result.value ?? r.result));
if (shot) { const { result: { data } } = await s("Page.captureScreenshot", { format: "png" }); writeFileSync(shot, Buffer.from(data, "base64")); }
process.exit(0);
