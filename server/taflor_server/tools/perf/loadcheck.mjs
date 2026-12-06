// Opens the character panel under 2.5 s of network latency and samples the loading line.
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
const [session, url, shot] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const profile = mkdtempSync(path.join(tmpdir(), "t25-load-"));
const chromium = spawn("/usr/bin/chromium", ["--headless=new", `--user-data-dir=${profile}`, "--remote-debugging-port=9379", "--use-angle=default", "--enable-gpu", "--ignore-gpu-blocklist", "about:blank"], { stdio: "ignore" });
process.on("exit", () => chromium.kill("SIGKILL"));
let ver; for (let i = 0; i < 50 && !ver; i++) { try { ver = await (await fetch("http://127.0.0.1:9379/json/version")).json(); } catch { await sleep(200); } }
const ws = new WebSocket(ver.webSocketDebuggerUrl); await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = new Map();
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id) { pending.get(m.id)?.(m); pending.delete(m.id); } };
const send = (method, params = {}, sessionId) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params, sessionId })); });
const { result: { targetId } } = await send("Target.createTarget", { url: "about:blank" });
const { result: { sessionId } } = await send("Target.attachToTarget", { targetId, flatten: true });
const s = (m, p) => send(m, p, sessionId);
await s("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
await s("Network.enable");
await s("Network.setCookie", { name: "sessionid", value: session, url });
await s("Page.navigate", { url }); await sleep(5000);
const src = (await s("Runtime.evaluate", { returnByValue: true, expression: `[...document.querySelectorAll('script[type=importmap]')].map(x => JSON.parse(x.textContent).imports).map(i => Object.values(i).find(v => v.includes('CharacterPanel.js')))[0]` })).result.result.value;
const proto = await s("Runtime.evaluate", { expression: `import(${JSON.stringify(src)}).then(m => m.CharacterPanel.prototype)`, awaitPromise: true });
const objs = await s("Runtime.queryObjects", { prototypeObjectId: proto.result.result.objectId });
const arr = await s("Runtime.callFunctionOn", { objectId: objs.result.objects.objectId, functionDeclaration: "function () { window.__panel = this[0]; return this.length; }", returnByValue: true });
console.log("panels:", arr.result.result.value, "module:", src);
const sample = `(() => { const p = document.querySelector('.table-character-panel'); const l = p.querySelector('.table-character-panel__loading');
  const a = document.getAnimations().find(a => a.animationName === 'table-panel-loading');
  return { loading: p.classList.contains('is-loading'), open: p.classList.contains('is-open'), opacity: getComputedStyle(l).opacity, play: a?.playState, t: Math.round(a?.currentTime ?? -1), transform: getComputedStyle(l, '::before').transform }; })()`;
const ev = async (e) => (await s("Runtime.evaluate", { returnByValue: true, expression: e })).result.result.value;
console.log("before:", JSON.stringify(await ev(sample)));
await s("Network.emulateNetworkConditions", { offline: false, latency: 2500, downloadThroughput: -1, uploadThroughput: -1 });
await ev(`window.__panel.open(1, "Test")`);
for (let i = 0; i < 12; i++) {
  await sleep(250);
  console.log(i * 250 + 250, "ms:", JSON.stringify(await ev(sample)));
  if (i === 5 && shot) { const { result } = await s("Page.captureScreenshot", { format: "png" }); writeFileSync(shot, Buffer.from(result.data, "base64")); }
}
await sleep(3000);
console.log("after:", JSON.stringify(await ev(sample)));
process.exit(0);
