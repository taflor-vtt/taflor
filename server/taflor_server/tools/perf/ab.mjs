// T24 A/B gate (SPEC §13.4, §7.10.3 P-6): this checkout against an older revision, on this
// machine, in headless Chrome and Firefox, with the relative budgets.
//
//   node server/taflor_server/tools/perf/ab.mjs [<rev>] [--b <rev>] [--rounds 3] [--seconds 5]
//     [--loads 5] [--browsers chrome,firefox] [--phases load,idle,pan,drag,wheel,roll,cursors,census]
//     [--patterns <keys>|all] [--tables <keys>] [--out report.md] [--keep] [--partial]
//     [--ports <A>,<B>] [--static prod|prod-h2|debug] [--bundles auto|on|off[,...]] [--xvfb]
//     [--mixed-modes]
//
// <rev> defaults to the merge base of HEAD and main. Side A is <rev>: its whole server/ tree
// (`git archive`, so the Python code, the templates, static/ and plugins/ of that revision), side
// B is this checkout as it is, uncommitted changes included, or with --b that revision's tree
// (the tools then come from this checkout, the code under test from both revisions). Both run
// on one Python environment: this checkout's (`uv sync` in server/), or $AB_PYTHON; the
// browsers are $CHROMIUM (default /usr/bin/chromium) and firefox. --phases runs a subset (the
// budgets of the phases left out are not checked). Each side has its own scratch database
// (taflor_ab_<pid>_a, taflor_ab_<pid>_b, on the server of the libpq environment, dropped
// afterwards unless --keep) and media, seeded with this checkout's seed.py (the S4 busy scene on
// the stand-in host), on 127.0.0.1:<port A> and 127.0.0.2:<port B> (two hosts, so the session
// cookies don't collide). Then perf.mjs (Chrome, phases load, idle, pan, drag, wheel, roll,
// cursors, census) and ffperf.mjs (Firefox, load, idle, pan, drag, wheel) measure both pages alternately for
// --rounds rounds; the medians are compared with the budgets:
//
//   idle    Chrome main-thread task time per s       ≤ +5 %
//   pan     frame time p95, Chrome and Firefox        ≤ +10 %
//   drag    frame time p95, Chrome and Firefox        ≤ +10 %
//   wheel   frame time p95, Chrome and Firefox        ≤ +10 % (zoom; the pan budget)
//   load    navigation to first rendered state, p50   ≤ +10 % (D20; JS modules and KB reported)
//   census  no endless animation of a hidden target that A doesn't have
//
// roll and cursors are reported without a budget, and so is dicetab (Chrome, only when --phases
// names it: --loads fresh pages per round, each opening Settings → Dice until the skins show). Prints a Markdown report (also --out) and
// exits 1 when a budget fails or a measurement is missing (a phase with fewer than 5 frames, a
// drag without a token, a server that died). Without both browsers and every budgeted phase the
// run is partial, says so, and exits 2 unless --partial. SIGINT, SIGTERM and SIGHUP stop the
// servers and browsers (process groups), drop the databases and remove the work dir. Run it on a quiet machine: the
// load average goes into the report.
//
// --static says how the static files are served. prod (the default since PERF-1): as a release
// serves the page, see below. debug (the default of every gate up to 0.8.0): daphne with DEBUG on,
// Django's static view answers every module request, and the plugins run their sources. prod: as
// a production host does it, DEBUG off (asset versions and import maps computed once per process;
// only the page config's "debug" flag is set, by a middleware, so the tools reach the client),
// `collectstatic` into each side's static dir, and static.mjs in front of daphne on the side's
// port, serving /static/ and /media/ from disk with nginx's headers and proxying the rest.
// prod-h2: the same over TLS and HTTP/2 only (websockets by extended CONNECT), as production speaks
// it: a self-signed certificate made per run in the work dir (openssl) for 127.0.0.1 and 127.0.0.2,
// trusted only by the tools' own browsers (Chrome: that key's SPKI hash, --spki; Firefox: its BiDi
// session's acceptInsecureCerts), never by a system or user trust store; the app runs behind the
// front as behind nginx (TABLE_BEHIND_PROXY, X-Forwarded-*, Secure cookies).
//
// --bundles A,B (or one value for both): each side's TAFLOR_PLUGIN_BUNDLES, auto (bundles without
// DEBUG), on or off. The default is on with --static prod and prod-h2, auto with debug. Where that means bundles and the revision has the
// bundler (scripts/bundle), the side builds them before collectstatic (npm ci --ignore-scripts with
// the npm cache in the work dir, then bundle-plugins.mjs). Such a side must then run every bundle:
// `manage.py check` without taflor_server.W001 and `_bundle/` modules in the served page's import
// map, or the run stops. The report says per side what was served, so no run measures the sources
// by accident. B from the working tree (no --b) is not built into: its bundles must exist.
//
// --xvfb: Firefox runs headful on a private Xvfb per tool run (ffperf.mjs --xvfb, xvfb.mjs), so
// the table gets WebGL and its 3D layer, which headless Firefox lacks on a host without a GPU
// display. Firefox then draws WebGL in software (Mesa llvmpipe). The run stops when its pages get
// no WebGL2 context. Chrome stays headless: it reaches the GPU through ANGLE (--angle) already, and
// its numbers stay comparable with earlier gates. Firefox numbers with and without --xvfb are not.
import { execFileSync, spawn, spawnSync } from "node:child_process";
import net from "node:net";
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync, readFileSync } from "node:fs";
import os, { loadavg, tmpdir } from "node:os";
import { X509Certificate, createHash, randomBytes } from "node:crypto";
import http2 from "node:http2";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const option = (name, fallback) => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 ? args[index + 1] : fallback;
};
const flags = new Set(["--keep", "--partial", "--xvfb", "--mixed-modes"]);
const valued = new Set(args.flatMap((arg, i) => (arg.startsWith("--") && !flags.has(arg) ? [i, i + 1] : [])));
const positional = args.filter((arg, i) => !valued.has(i) && !flags.has(arg));
const ROUNDS = option("rounds", "3");
const SECONDS = option("seconds", "5");
const LOADS = option("loads", "5");
const BROWSERS = option("browsers", "chrome,firefox").split(",");
const unknownBrowser = BROWSERS.find((browser) => browser !== "chrome" && browser !== "firefox");
if (unknownBrowser) throw new Error(`unknown browser ${unknownBrowser} (chrome, firefox)`);
const PARTIAL_OK = args.includes("--partial");
const [PORT_A, PORT_B] = (option("ports", "") || "0,0").split(",").map(Number);
const KEEP = args.includes("--keep");
/** Firefox headful on a private Xvfb, with WebGL (ffperf.mjs --xvfb). */
const XVFB = args.includes("--xvfb");
const OUT = option("out", "");
const STATIC = option("static", "prod");
if (!["debug", "prod", "prod-h2"].includes(STATIC)) throw new Error(`unknown --static ${STATIC} (debug, prod, prod-h2)`);
/** Production-style static files (prod, prod-h2); over TLS and HTTP/2 (prod-h2). */
const PROD = STATIC !== "debug";
const H2 = STATIC === "prod-h2";
const BUNDLE_MODES = ["auto", "on", "off"];
const BUNDLES = (() => {
  const values = option("bundles", STATIC === "debug" ? "auto" : "on").split(",");
  const [a, b = a] = values;
  if (values.length > 2 || ![a, b].every((mode) => BUNDLE_MODES.includes(mode))) throw new Error(`--bundles takes one or two of ${BUNDLE_MODES.join(", ")}, comma-separated`);
  return { a, b };
})();
/** Whether A and B may run their plugins differently (bundles on one side, sources on the other). */
const MIXED_MODES = args.includes("--mixed-modes");
/** Whether a side's mode means bundles: on, or auto without DEBUG. */
const bundlesMeant = (key) => BUNDLES[key] === "on" || (BUNDLES[key] === "auto" && PROD);
const ALL_PHASES = ["load", "idle", "pan", "drag", "wheel", "roll", "cursors", "census"];
// Phases only run when --phases names them.
const EXTRA_PHASES = ["dicetab", "loadtrace", "loadtimeline"];
const PHASES = option("phases", ALL_PHASES.join(",")).split(",");
const unknownPhase = PHASES.find((phase) => !ALL_PHASES.includes(phase) && !EXTRA_PHASES.includes(phase));
if (unknownPhase) throw new Error(`unknown phase ${unknownPhase}`);
const has = (phase) => PHASES.includes(phase);
const CHROME_PHASES = [...ALL_PHASES, ...EXTRA_PHASES].filter(has);
const FIREFOX_PHASES = ["load", "idle", "pan", "drag", "wheel", "loadtimeline"].filter(has);
// A gate result needs both browsers and every phase with a budget.
const COMPLETE = BROWSERS.includes("chrome") && BROWSERS.includes("firefox") && ["load", "idle", "pan", "drag", "census"].every(has);
/** A frame phase with fewer frames than this measured nothing. */
const MIN_FRAMES = 5;
const REV_B = option("b", "");
// The seeded tables to measure: "scene" (the busy scene), or with --patterns the scene with each
// cloth pattern (seed.py's "scene-<key>" tables; "all" for every pattern of the revision).
const PATTERNS = option("patterns", "");
const TABLES_OPTION = option("tables", "");
/** The tables measured; set once both sides are seeded. */
let TABLES = ["scene"];
/** The page key of a side's table for perf.mjs/ffperf.mjs: just the side for the one table. */
const pk = (side, table) => (TABLES.length === 1 ? side : `${side}:${table}`);

