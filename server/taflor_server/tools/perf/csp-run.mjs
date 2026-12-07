// The CSP violation run (SPEC §10.9, M2-9): the table page and the dev harness under the enforced
// policy, in Chromium and Firefox, with the lantern example installed. Every page must load
// without a `securitypolicyviolation` event and without a report on the server.
//
//   node server/taflor_server/tools/perf/csp-run.mjs [--browsers chrome,firefox] [--seconds 8]
//     [--plugin <folder>] [--keep] [--no-canary]
//
// It serves this checkout as production does (DEBUG off, `collectstatic`, static.mjs in front of
// daphne, TABLE_CSP "enforce", TAFLOR_PLUGIN_BUNDLES auto) on the stand-in host, with a scratch
// database (taflor_csp_<pid>, dropped afterwards unless --keep) and data dir. seed.py seeds the T24
// scenes. `manage.py plugin install` installs --plugin (default docs/examples/plugins/lantern)
// and a probe plugin this script writes (`csp-probe`, a T3 plugin whose manifest names
// https://csp-probe.invalid for img-src and connect-src, and whose code loads an image and fetches
// from there), and the seed's game enables both, so every table page loads them. The probe's
// origin must be in the page's policy, and its requests must cause no violation. The pages:
//
//   - the T24 tables (scene, scene-linen) for the GM, the scene for the player and for a visitor
//     without a seat (the access dialog);
//   - the dev harness (static/table/dev.html in its modes, preview and sandbox-like ones among
//     them, and js/dev/*.html), served from the source tree by a server of this script with the
//     table page's policy: its header as the app sends it, a new nonce per response on every
//     <script> of the page, as the table page's template does. These pages get no policy in
//     production, so this only shows they keep to it.
//
// A recorder runs in every page from document start (CDP Page.addScriptToEvaluateOnNewDocument,
// BiDi script.addPreloadScript) and collects the `securitypolicyviolation` events; each page
// idles --seconds. Reports are the server's "CSP report" log lines and the POSTs the dev server
// gets on the report path. Then a canary (unless --no-canary) adds an inline script and an image
// from another origin to one table page per browser, which must give violations and reports, so
// a clean run is not a broken recorder. Exit 0 when the pages are clean (and the canary was
// caught), 1 otherwise. The browsers run in sandbox.mjs; no timing is taken.
import { execFileSync, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { createReadStream, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { sandbox } from "./sandbox.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = execFileSync("git", ["rev-parse", "--show-toplevel"], { cwd: here, encoding: "utf8" }).trim();
const server = path.join(root, "server");
const args = process.argv.slice(2);
const option = (name, fallback) => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 ? args[index + 1] : fallback;
};
const BROWSERS = option("browsers", "chrome,firefox").split(",");
const SECONDS = Number(option("seconds", "8"));
const PLUGIN = path.resolve(option("plugin", path.join(root, "docs", "examples", "plugins", "lantern")));
const KEEP = args.includes("--keep");
const CANARY = !args.includes("--no-canary");
const PYTHON = process.env.AB_PYTHON || path.join(server, ".venv", "bin", "python");
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const log = (...text) => console.error("csp-run:", ...text);

const work = mkdtempSync(path.join(tmpdir(), "taflor-csp-"));
const db = `taflor_csp_${process.pid}`;
const media = path.join(work, "media");
const serverLog = path.join(work, "server.log");
writeFileSync(
  path.join(work, "csp_settings.py"),
  `import os

from taflor_server.standalone.settings import *  # noqa: F403

DEBUG = False
ALLOWED_HOSTS = ["*"]
STATIC_URL = "/static/"
MEDIA_URL = "/media/"
MEDIA_ROOT = os.environ["CSP_MEDIA_ROOT"]
STATIC_ROOT = os.environ["CSP_MEDIA_ROOT"] + "-static"
TABLE_DATA_DIR = os.environ["CSP_DATA_DIR"]
DATABASES["default"]["NAME"] = os.environ["DATABASE_NAME"]  # noqa: F405
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
INSTALLED_APPS = [*INSTALLED_APPS, "taflor_server.testing.standin"]  # noqa: F405
TABLE_HOST = "taflor_server.testing.standin.host.StandInHost"
# The seed doesn't run the setup wizard, whose middleware would send every page to /setup/.
MIDDLEWARE = [entry for entry in MIDDLEWARE if not entry.endswith(".SetupMiddleware")]  # noqa: F405
TABLE_CSP = "enforce"
# The reports, one line each, for this script to count.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"reports": {"class": "logging.FileHandler", "filename": os.environ["CSP_SERVER_LOG"]}},
    "loggers": {"taflor_server.csp": {"handlers": ["reports"], "level": "WARNING", "propagate": False}},
}
`,
);
const env = {
  ...process.env,
  PYTHONPATH: work,
  DJANGO_SETTINGS_MODULE: "csp_settings",
  DATABASE_NAME: db,
  CSP_MEDIA_ROOT: media,
  CSP_DATA_DIR: path.join(work, "data"),
  CSP_SERVER_LOG: serverLog,
  DEBUG: "false",
  SECRET_KEY: randomBytes(32).toString("hex"),
  TABLE_SECURE_COOKIES: "false",
  TAFLOR_PLUGIN_BUNDLES: "auto",
};
const python = (pythonArgs) =>
  execFileSync(PYTHON, pythonArgs, { cwd: server, env, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], maxBuffer: 64 << 20 });

