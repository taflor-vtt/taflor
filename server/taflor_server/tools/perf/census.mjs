// Prints the running animations of each page (document.getAnimations) grouped by target class and name.
import { sandbox } from "./sandbox.mjs";
const [session, ...urls] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// A browser of its own (sandbox.mjs): profile, HOME and runtime dir in one temp dir, no session
// bus, the basic password store; the browser's process group and the dir go with the script.
const box = sandbox("t24-census-");
box.spawn("/usr/bin/chromium", ["--headless=new", `--user-data-dir=${box.profile}`, "--password-store=basic", "--no-first-run", "--remote-debugging-port=9368", "--use-angle=default", "--enable-gpu", "--ignore-gpu-blocklist", "about:blank"]);
process.on("exit", box.cleanup);
for (const [signal, code] of [["SIGINT", 130], ["SIGTERM", 143], ["SIGHUP", 129]]) process.on(signal, () => process.exit(code));
let ver; for (let i = 0; i < 50 && !ver; i++) { try { ver = await (await fetch("http://127.0.0.1:9368/json/version")).json(); } catch { await sleep(200); } }
const ws = new WebSocket(ver.webSocketDebuggerUrl); await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = new Map();
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id) { pending.get(m.id)?.(m); pending.delete(m.id); } };
const send = (method, params = {}, sessionId) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params, sessionId })); });
for (const url of urls) {
  const { result: { browserContextId } } = await send("Target.createBrowserContext");
  const { result: { targetId } } = await send("Target.createTarget", { url: "about:blank", browserContextId });
  const { result: { sessionId } } = await send("Target.attachToTarget", { targetId, flatten: true });
  const s = (m, p) => send(m, p, sessionId);
  await s("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
  await s("Network.setCookie", { name: "sessionid", value: session, url: "http://127.0.0.1:8124" });
  await s("Page.navigate", { url }); await sleep(5000);
  const r = await s("Runtime.evaluate", { returnByValue: true, expression: `(() => {
    const out = {};
    for (const a of document.getAnimations()) {
      const t = a.effect?.target; const cls = t ? (t.tagName + "." + [...t.classList].join(".")) : "?";
      const key = cls + " :: " + (a.animationName || a.transitionProperty || a.constructor.name) + " " + a.playState;
      out[key] = (out[key] || 0) + 1;
    }
    return { total: document.getAnimations().length, out, rafs: window.__rafs };
  })()` });
  console.log("==", url, JSON.stringify(r.result.result.value, null, 1));
}
process.exit(0);