const git = (...command) => execFileSync("git", command, { cwd: here, encoding: "utf8" }).trim();
const root = git("rev-parse", "--show-toplevel");
const rev = positional[0] || git("merge-base", "HEAD", "main");
const shaA = git("rev-parse", "--short", `${rev}^{commit}`);
const subjectA = git("log", "-1", "--format=%s", shaA);
const shaB = git("rev-parse", "--short", `${REV_B || "HEAD"}^{commit}`);
const subjectB = git("log", "-1", "--format=%s", shaB);
const dirty = !REV_B && git("status", "--porcelain", "--", ":/server").length > 0;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const log = (...text) => console.error("ab:", ...text);

const work = mkdtempSync(path.join(tmpdir(), "taflor-ab-"));
/** prod-h2: the run's self-signed certificate (in the work dir) and its key's SPKI hash for Chrome. */
const tls = H2 ? makeCertificate() : null;
function makeCertificate() {
  const cert = path.join(work, "gate-cert.pem");
  const key = path.join(work, "gate-key.pem");
  execFileSync("openssl", ["req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2",
    "-subj", "/CN=taflor-gate", "-addext", "subjectAltName=IP:127.0.0.1,IP:127.0.0.2", "-keyout", key, "-out", cert], { stdio: "ignore" });
  const pem = readFileSync(cert);
  const spki = createHash("sha256").update(new X509Certificate(pem).publicKey.export({ type: "spki", format: "der" })).digest("base64");
  return { cert, key, pem, spki };
}
const sides = {
  a: { label: `A ${shaA}`, dir: path.join(work, "a", "server"), host: "127.0.0.1", port: PORT_A, db: `taflor_ab_${process.pid}_a` },
  b: { label: `B ${shaB}${dirty ? "+" : ""}`, dir: REV_B ? path.join(work, "b", "server") : path.join(root, "server"), host: "127.0.0.2", port: PORT_B, db: `taflor_ab_${process.pid}_b` },
};