/** The browsers' sandboxes (sandbox.mjs), removed at the end. */
const boxes = [];
/** The children (servers, browsers), each in a process group of its own. */
const children = new Set();
function start(command, commandArgs, options) {
  const child = spawn(command, commandArgs, { ...options, detached: true });
  children.add(child);
  child.on("exit", () => children.delete(child));
  return child;
}
let finished = false;
function cleanup() {
  if (finished) return;
  finished = true;
  for (const box of boxes) box.cleanup();
  for (const child of children) {
    try {
      process.kill(-child.pid, "SIGKILL");
    } catch {}
  }
  if (KEEP) {
    log(`kept ${work} and the database ${db}`);
    return;
  }
  try {
    execFileSync("dropdb", ["--if-exists", "--force", db], { stdio: "ignore" });
  } catch (error) {
    log(`could not drop ${db}: ${error.message}`);
  }
  // Installed plugin files are read-only (installs.staging).
  execFileSync("chmod", ["-R", "u+w", work]);
  rmSync(work, { recursive: true, force: true });
}
process.on("exit", cleanup);
for (const [signal, code] of [["SIGINT", 130], ["SIGTERM", 143], ["SIGHUP", 129]]) process.on(signal, () => process.exit(code));

const freePort = () =>
  new Promise((resolve) => {
    const probe = net.createServer().listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
const reportLines = () => (existsSync(serverLog) ? readFileSync(serverLog, "utf8").split("\n").filter((line) => line.includes("CSP report")) : []);

// -- the app ------------------------------------------------------------------------------------

log("database, static files, seed");
execFileSync("createdb", [db]);
python(["manage.py", "migrate", "--noinput", "-v", "0"]);
python(["manage.py", "collectstatic", "--noinput", "-v", "0"]);
const seedOutput = python(["manage.py", "shell", "-c", `import runpy; runpy.run_path(${JSON.stringify(path.join(here, "seed.py"))}, run_name="__main__")`]);
const seed = JSON.parse(seedOutput.trim().split("\n").filter((line) => line.startsWith("{")).at(-1));
// The probe: plugin origins (§7.3 csp) in a real page. .invalid never resolves, so the requests
// fail on the network, after the policy has let them through.
const PROBE_ORIGIN = "https://csp-probe.invalid";
const probe = path.join(work, "csp-probe");
mkdirSync(probe);
writeFileSync(
  path.join(probe, "table-plugin.json"),
  JSON.stringify({
    manifestVersion: 2,
    id: "csp-probe",
    version: "0.1.0",
    kind: "client",
    title: { en: "CSP probe" },
    api: "^1.0",
    entry: "main.js",
    csp: { "img-src": [PROBE_ORIGIN], "connect-src": [PROBE_ORIGIN] },
  }),
);
writeFileSync(
  path.join(probe, "main.js"),
  `export default {
  activate() {
    const image = new Image();
    image.dataset.cspProbe = "";
    image.src = "${PROBE_ORIGIN}/probe.png";
    document.body.append(image);
    fetch("${PROBE_ORIGIN}/probe.json").catch(() => {});
  },
};
`,
);
const pluginIds = [];
for (const folder of [PLUGIN, probe]) {
  log(`install ${folder}`);
  python(["manage.py", "plugin", "install", folder, "--trust-code", "--yes"]);
  pluginIds.push(JSON.parse(readFileSync(path.join(folder, "table-plugin.json"), "utf8")).id);
}
const pluginId = pluginIds[0];
python([
  "manage.py",
  "shell",
  "-c",
  `from taflor_server import locks; from taflor_server.models import Table; game = Table.objects.get(pk=${Number(seed.tables.scene)}).game; [locks.enable(game, plugin) for plugin in ${JSON.stringify(pluginIds)}]`,
]);

const appPort = await freePort();
const port = await freePort();
const origin = `http://127.0.0.1:${port}`;
const output = { stdio: ["ignore", "ignore", "pipe"] };
start(PYTHON, ["-m", "daphne", "-b", "127.0.0.1", "-p", String(appPort), "taflor_server.standalone.asgi:application"], { cwd: server, env, ...output });
start("node", [path.join(here, "static.mjs"), "--listen", `127.0.0.1:${port}`, "--app", `127.0.0.1:${appPort}`, "--static", `/static/=${media}-static`, "--media", `/media/=${media}`], output);
const tableUrl = (key) => `${origin}/${seed.tables[key]}/`;
let pagePolicy = null;
for (let i = 0; i < 120 && !pagePolicy; i++) {
  await sleep(500);
  try {
    const response = await fetch(tableUrl("scene"), { headers: { cookie: `sessionid=${seed.session}` }, redirect: "manual" });
    if (response.status === 200) pagePolicy = response.headers.get("content-security-policy");
    const body = await response.text();
    for (const plugin of pluginIds) {
      if (pagePolicy && !body.includes(`/plugins/${plugin}/`)) throw new Error(`the table page doesn't load ${plugin}`);
    }
  } catch (error) {
    if (error.message.includes("doesn't load")) throw error;
  }
}
if (!pagePolicy) throw new Error("the table page sent no enforced policy (or the server did not start)");
const policyOf = (header, directive) => header.split(";").map((part) => part.trim().split(/\s+/)).find(([name]) => name === directive)?.slice(1) ?? [];
const probeInPolicy = ["img-src", "connect-src"].every((directive) => policyOf(pagePolicy, directive).includes(PROBE_ORIGIN));

// -- the dev harness, with the table page's policy ----------------------------------------------

const devRoot = path.join(server, "taflor_server", "static");
const devReports = [];
const TYPES = { html: "text/html", js: "text/javascript", mjs: "text/javascript", css: "text/css", json: "application/json", svg: "image/svg+xml", png: "image/png", jpg: "image/jpeg", webp: "image/webp", glb: "model/gltf-binary", woff2: "font/woff2", wav: "audio/wav", ogg: "audio/ogg", mp3: "audio/mpeg" };
const devServer = http.createServer((request, response) => {
  if (request.method === "POST") {
    let body = "";
    request.on("data", (chunk) => (body += chunk));
    request.on("end", () => {
      devReports.push(body.slice(0, 300));
      response.writeHead(204).end();
    });
    return;
  }
  const pathname = decodeURIComponent(new URL(request.url, "http://dev").pathname);
  const file = path.join(devRoot, path.normalize(pathname.replace(/^\/static\//, "/")));
  if (!file.startsWith(devRoot + path.sep) || !existsSync(file) || !statSync(file).isFile()) {
    response.writeHead(404).end();
    return;
  }
  const type = TYPES[path.extname(file).slice(1)] ?? "application/octet-stream";
  if (type !== "text/html") {
    response.writeHead(200, { "content-type": type });
    createReadStream(file).pipe(response);
    return;
  }
  const nonce = randomBytes(16).toString("base64");
  const html = readFileSync(file, "utf8").replace(/<script\b/g, `<script nonce="${nonce}"`);
  const policy = pagePolicy.replace(/'nonce-[^']+'/, `'nonce-${nonce}'`);
  response.writeHead(200, { "content-type": "text/html; charset=utf-8", "content-security-policy": policy });
  response.end(html);
});
const devPort = await freePort();
await new Promise((resolve) => devServer.listen(devPort, "127.0.0.1", resolve));
const devOrigin = `http://127.0.0.1:${devPort}`;
const DEV_MODES = ["", "player", "viewer", "preview", "denied", "denied&anon", "locked", "master", "combat=gm", "noplot", "fog=3"];
const devPages = [
  ...DEV_MODES.map((mode) => ({ key: `dev.html${mode ? `?${mode}` : ""}`, url: `${devOrigin}/static/table/dev.html${mode ? `?${mode}` : ""}` })),
  ...readdirSync(path.join(devRoot, "table", "js", "dev"))
    .filter((name) => name.endsWith(".html"))
    .map((name) => ({ key: `js/dev/${name}`, url: `${devOrigin}/static/table/js/dev/${name}` })),
];
const appPages = [
  { key: "scene (GM)", url: tableUrl("scene"), session: seed.session },
  ...(seed.tables["scene-linen"] ? [{ key: "scene-linen (GM)", url: tableUrl("scene-linen"), session: seed.session }] : []),
  { key: "scene (player)", url: tableUrl("scene"), session: seed.player_session },
  { key: "scene (no seat)", url: tableUrl("scene"), session: null },
];
const pages = [...appPages, ...devPages];

// -- the recorder -------------------------------------------------------------------------------

const RECORDER = `() => {
  const seen = [];
  Object.defineProperty(window, "__cspViolations", { value: seen });
  document.addEventListener("securitypolicyviolation", (event) => {
    seen.push({ directive: event.effectiveDirective, blocked: event.blockedURI, source: event.sourceFile, line: event.lineNumber, sample: event.sample });
  }, true);
}`;
const READ = `JSON.stringify({ violations: window.__cspViolations ?? null, nodes: document.querySelectorAll("#table-root *, body *").length, probe: !!document.querySelector("img[data-csp-probe]") })`;
const CANARY_SCRIPT = `(() => {
  const script = document.createElement("script");
  script.textContent = "window.__canary = 1";
  document.head.append(script);
  const image = new Image();
  image.src = "https://canary.invalid/x.png";
  document.body.append(image);
  return true;
})()`;

/** Chromium over CDP: `visit(page)` returns what READ found after --seconds. */
async function chrome() {
  const box = sandbox("csp-chrome-");
  boxes.push(box);
  const debugPort = await freePort();
  const browser = box.spawn(process.env.CHROMIUM || "/usr/bin/chromium", ["--headless=new", `--user-data-dir=${box.profile}`, "--password-store=basic", "--no-first-run", `--remote-debugging-port=${debugPort}`, "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "about:blank"]);
  children.add(browser);
  let version;
  for (let i = 0; i < 60 && !version; i++) {
    try {
      version = await (await fetch(`http://127.0.0.1:${debugPort}/json/version`)).json();
    } catch {
      await sleep(250);
    }
  }
  const ws = new WebSocket(version.webSocketDebuggerUrl);
  await new Promise((resolve) => (ws.onopen = resolve));
  let id = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message);
      pending.delete(message.id);
    }
  };
  const send = (method, params = {}, sessionId) =>
    new Promise((resolve, reject) => {
      const i = ++id;
      pending.set(i, (message) => (message.error ? reject(new Error(`${method}: ${message.error.message}`)) : resolve(message.result)));
      ws.send(JSON.stringify({ id: i, method, params, sessionId }));
    });
  const open = async (page) => {
    const { browserContextId } = await send("Target.createBrowserContext");
    const { targetId } = await send("Target.createTarget", { url: "about:blank", browserContextId });
    const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
    const s = (method, params) => send(method, params, sessionId);
    await s("Page.enable");
    await s("Page.addScriptToEvaluateOnNewDocument", { source: `(${RECORDER})()` });
    await s("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    if (page.session) await s("Network.setCookie", { name: "sessionid", value: page.session, url: page.url });
    await s("Page.navigate", { url: page.url });
    const evaluate = async (expression) => (await s("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true })).result.value;
    return { evaluate, close: () => send("Target.disposeBrowserContext", { browserContextId }) };
  };
  return { open, stop: () => ws.close() };
}

/** Firefox over WebDriver BiDi, as `chrome`. */
async function firefox() {
  const box = sandbox("csp-firefox-");
  boxes.push(box);
  const debugPort = await freePort();
  const browser = box.spawn("firefox", ["--headless", "--profile", box.profile, "--no-remote", `--remote-debugging-port=${debugPort}`, "--width=1280", "--height=800"]);
  children.add(browser);
  let ws;
  for (let i = 0; i < 60 && !ws; i++) {
    await sleep(500);
    try {
      const socket = new WebSocket(`ws://127.0.0.1:${debugPort}/session`);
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
  const open = async (page) => {
    const { userContext } = await send("browser.createUserContext");
    const { context } = await send("browsingContext.create", { type: "tab", userContext });
    await send("script.addPreloadScript", { functionDeclaration: RECORDER, contexts: [context] });
    if (page.session) {
      await send("storage.setCookie", {
        cookie: { name: "sessionid", value: { type: "string", value: page.session }, domain: new URL(page.url).hostname },
        partition: { type: "storageKey", userContext },
      });
    }
    await send("browsingContext.navigate", { context, url: page.url, wait: "complete" });
    const evaluate = async (expression) => {
      const result = await send("script.evaluate", { expression, target: { context }, awaitPromise: true, resultOwnership: "none" });
      if (result.type === "exception") throw new Error(`page: ${result.exceptionDetails?.text}`);
      return result.result?.value;
    };
    return { evaluate, close: () => send("browser.removeUserContext", { userContext }) };
  };
  return { open, stop: () => ws.close() };
}

// -- the run --------------------------------------------------------------------------------------

const rows = [];
/** The pages where the probe plugin ran: every participant's table page. */
const probeRan = new Set();
const canaries = [];
let violations = 0;
for (const name of BROWSERS) {
  const label = name === "chrome" ? "Chromium" : "Firefox";
  log(`${label}: ${pages.length} pages, ${SECONDS} s each`);
  const browser = name === "chrome" ? await chrome() : name === "firefox" ? await firefox() : null;
  if (!browser) throw new Error(`unknown browser ${name} (chrome, firefox)`);
  for (const page of pages) {
    const tab = await browser.open(page);
    await sleep(SECONDS * 1000);
    const found = JSON.parse(await tab.evaluate(READ));
    await tab.close();
    if (found.violations === null) throw new Error(`${label} ${page.key}: the recorder didn't run`);
    violations += found.violations.length;
    const what = found.violations.map((v) => `${v.directive} ${v.blocked || "inline"}${v.source ? ` (${v.source}:${v.line})` : ""}`);
    if (found.probe) probeRan.add(`${label} ${page.key}`);
    rows.push(`| ${label} | ${page.key} | ${found.nodes} | ${found.probe ? "ran" : "–"} | ${found.violations.length}${what.length ? `: ${[...new Set(what)].slice(0, 3).join("; ")}` : ""} |`);
  }
  if (CANARY) {
    // After the clean pages: an inline script and a foreign image must be caught and reported.
    const before = reportLines().length + devReports.length;
    const tab = await browser.open(appPages[0]);
    await sleep(3000);
    await tab.evaluate(CANARY_SCRIPT);
    await sleep(3000);
    const found = JSON.parse(await tab.evaluate(READ));
    const ran = await tab.evaluate("window.__canary === 1");
    await tab.close();
    await sleep(1000);
    const reported = reportLines().length + devReports.length - before;
    canaries.push({ label, violations: found.violations.length, directives: [...new Set(found.violations.map((v) => v.directive))], ran, reported });
  }
  browser.stop();
}
const reports = reportLines().length + devReports.length - canaries.reduce((sum, canary) => sum + canary.reported, 0);
const canaryOk = canaries.every((canary) => canary.violations >= 2 && !canary.ran && canary.reported >= 1);
const probeOk = probeInPolicy && BROWSERS.every((name) => [...probeRan].some((key) => key.startsWith(name === "chrome" ? "Chromium" : "Firefox")));
const pass = violations === 0 && reports === 0 && canaryOk && probeOk;

const report = [
  `## CSP run (TABLE_CSP enforce): ${pass ? "pass" : "FAIL"}`,
  "",
  `- Checkout: \`${execFileSync("git", ["rev-parse", "--short", "HEAD"], { cwd: root, encoding: "utf8" }).trim()}\`${execFileSync("git", ["status", "--porcelain", "--", "server"], { cwd: root, encoding: "utf8" }).trim() ? " with uncommitted changes" : ""}`,
  `- Served as production: DEBUG off, collectstatic, static.mjs in front of daphne, TAFLOR_PLUGIN_BUNDLES auto, the stand-in host; the T24 seed; \`${pluginId}\` installed from ${path.relative(root, PLUGIN) || PLUGIN} and the probe \`csp-probe\`, both enabled on the scenes' game`,
  `- Probe origin ${PROBE_ORIGIN} in the policy's img-src and connect-src: ${probeInPolicy ? "yes" : "**no**"}; the probe ran on ${probeRan.size} pages${probeOk ? "" : " (**not in every browser**)"}`,
  `- The table page's policy: \`${pagePolicy.replace(/'nonce-[^']+'/, "'nonce-…'")}\``,
  `- Dev harness: served from the source tree with that policy and a nonce per response on its scripts`,
  `- Each page ${SECONDS} s from document start; violations from \`securitypolicyviolation\` events`,
  "",
  "| browser | page | DOM nodes | probe | violations |",
  "|---|---|---|---|---|",
  ...rows,
  "",
  `- Violations on the pages: ${violations}`,
  `- Reports on the server (log lines \`CSP report\` and POSTs to the dev server), the canary's left out: ${reports}`,
  ...(CANARY
    ? canaries.map((canary) => `- Canary in ${canary.label} (an inline script and an image from another origin on ${appPages[0].key}): ${canary.violations} violations (${canary.directives.join(", ")}), inline script ${canary.ran ? "**ran**" : "blocked"}, ${canary.reported} reports logged: ${canary.violations >= 2 && !canary.ran && canary.reported >= 1 ? "caught" : "**not caught**"}`)
    : ["- Canary: off (--no-canary)"]),
];
console.log(report.join("\n"));
devServer.close();
process.exit(pass ? 0 : 1);