// The settings of both servers: the standalone ones on the stand-in host, scratch database and
// media from the environment (scratch_settings.py of the revision is not used, A may predate it).
writeFileSync(
  path.join(work, "ab_settings.py"),
  `import os

os.environ.setdefault("DEBUG", "true")

from taflor_server.standalone.settings import *  # noqa: F403

# On with --static debug, off with --static prod (ab.mjs sets the environment).
DEBUG = os.environ["DEBUG"] == "true"
ALLOWED_HOSTS = ["*"]
STATIC_URL = "/static/"
MEDIA_URL = "/media/"
MEDIA_ROOT = os.environ["AB_MEDIA_ROOT"]
STATIC_ROOT = os.environ["AB_MEDIA_ROOT"] + "-static"
DATABASES["default"]["NAME"] = os.environ["DATABASE_NAME"]  # noqa: F405
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
INSTALLED_APPS = [*INSTALLED_APPS, "taflor_server.testing.standin"]  # noqa: F405
TABLE_HOST = "taflor_server.testing.standin.host.StandInHost"
# The seed doesn't run the standalone setup wizard (M1-7), whose middleware would send every page
# to /setup/.
MIDDLEWARE = [entry for entry in MIDDLEWARE if not entry.endswith(".SetupMiddleware")]  # noqa: F405
if not DEBUG:
    # The tools reach the client through #table-root.tableClient, which the page only sets with
    # its config's "debug" (settings.DEBUG); ab_expose.py sets that flag alone (outermost).
    MIDDLEWARE = ["ab_expose.ExposeTableClient", *MIDDLEWARE]  # noqa: F405
`,
);
// --static prod: the page config's "debug" (which only exposes #table-root.tableClient, in A and B)
// on, with DEBUG itself off. Sync and async, so daphne needs no thread for it.
writeFileSync(
  path.join(work, "ab_expose.py"),
  `from asgiref.sync import iscoroutinefunction, markcoroutinefunction

FLAG_OFF = b'"debug": false'
FLAG_ON = b'"debug": true'


class ExposeTableClient:
    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        self.is_async = iscoroutinefunction(get_response)
        if self.is_async:
            markcoroutinefunction(self)

    def __call__(self, request):
        if self.is_async:
            return self._async_call(request)
        return self._expose(self.get_response(request))

    async def _async_call(self, request):
        return self._expose(await self.get_response(request))

    @staticmethod
    def _expose(response):
        if response.streaming or not response.get("Content-Type", "").startswith("text/html"):
            return response
        body = response.content
        if b'id="table-config"' not in body or FLAG_OFF not in body:
            return response
        response.content = body.replace(FLAG_OFF, FLAG_ON, 1)
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response
`,
);

/**
 * The child processes (servers, perf.mjs, ffperf.mjs), each in its own process group, so killing
 * the group takes the browsers they started too.
 */
const children = new Set();
const servers = [];
let finishing = false;

/** Spawns `command` in a process group of its own. */
function start(command, commandArgs, options) {
  const child = spawn(command, commandArgs, { ...options, detached: true });
  children.add(child);
  child.on("exit", () => children.delete(child));
  return child;
}

function killGroups(signal, all = [...children, ...servers]) {
  for (const child of all) {
    try {
      process.kill(-child.pid, signal);
    } catch {}
  }
}

/**
 * What is left of the run after the groups: the tools' browsers run in process groups of their
 * own (sandbox.mjs) and go with the tool's own cleanup; should a tool have died first (SIGKILL),
 * its browser still holds a profile inside the work dir, which finds it.
 */
function killStragglers() {
  try {
    execFileSync("pkill", ["-KILL", "-f", `${work.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/`], { stdio: "ignore" });
  } catch {
    // Nothing left (pkill exits 1).
  }
}

function dropDatabases() {
  for (const side of Object.values(sides)) {
    try {
      execFileSync("dropdb", ["--if-exists", "--force", side.db], { stdio: "ignore" });
    } catch (error) {
      log(`could not drop ${side.db}: ${error.message}`);
    }
  }
}

/** Stops every child (TERM, then KILL after 5 s), drops the databases, removes the work dir. */
async function finish(code) {
  // Once finishing, nobody goes on (no report after a signal).
  if (finishing) return new Promise(() => {});
  finishing = true;
  killGroups("SIGTERM");
  for (let i = 0; i < 50 && children.size; i++) await sleep(100);
  // A child that didn't exit by then; then anything still running from the work dir.
  killGroups("SIGKILL");
  killStragglers();
  if (KEEP) log(`kept ${work} and the databases ${sides.a.db}, ${sides.b.db}`);
  else {
    dropDatabases();
    rmSync(work, { recursive: true, force: true });
  }
  process.exit(code);
}
// Last resort when node exits some other way: nothing can be awaited here.
process.on("exit", () => {
  if (finishing) return;
  killGroups("SIGKILL");
  killStragglers();
  if (!KEEP) {
    dropDatabases();
    rmSync(work, { recursive: true, force: true });
  }
});
process.on("SIGINT", () => finish(130));
process.on("SIGTERM", () => finish(143));
process.on("SIGHUP", () => finish(129));
// A closed ssh session or pipe must not end the run before the cleanup.
process.stdout.on("error", () => {});
process.stderr.on("error", () => {});

/** The Python of this checkout's environment (`uv sync` in server/ makes it). */
const PYTHON = process.env.AB_PYTHON || path.join(root, "server", ".venv", "bin", "python");

/** The environment of a side's Python: its settings, database and media. */
const sideEnv = (side) => ({
  ...process.env,
  PYTHONPATH: work,
  DJANGO_SETTINGS_MODULE: "ab_settings",
  DATABASE_NAME: side.db,
  AB_MEDIA_ROOT: path.join(work, `media-${side === sides.a ? "a" : "b"}`),
  ...(PATTERNS ? { PATTERNS } : {}),
  // Production settings need a secret key; the cookies are not Secure over the gate's plain HTTP.
  ...(!PROD ? { DEBUG: "true" } : { DEBUG: "false", SECRET_KEY, TABLE_SECURE_COOKIES: H2 ? "true" : "false" }),
  // Behind TLS the app trusts the front's X-Forwarded-* (as behind nginx) and hands out wss:.
  ...(H2 ? { TABLE_BEHIND_PROXY: "true" } : {}),
  TAFLOR_PLUGIN_BUNDLES: BUNDLES[side === sides.a ? "a" : "b"],
});
/** The secret key of both sides with --static prod, new per run. */
const SECRET_KEY = randomBytes(32).toString("hex");

/** Python of the environment, run in a side's server dir, on its settings. */
function python(side, pythonArgs) {
  return execFileSync(PYTHON, pythonArgs, { cwd: side.dir, env: sideEnv(side), encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], maxBuffer: 64 << 20 });
}

/** Whether `path` exists in the commit `sha`. */
function hasPath(sha, file) {
  try {
    execFileSync("git", ["-C", root, "cat-file", "-e", `${sha}:${file}`], { stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

/**
 * Builds a side's plugin bundles when its mode means bundles and the revision has the bundler, and
 * checks with `manage.py check` that every code plugin runs its bundle (no W001). Returns what the
 * side serves, for the report: {meant, available, built, why}. `available` is whether the revision
 * has bundles at all, `built` whether this run built them (not into the working tree).
 */
function prepareBundles(key, side) {
  const mode = BUNDLES[key];
  if (!bundlesMeant(key)) return { meant: false, available: false, built: false, why: `TAFLOR_PLUGIN_BUNDLES=${mode}${mode === "auto" ? " with DEBUG" : ""}` };
  const bundler = path.join(side.dir, "..", "scripts", "bundle");
  const local = side.dir === path.join(root, "server");
  if (!local && !existsSync(bundler)) return { meant: true, available: false, built: false, why: "this revision has no plugin bundles" };
  if (!local) {
    log(`side ${key}: build the plugin bundles`);
    const env = { ...process.env, npm_config_cache: path.join(work, "npm-cache"), npm_config_update_notifier: "false", npm_config_audit: "false", npm_config_fund: "false" };
    execFileSync("npm", ["ci", "--ignore-scripts", "--no-audit", "--no-fund"], { cwd: bundler, env, stdio: ["ignore", "ignore", "pipe"] });
    execFileSync("node", ["bundle-plugins.mjs"], { cwd: bundler, env, stdio: ["ignore", "ignore", "pipe"] });
    // The standalone host's own plugins (its TABLE_HOST_PLUGIN_DIRS), which a release bundles too
    // (scripts/build-packages.sh, the Dockerfile).
    const hostPlugins = path.join(side.dir, "taflor_server", "standalone", "characters", "table_plugins");
    if (existsSync(hostPlugins)) {
      execFileSync("node", ["bundle-plugins.mjs", "--plugins", hostPlugins], { cwd: bundler, env, stdio: ["ignore", "ignore", "pipe"] });
    }
  }
  // The check prints its warnings on stderr and exits 0 with them.
  const check = spawnSync(PYTHON, ["manage.py", "check"], { cwd: side.dir, env: sideEnv(side), encoding: "utf8" });
  if (check.status !== 0) throw new Error(`side ${key}: manage.py check failed:\n${check.stderr}${check.stdout}`);
  if (check.stderr.includes("taflor_server.W001") || check.stdout.includes("taflor_server.W001")) {
    throw new Error(`side ${key}: bundles are meant (--bundles ${mode}) but plugins run their sources (W001):\n${check.stderr}${local ? "\nBuild the bundles in the working tree or pass --bundles off." : ""}`);
  }
  return { meant: true, available: true, built: !local, why: "" };
}

/** After a side's server is up: the plugins whose bundles its page's import map lists; none unless meant. */
function servedBundles(key, side, page) {
  const plugins = new Set([...page.matchAll(/table\/plugins\/([^/"]+)\/_bundle\//g)].map((match) => match[1]));
  side.bundles.plugins = plugins.size;
  const expected = side.bundles.meant && side.bundles.available;
  if (expected && !plugins.size) throw new Error(`side ${key}: bundles are meant, but the page's import map lists no _bundle/ module`);
  if (!expected && plugins.size) throw new Error(`side ${key}: bundles are not meant (${side.bundles.why}), but the page lists ${plugins.size} plugins' bundles`);
}

/** The report's words for what a side served. */
/** A side's mode: how the static files are served and whether its plugins run their bundles. */
function sideMode(side) {
  const { meant, available } = side.bundles;
  return `${STATIC}, ${meant && available ? "bundles" : "sources"}`;
}

function bundlesNote(side) {
  const { meant, available, built, plugins, why } = side.bundles;
  if (meant && available) return `bundles (${plugins} plugins' bundles in the import map, no W001${built ? ", built for this run" : ""})`;
  return `the plugins' source modules (${why})`;
}

/** Runs a node script of these tools as a child; rejects when it fails. */
function runTool(script, toolArgs) {
  return new Promise((resolve, reject) => {
    // Their browser profiles go into the work dir.
    const child = start("node", [path.join(here, script), ...toolArgs], { stdio: ["ignore", "ignore", "inherit"], env: { ...process.env, TMPDIR: work } });
    child.on("error", reject);
    child.on("exit", (code, signal) => (code === 0 ? resolve() : reject(new Error(`${script} exited with ${code ?? signal}`))));
  });
}

/**
 * GET a page with a cookie, without following redirects: {status, text()}. Over prod-h2 by HTTP/2
 * with the run's certificate as the only trusted one (fetch() can't be told to trust it).
 */
function getPage(url, cookie) {
  if (!tls) return fetch(url, { redirect: "manual", headers: { cookie } });
  return new Promise((resolve, reject) => {
    const session = http2.connect(new URL(url).origin, { ca: tls.pem });
    session.on("error", reject);
    const stream = session.request({ ":path": new URL(url).pathname, cookie });
    let status = 0;
    let body = "";
    stream.on("response", (headers) => (status = headers[":status"]));
    stream.on("data", (chunk) => (body += chunk));
    stream.on("end", () => {
      session.close();
      resolve({ status, text: async () => body });
    });
    stream.on("error", (error) => {
      session.destroy();
      reject(error);
    });
  });
}

/** A free port on `host` (the system picks it), or `port` after checking nobody listens there. */
function freePort(host, port) {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once("error", (error) => reject(new Error(`${host}:${port} is in use (${error.code}): pick other --ports`)));
    probe.listen(port, host, () => {
      const { port: chosen } = probe.address();
      probe.close(() => resolve(chosen));
    });
  });
}

let results = {};
const notes = [];
/** What a repeat of the Firefox run needs (pages and cookies). */
let firefoxRun = null;
let load = "";
let loadAfter = "";
async function measure() {
  log(`A = ${shaA} (${subjectA}), B = ${shaB}${dirty ? " with uncommitted changes" : ""}; work dir ${work}`);
  if (REV_B) log(`tools from ${git("rev-parse", "--short", "HEAD")}`);
  for (const [key, sha] of [["a", shaA], ...(REV_B ? [["b", shaB]] : [])]) {
    const tar = path.join(work, `${key}.tar`);
    mkdirSync(path.join(work, key));
    // The plugin bundler, where the revision has it and the side runs bundles.
    const bundler = bundlesMeant(key) && hasPath(sha, "scripts/bundle");
    execFileSync("git", ["-C", root, "archive", `--output=${tar}`, sha, "server", ...(bundler ? ["scripts/bundle"] : [])]);
    execFileSync("tar", ["-xf", tar, "-C", path.join(work, key)]);
  }

  const seed = path.join(here, "seed.py");
  for (const [key, side] of Object.entries(sides)) {
    execFileSync("createdb", [side.db]);
    const where = python(side, ["-c", "import taflor_server; print(taflor_server.__file__)"]).trim();
    if (!where.startsWith(side.dir)) throw new Error(`side ${key} imports taflor_server from ${where}, not ${side.dir}`);
    log(`side ${key}: migrate and seed`);
    python(side, ["manage.py", "migrate", "--noinput"]);
    const output = python(side, ["manage.py", "shell", "-c", `import runpy; runpy.run_path(${JSON.stringify(seed)}, run_name="__main__")`]);
    side.seed = JSON.parse(output.trim().split("\n").filter((line) => line.startsWith("{")).at(-1));
    side.bundles = prepareBundles(key, side);
    if (PROD) {
      log(`side ${key}: collectstatic`);
      python(side, ["manage.py", "collectstatic", "--noinput", "-v", "0"]);
    }
  }
  // A and B in different modes measure the mode, not the change: refuse unless asked for.
  const modeA = sideMode(sides.a);
  const modeB = sideMode(sides.b);
  if (modeA !== modeB && !MIXED_MODES) {
    throw new Error(
      `A would run ${modeA}${sides.a.bundles.why ? ` (${sides.a.bundles.why})` : ""}, B ${modeB}${sides.b.bundles.why ? ` (${sides.b.bundles.why})` : ""}. ` +
        "Runs of different modes are no comparison. Run both sides in one mode (--static debug for revisions without the bundler), " +
        "or pass --mixed-modes to measure the mode itself.",
    );
  }
  // Tables both sides have; with --patterns a pattern only one side knows is noted, not measured.
  const wanted = TABLES_OPTION ? TABLES_OPTION.split(",") : PATTERNS ? Object.keys(sides.b.seed.tables).filter((key) => key.startsWith("scene-")) : ["scene"];
  const only = (side, other) => Object.keys(side.seed.tables).filter((key) => key.startsWith("scene-") && !(key in other.seed.tables));
  for (const [key, side] of Object.entries(sides)) {
    for (const pattern of side.seed.skipped_patterns ?? []) notes.push(`pattern ${pattern} is unknown on ${key.toUpperCase()}: not seeded there`);
  }
  for (const key of only(sides.a, sides.b)) notes.push(`table ${key} is on A only: not measured`);
  for (const key of only(sides.b, sides.a)) notes.push(`table ${key} is on B only: not measured`);
  TABLES = wanted.filter((key) => key in sides.a.seed.tables && key in sides.b.seed.tables);
  const missing = wanted.filter((key) => !TABLES.includes(key));
  if (TABLES_OPTION && missing.length) throw new Error(`tables not seeded on both sides: ${missing.join(", ")}`);
  if (!TABLES.length) throw new Error(`no table to measure (seeded: ${Object.keys(sides.b.seed.tables).join(", ")})`);
  log(`tables: ${TABLES.join(", ")}`);

  for (const [key, side] of Object.entries(sides)) {
    side.port = await freePort(side.host, side.port);
    side.origin = `${H2 ? "https" : "http"}://${side.host}:${side.port}`;
    side.url = `${side.origin}/${side.seed.tables[TABLES[0]]}/`;
    // With --static prod daphne listens on a port of its own behind static.mjs on the side's port.
    const appPort = PROD ? await freePort(side.host, 0) : side.port;
    if (PROD) {
      const media = sideEnv(side).AB_MEDIA_ROOT;
      const front = start("node", [path.join(here, "static.mjs"), "--listen", `${side.host}:${side.port}`, "--app", `${side.host}:${appPort}`, "--static", `/static/=${media}-static`, "--media", `/media/=${media}`, ...(tls ? ["--tls", `${tls.cert},${tls.key}`] : [])], {
        stdio: ["ignore", "ignore", "pipe"],
      });
      front.key = `${key} (static.mjs)`;
      front.errors = "";
      front.stderr.on("data", (chunk) => (front.errors = (front.errors + chunk).slice(-4000)));
      front.on("exit", (code, signal) => !finishing && log(`front server ${key} exited with ${code ?? signal}:\n${front.errors}`));
      servers.push(front);
    }
    const server = start(PYTHON, ["-m", "daphne", "-b", side.host, "-p", String(appPort), "taflor_server.standalone.asgi:application"], {
      cwd: side.dir,
      env: sideEnv(side),
      stdio: ["ignore", "ignore", "pipe"],
    });
    server.key = key;
    server.errors = "";
    server.stderr.on("data", (chunk) => (server.errors = (server.errors + chunk).slice(-4000)));
    server.on("exit", (code, signal) => !finishing && log(`server ${key} exited with ${code ?? signal}:\n${server.errors}`));
    servers.push(server);
    // Up, ours (still running: nobody else answered), and the table page of the seed for the GM.
    let response = null;
    for (let i = 0; !response; i++) {
      if (server.exitCode !== null) throw new Error(`server ${key} exited with ${server.exitCode}:\n${server.errors}`);
      try {
        response = await getPage(side.url, `sessionid=${side.seed.session}`);
      } catch {
        if (i > 150) throw new Error(`server ${key} did not start:\n${server.errors}`);
        await sleep(200);
      }
    }
    const page = await response.text();
    if (server.exitCode !== null || response.status !== 200 || !page.includes("table-root")) {
      throw new Error(`side ${key}: ${side.url} answered ${response.status}, not the table page:\n${page.slice(0, 600)}\n${server.errors}`);
    }
    servedBundles(key, side, page);
  }

  const pages = TABLES.flatMap((table) => ["a", "b"].map((key) => `${pk(key, table)}=${sides[key].origin}/${sides[key].seed.tables[table]}/`)).join(",");
  const cookies = `${sides.a.host}=${sides.a.seed.session},${sides.b.host}=${sides.b.seed.session}`;
  const playerCookies = `${sides.a.host}=${sides.a.seed.player_session},${sides.b.host}=${sides.b.seed.player_session}`;
  load = loadavg().map((value) => value.toFixed(1)).join(", ");
  for (const browser of BROWSERS) {
    const json = path.join(work, `${browser}.json`);
    const common = ["--pages", pages, "--cookies", cookies, "--rounds", ROUNDS, "--seconds", SECONDS, "--loads", LOADS, "--json", json];
    log(`${browser}: ${ROUNDS} rounds`);
    // The browser's debugging port: a free one, not the tools' fixed defaults.
    common.push("--port", String(await freePort("127.0.0.1", 0)));
    if (browser === "chrome") {
      if (!CHROME_PHASES.length) continue;
      await runTool("perf.mjs", [...common, "--player-cookies", playerCookies, "--phases", CHROME_PHASES.join(","), ...(tls ? ["--spki", tls.spki] : [])]);
    } else {
      if (!FIREFOX_PHASES.length) continue;
      await runTool("ffperf.mjs", [...common, "--phases", FIREFOX_PHASES.join(","), ...(tls ? ["--insecure-certs"] : []), ...(XVFB ? ["--xvfb"] : [])]);
      firefoxRun = { pages, cookies };
    }
    results[browser] = JSON.parse(readFileSync(json, "utf8"));
  }
  loadAfter = loadavg().map((value) => value.toFixed(1)).join(", ");
}

try {
  await measure();
} catch (error) {
  log(error.stack || String(error));
  await finish(1);
}

// --- the report ---------------------------------------------------------------------------------

const median = (list) => {
  const values = list.filter((value) => typeof value === "number" && Number.isFinite(value)).sort((a, b) => a - b);
  return values.length ? values[Math.floor(values.length / 2)] : null;
};
const of = (browser, page, phase) => (results[browser] || []).filter((r) => r.page === page && r.phase === phase);
/** The median of a measure; runs that missed (no token to drag, no load done) don't count. */
const metric = (browser, page, phase, key) => {
  if (key === "loads") return median(of(browser, page, "load").flatMap((r) => r.loads));
  const runs = of(browser, page, phase).filter((r) => r.tokenFound !== false && (phase === "load" ? r.loads.length : r.frames >= MIN_FRAMES));
  return median(runs.map((r) => r[key]));
};
const fmt = (value, digits = 1) => (value === null || value === undefined ? "–" : value.toFixed(digits));
const version = (command) => {
  try {
    return execFileSync(command, ["--version"], { encoding: "utf8" }).trim();
  } catch {
    return command;
  }
};

// Headless Firefox draws in software (no WebGL on the gate host), and its cold load and pan swing
// past their budgets on identical code (report-S4-baseline.md). So a Firefox load, pan or wheel
// over budget is measured again before the verdict, load with REPEAT_LOADS cold loads per round,
// pan and wheel with twice the rounds, and only the repeat counts. Above REPEAT_UP_TO (about twice the noise
// of identical code) there is no second chance: that is a FAIL. Chrome, and Firefox idle and
// drag, count as measured.
const REPEAT_LOADS = 10;
const REPEAT_UP_TO = 0.3;
const growthOf = (browser, phase, table) => {
  const key = phase === "load" ? "loads" : "p95";
  const a = metric(browser, pk("a", table), phase, key);
  const b = metric(browser, pk("b", table), phase, key);
  return a !== null && b !== null && a > 0 ? b / a - 1 : null;
};
/** `${phase} ${table}` of the Firefox measures taken again. */
const repeated = new Set();
const repeatRounds = { load: Number(ROUNDS), pan: Number(ROUNDS) * 2, wheel: Number(ROUNDS) * 2 };
if (results.firefox) {
  const again = TABLES.flatMap((table) =>
    ["load", "pan", "wheel"]
      .filter((phase) => {
        const growth = growthOf("firefox", phase, table);
        return FIREFOX_PHASES.includes(phase) && growth !== null && growth > 0.1 && growth <= REPEAT_UP_TO;
      })
      .map((phase) => ({ phase, table })),
  );
  if (again.length) {
    const phases = [...new Set(again.map((each) => each.phase))];
    const tables = new Set(again.map((each) => each.table));
    const rounds = Math.max(...phases.map((phase) => repeatRounds[phase]));
    for (const phase of phases) repeatRounds[phase] = rounds;
    log(`firefox: ${again.map((each) => `${each.phase} ${each.table}`).join(", ")} over budget, measuring again (${REPEAT_LOADS} loads per round, ${rounds} rounds)`);
    const json = path.join(work, "firefox-repeat.json");
    const pages = firefoxRun.pages.split(",").filter((spec) => TABLES.length === 1 || tables.has(spec.slice(spec.indexOf(":") + 1, spec.indexOf("="))));
    try {
      await runTool("ffperf.mjs", [
        "--pages", pages.join(","), "--cookies", firefoxRun.cookies, "--rounds", String(rounds), "--seconds", SECONDS,
        "--loads", String(REPEAT_LOADS), "--json", json, "--port", String(await freePort("127.0.0.1", 0)), "--phases", phases.join(","),
        ...(tls ? ["--insecure-certs"] : []),
        ...(XVFB ? ["--xvfb"] : []),
      ]);
      results["firefox-repeat"] = JSON.parse(readFileSync(json, "utf8"));
    } catch (error) {
      log(error.stack || String(error));
      await finish(1);
    }
    for (const { phase, table } of again) repeated.add(`${phase} ${table}`);
  }
}

const rows = [];
let failed = false;
const warnings = [];
/**
 * A row; `budget` is the allowed relative growth (0.05) or null for a reported value. A
 * `superseded` row was measured again: the repeat's row has the verdict.
 */
function row(browser, phase, what, a, b, budget, digits = 1, superseded = false) {
  let change = "–";
  let result = budget === null ? "info" : "no data";
  if (a !== null && b !== null && a > 0) {
    const growth = b / a - 1;
    change = `${growth >= 0 ? "+" : ""}${(growth * 100).toFixed(1)} %`;
    if (budget !== null) result = growth <= budget ? "pass" : superseded ? "over, measured again" : "**FAIL**";
  }
  if (result !== "pass" && result !== "info" && !superseded) failed = true;
  rows.push(`| ${browser} | ${phase} | ${what} | ${fmt(a, digits)} | ${fmt(b, digits)} | ${change} | ${budget === null ? "–" : `≤ +${budget * 100} %`} | ${result} |`);
}
for (const browser of BROWSERS) {
  const name = browser === "chrome" ? "Chrome" : "Firefox";
  for (const table of TABLES) {
    // With several tables, each phase names its table.
    const at = (phase) => (TABLES.length === 1 ? phase : `${phase} ${table}`);
    const A = pk("a", table);
    const B = pk("b", table);
    if (has("load")) {
      const again = browser === "firefox" && repeated.has(`load ${table}`);
      row(name, at("load"), "p50 ms to first rendered state", metric(browser, A, "load", "loads"), metric(browser, B, "load", "loads"), 0.1, 1, again);
      if (again) {
        const what = `p50 ms, again: ${REPEAT_LOADS} loads × ${repeatRounds.load} rounds`;
        row("Firefox", at("load"), what, metric("firefox-repeat", A, "load", "loads"), metric("firefox-repeat", B, "load", "loads"), 0.1);
      }
      row(name, at("load"), "JS modules", metric(browser, A, "load", "modules"), metric(browser, B, "load", "modules"), null, 0);
      row(name, at("load"), "JS KB", metric(browser, A, "load", "kb"), metric(browser, B, "load", "kb"), null, 0);
    }
    if (has("idle") && browser === "chrome") row(name, at("idle"), "main-thread task ms/s", metric(browser, A, "idle", "taskMsPerS"), metric(browser, B, "idle", "taskMsPerS"), 0.05);
    if (has("idle")) row(name, at("idle"), "frame p95 ms", metric(browser, A, "idle", "p95"), metric(browser, B, "idle", "p95"), null);
    for (const phase of ["pan", "drag", "wheel"].filter(has)) {
      const again = browser === "firefox" && repeated.has(`${phase} ${table}`);
      row(name, at(phase), "frame p95 ms", metric(browser, A, phase, "p95"), metric(browser, B, phase, "p95"), 0.1, 1, again);
      if (again) {
        const what = `frame p95 ms, again: ${repeatRounds[phase]} rounds`;
        row("Firefox", at(phase), what, metric("firefox-repeat", A, phase, "p95"), metric("firefox-repeat", B, phase, "p95"), 0.1);
      }
    }
    if (browser === "chrome" && has("dicetab")) {
      const opens = (page) => median(of(browser, page, "dicetab").flatMap((r) => r.opens));
      row(name, at("dicetab"), "Settings → Dice: p50 ms to the skins shown", opens(A), opens(B), null);
    }
    if (browser === "chrome") {
      for (const phase of ["roll", "cursors"].filter(has)) {
        row(name, at(phase), "frame p95 ms", metric(browser, A, phase, "p95"), metric(browser, B, phase, "p95"), null);
        row(name, at(phase), "main-thread task ms/s", metric(browser, A, phase, "taskMsPerS"), metric(browser, B, phase, "taskMsPerS"), null, 0);
      }
    }
    for (const page of [A, B]) {
      const label = `${page === A ? "A" : "B"}${TABLES.length === 1 ? "" : ` ${table}`}`;
      const loads = of(browser, page, "load");
      const misses = loads.reduce((n, r) => n + r.failed, 0);
      if (misses) warnings.push(`${name} ${label}: ${misses} loads never reached the rendered state`);
      if (of(browser, page, "drag").some((r) => r.tokenFound === false)) warnings.push(`${name} ${label}: drag found no token`);
      const dicetabMisses = of(browser, page, "dicetab").flatMap((r) => r.misses);
      if (dicetabMisses.length) warnings.push(`${name} ${label}: Settings → Dice never showed its skins in ${dicetabMisses.length} opens (${[...new Set(dicetabMisses)].join("; ")})`);
      for (const phase of ["idle", "pan", "drag", "wheel", "roll", "cursors"]) {
        const few = of(browser, page, phase).filter((r) => !(r.frames >= MIN_FRAMES));
        if (few.length) warnings.push(`${name} ${label}: ${phase} drew ${few.map((r) => r.frames ?? 0).join(", ")} frames in ${few.length} round(s)`);
      }
      if (loads.some((r) => r.cacheBypass === false)) notes.push(`${name} ${label}: the cache bypass failed, loads after the first may be warm`);
      if (browser === "chrome") {
        if (of(browser, page, "roll").some((r) => !r.rolls || !r.tosses)) warnings.push(`Chrome ${label}: roll made ${of(browser, page, "roll").map((r) => `${r.rolls} rolls/${r.tosses} tosses`).join(", ")}`);
        if (of(browser, page, "cursors").some((r) => !r.ghosts)) warnings.push(`Chrome ${label}: no ghost cursor showed in the cursors phase`);
      }
    }
  }
}
// Census: the endless hidden animations of each side, over all rounds.
const census = (side) => {
  const keys = new Map();
  for (const table of TABLES) {
    for (const r of of("chrome", pk(side, table), "census")) for (const [key, count] of Object.entries(r.endless)) keys.set(key, Math.max(keys.get(key) || 0, count));
  }
  return keys;
};
const censusA = census("a");
const censusB = census("b");
const added = [...censusB.keys()].filter((key) => !censusA.has(key));
if (BROWSERS.includes("chrome") && has("census")) {
  const ran = TABLES.every((table) => of("chrome", pk("b", table), "census").length > 0);
  if (!ran || added.length) failed = true;
  rows.push(`| Chrome | census | endless hidden animations | ${censusA.size} | ${censusB.size} | ${added.length ? `new: ${added.join("; ")}` : "none new"} | none new | ${!ran ? "no data" : added.length ? "**FAIL**" : "pass"} |`);
}
for (const server of servers) {
  if (server.exitCode !== null || server.signalCode !== null) warnings.push(`server ${server.key} exited during the measurement`);
}
if (warnings.length) failed = true;
const verdict = failed ? "FAIL" : "pass";

const report = [
  COMPLETE ? `## T24 A/B: ${verdict}` : `## T24 A/B, partial (not a gate result): ${verdict}`,
  "",
  ...(COMPLETE ? [] : ["A gate needs both browsers and the phases load, idle, pan, drag and census.", ""]),
  sideMode(sides.a) === sideMode(sides.b)
    ? `- Mode: ${sideMode(sides.a)} on both sides. Compare only with runs of the same mode`
    : `- Mode: **mixed** (--mixed-modes): A ${sideMode(sides.a)}, B ${sideMode(sides.b)}. This measures the mode, not a change`,
  `- A: \`${shaA}\` (${subjectA})`,
  `- B: \`${shaB}\`${REV_B ? ` (${subjectB})` : ""}${dirty ? " with uncommitted changes" : ""}`,
  ...(REV_B ? [`- Tools (ab.mjs, perf.mjs, ffperf.mjs, seed.py): \`${git("rev-parse", "--short", "HEAD")}\``] : []),
  `- Phases: ${PHASES.join(", ")}`,
  `- Tables: ${TABLES.join(", ")}${PATTERNS ? ` (PATTERNS=${PATTERNS})` : ""}`,
  `- Scene: the S4 busy scene (seed.py) on the stand-in host, GM view, 1920×1080 @1 (Chrome), 1280×720 (Firefox, ${XVFB ? "headful on a private Xvfb, --xvfb" : "headless"}); ${ROUNDS} rounds, A and B alternating, medians; ${SECONDS} s per phase, ${LOADS} cold loads per round`,
  PROD
    ? `- Static files: production style (--static ${STATIC}): DEBUG off (the page config's \`debug\` flag on, so the tools reach \`#table-root.tableClient\`), \`collectstatic\`, static.mjs in front of daphne serving /static/ and /media/ from disk with nginx's headers (ETag, 304, \`immutable\` for \`?v\`), ${H2 ? "HTTP/2 over TLS only (a self-signed certificate per run, trusted by the tools' browsers alone; websockets by extended CONNECT; the app behind it as behind nginx)" : "HTTP/1.1 without TLS"}; the load phase runs with the browser cache off`
    : "- Static files: Django's static view under DEBUG (--static debug), every module request through daphne; the load phase runs with the browser cache off",
  ...["a", "b"].map((key) => `- Plugin code on ${key.toUpperCase()}: ${sides[key].bundles?.plugins !== undefined ? bundlesNote(sides[key]) : "not checked (the run stopped before)"}`),
  ...(has("load")
    ? BROWSERS.map((browser) => {
        // How the modules came on the last load of each side (nextHopProtocol), by count.
        const seen = (side) => Object.entries(of(browser, side, "load").at(-1)?.protocols ?? {}).map(([name, count]) => `${name} ${count}`).join(", ") || "?";
        return `- ${browser === "chrome" ? "Chrome" : "Firefox"} module protocols (last load): A ${seen(pk("a", TABLES[0]))}; B ${seen(pk("b", TABLES[0]))}`;
      })
    : []),
  "- Browsers: a fresh profile, HOME and so a cold shader cache (Mesa/ANGLE) per tool run (sandbox.mjs), the same for A and B; absolute numbers may differ from runs with a warm cache",
  `- ${version(process.env.CHROMIUM || "chromium")}, ${version("firefox")}, node ${process.version}, ${os.cpus().length} CPUs (${os.cpus()[0]?.model ?? "?"}), host ${os.hostname()}`,
  ...BROWSERS.map((browser) => {
    const meta = (results[browser] || []).find((r) => r.phase === "meta");
    const webgl2 = meta?.webgl2 === undefined ? "" : meta.webgl2 ? ", WebGL2" : ", no WebGL2 (the table runs without 3D)";
    return `- ${browser === "chrome" ? "Chrome" : "Firefox"} WebGL renderer: ${meta?.renderer ?? "?"}${meta?.angle ? ` (ANGLE ${meta.angle})` : ""}${webgl2}`;
  }),
  `- Load average before: ${load}; after: ${loadAfter}`,
  "",
  "| browser | phase | measure | A | B | change | budget | result |",
  "|---|---|---|---|---|---|---|---|",
  ...rows,
  "",
  ...(warnings.length ? ["Measurements missing:", ...warnings.map((text) => `- ${text}`), ""] : []),
  ...(notes.length ? ["Notes:", ...notes.map((text) => `- ${text}`), ""] : []),
  ...(censusB.size ? ["Endless hidden animations on B:", ...[...censusB].map(([key, count]) => `- ${key} ×${count}${censusA.has(key) ? " (A too)" : ""}`), ""] : []),
  "The per-frame hook budget (≤ 0.5 ms per plugin) is not measured yet: there are no plugin frame hooks.",
].join("\n");
console.log(report);
if (OUT) writeFileSync(OUT, report + "\n");
// A partial run exits 2 unless --partial asked for it.
await finish(failed ? 1 : !COMPLETE && !PARTIAL_OK ? 2 : 0);
