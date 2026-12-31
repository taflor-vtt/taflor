// The plugin context (SPEC §7.5): frozen, only its members, nothing of the core, R-1 through the
// plugin's registry view, and revoke() takes back everything the plugin set up.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.window ??= /** @type {any} */ (new EventTarget());
globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });

const { Access } = await import("../../static/table/js/access.js");
const { createContext, LOCAL_PREFIX, pluginFileUrl } = await import("../../static/table/js/plugins/context.js");
const { takeCapabilities } = await import("../../static/table/js/clientHost.js");
const { FrameScheduler } = await import("../../static/table/js/plugins/frame.js");
const { Registries, RegistryError, REGISTRY_NAMES } = await import("../../static/table/js/plugins/registry.js");
const { Mounts } = await import("../../static/table/js/plugins/mounts.js");
const { Tools } = await import("../../static/table/js/tools.js");
const { pluginMessages } = await import("../../static/table/js/plugins/messages.js");
const { Emitter } = await import("../../static/table/js/Emitter.js");

const MEMBERS = ["plugin", "me", "access", "host", "registry", "frame", "hooks", "perf", "prefs", "local", "ui", "tools", "messages", "table", "dispose", "log"];

/** A frame scheduler whose frames the test runs (`frames.run(time)`). */
function frames() {
  /** @type {((time: number) => void)[]} */
  const queue = [];
  const scheduler = new FrameScheduler({
    request: (run) => queue.push(run),
    cancel: () => {},
    now: () => 0,
    enabled: () => true,
    hidden: () => false,
  });
  return Object.assign(scheduler, {
    /** @param {number} time */
    run(time) {
      for (const run of queue.splice(0)) run(time);
    },
  });
}

function memoryStorage() {
  const values = new Map();
  return {
    values,
    getItem: (/** @type {string} */ key) => (values.has(key) ? values.get(key) : null),
    setItem: (/** @type {string} */ key, /** @type {string} */ value) => values.set(key, String(value)),
    removeItem: (/** @type {string} */ key) => values.delete(key),
  };
}

const HOST = {
  identity: { me: { userId: 7, role: "gm", name: "Ada", locked: false }, members: [], gmIds: [7], myActors: [], loginUrl: null, backUrl: null, backLabel: "" },
  prefs: { initial: { token_frame: "classic", color: "#123456" }, dice: { initial: { skin: "light" } } },
  files: null,
  theme: { skin: "" },
  i18n: { lang: "en" },
  capabilities: new Set(["rolls"]),
};

/**
 * @param {Record<string, any>} [entry]
 * @param {Record<string, any>} [options]
 */
function make(entry = {}, options = {}) {
  const registries = new Registries();
  const access = new Access({ role: "gm", me: { user_id: 7, is_gm: true } });
  const frame = frames();
  /** @type {[string, string][]} */
  const notices = [];
  /** @type {unknown[][]} */
  const logged = [];
  const storage = memoryStorage();
  const handle = createContext(
    {
      id: "token-frames",
      version: "1.0.0",
      url: "/static/table/plugins/token-frames/index.js?v=0123456789ab",
      asset_version: "0123456789ab",
      integrity: "sha384-x",
      settings: { size: 2 },
      manifest: { kind: "client", contributes: { tokenFrames: ["porthole"], groups: ["sea"] }, performance: [{ key: "shimmer", cost: { blink: "low", gecko: "low" } }] },
      ...entry,
    },
    {
      registries,
      host: /** @type {any} */ (HOST),
      access,
      frame,
      notify: (message, level = "info") => notices.push([message, level]),
      localStorage: /** @type {any} */ (storage),
      console: { warn: (...args) => logged.push(["warn", ...args]), error: (...args) => logged.push(["error", ...args]) },
      window: null,
      base: "/static/table/plugins/token-frames/",
      bundled: true,
      ...options,
    },
  );
  return { ...handle, registries, access, frame, notices, logged, storage };
}

test("ctx has the members of §7.5 that B4b gives, frozen, and nothing of the core", () => {
  const { ctx } = make();
  assert.deepEqual(Object.keys(ctx).sort(), [...MEMBERS].sort());
  assert.ok(Object.isFrozen(ctx));
  for (const name of MEMBERS) {
    if (typeof ctx[name] === "object") assert.ok(Object.isFrozen(ctx[name]), name);
  }
  for (const name of ["store", "objects", "camera", "selection", "sync", "root", "element"]) {
    assert.equal(name in ctx, false, name);
  }
  assert.throws(() => {
    /** @type {any} */ (ctx).store = {};
  }, TypeError);
  // No member hands out a DOM node or a core object: everything reachable is data or a function.
  const seen = new Set();
  /** @param {unknown} value @param {string} path */
  const walk = (value, path) => {
    if (!value || typeof value !== "object" || seen.has(value)) return;
    seen.add(value);
    const name = value.constructor?.name;
    assert.ok(["Object", "Array", "Set", undefined].includes(name), `${path} is a ${name}`);
    for (const key of Object.keys(value)) walk(/** @type {any} */ (value)[key], `${path}.${key}`);
  };
  walk(ctx, "ctx");
});

test("plugin: id, version, settings, assetUrl and its own labels", () => {
  const { ctx } = make({}, { labels: { "frame.porthole": "Porthole {size}" } });
  assert.equal(ctx.plugin.id, "token-frames");
  assert.equal(ctx.plugin.version, "1.0.0");
  assert.deepEqual(ctx.plugin.settings, { size: 2 });
  assert.ok(Object.isFrozen(ctx.plugin.settings));
  assert.equal(ctx.plugin.assetUrl("img/porthole.svg"), "/static/table/plugins/token-frames/img/porthole.svg?v=0123456789ab");
  for (const bad of ["", "/etc/passwd", "../other/x.js", "img/../../x", 7]) {
    assert.throws(() => ctx.plugin.assetUrl(/** @type {any} */ (bad)), TypeError, String(bad));
  }
  // What the URL parser would resolve out of the folder: encoded dots, backslashes, other URLs.
  for (const bad of ["%2e%2e/%2e%2e/js/x.svg", ".%2E/x.svg", "%2E%2e/x.svg", "..\\..\\js\\x.svg", "img\\..\\..\\x", "img%2f..%2fx",
    "img%5c..%5cx", "https://evil.example/x.svg", "//evil.example/x.svg", "data:image/svg+xml,<svg/>", "javascript:alert(1)", "x.svg?v=1", "x.svg#a", ".", "./"]) {
    assert.throws(() => ctx.plugin.assetUrl(bad), /is not a path inside the plugin/, bad);
  }
  // A dot segment that stays inside is fine; so is an absolute base.
  assert.equal(ctx.plugin.assetUrl("./img/a.svg"), "/static/table/plugins/token-frames/./img/a.svg?v=0123456789ab");
  // Without its folder nothing is a file of the plugin: against the empty base `https:host/x`
  // would look relative, but on an http: page it leaves for another origin (review-S4-F1).
  for (const base of ["", undefined, null]) {
    for (const path of ["img/a.svg", "https:evil.example/x.svg"]) {
      assert.throws(() => pluginFileUrl("token-frames", /** @type {any} */ (base), path, "1"), /the plugin's folder is unknown/, `${base} ${path}`);
    }
  }
  assert.equal(pluginFileUrl("token-frames", "plugins/token-frames/", "img/a.svg", "1"), "plugins/token-frames/img/a.svg?v=1", "a relative base is fine");
  // Behind a base the same string is only an odd file name inside the folder.
  assert.equal(pluginFileUrl("token-frames", "plugins/token-frames/", "https:evil.example/x.svg", "1"), "plugins/token-frames/https:evil.example/x.svg?v=1");
  assert.equal(ctx.plugin.t("frame.porthole", { size: 3 }), "Porthole 3");
  // A bundled plugin falls back to the core's catalogue (D4), another one to the key.
  assert.equal(ctx.plugin.t("perf.title"), "Performance");
  const { ctx: other } = make({ id: "sea-pack" }, { bundled: false, labels: null });
  assert.equal(other.plugin.t("perf.title"), "perf.title");
});

test("a plugin is bundled only when the loader says so", () => {
  const { ctx, registries } = make({ manifest: { kind: "client", bundled: true, contributes: { tokenFrames: ["porthole"] } } }, { bundled: undefined });
  ctx.registry.tokenFrames.register("porthole", {});
  assert.ok(registries.registry("tokenFrames").has("token-frames:porthole"));
});

test("registry: declared names register under the plugin's prefix, bundled or not; undeclared ones throw (R-1)", () => {
  const { ctx, registries } = make();
  ctx.registry.tokenFrames.register("porthole", { label: "Porthole" });
  assert.equal(registries.registry("tokenFrames").owner("token-frames:porthole"), "token-frames");
  assert.equal(registries.registry("tokenFrames").has("porthole"), false, "a bare id is the core's");
  assert.throws(() => ctx.registry.tokenFrames.register("lifebuoy", {}), RegistryError);
  assert.throws(() => ctx.registry.notePapers.register("porthole", {}), RegistryError);
  assert.equal("performance" in ctx.registry, false);

  const sea = make({ id: "sea-pack" }, { bundled: false });
  sea.ctx.registry.tokenFrames.register("porthole", {});
  assert.ok(sea.registries.registry("tokenFrames").has("sea-pack:porthole"));
});

test("revoke runs the dispose callbacks newest first and takes back what the plugin set up", async () => {
  const { ctx, revoke, registries, frame, access, track } = make();
  /** @type {string[]} */
  const order = [];
  ctx.dispose(() => order.push("first"));
  ctx.dispose(async () => order.push("second"));
  ctx.registry.tokenFrames.register("porthole", {});
  ctx.registry.groups.register("sea", { label: "Sea" });
  let changes = 0;
  ctx.registry.tokenFrames.on("change", () => changes++);
  let accessChanges = 0;
  ctx.access.on("change", () => accessChanges++);
  let ticks = 0;
  ctx.frame.request(() => ticks++);
  track(registries.registerPerformance({ id: "token-frames", bundled: true }, [{ key: "shimmer", cost: { blink: "low", gecko: "low" } }]));
  frame.run(16);
  assert.equal(ticks, 1);
  assert.deepEqual(
    [registries.registry("tokenFrames").has("token-frames:porthole"), registries.groups.has("token-frames:sea"), registries.performance.has("token-frames:shimmer")],
    [true, true, true],
  );

  await revoke();
  assert.deepEqual(order, ["second", "first"]);
  assert.equal(registries.registry("tokenFrames").has("token-frames:porthole"), false);
  assert.equal(registries.groups.has("token-frames:sea"), false);
  assert.equal(registries.performance.has("token-frames:shimmer"), false);
  frame.run(32);
  assert.equal(ticks, 1);
  registries.registry("tokenFrames").register("classic", {});
  access.setLocked(true);
  assert.equal(changes, 0);
  assert.equal(accessChanges, 0);
  for (const call of [
    () => ctx.registry.tokenFrames.register("porthole", {}),
    () => ctx.frame.request(() => {}),
    () => ctx.dispose(() => {}),
    () => ctx.ui.notify("late"),
    () => ctx.local.set("k", 1),
  ]) {
    assert.throws(call, /stopped/);
  }
  await revoke();
  assert.deepEqual(order, ["second", "first"]);
});

test("a dispose callback that throws doesn't stop the rollback", async () => {
  const { ctx, revoke, registries, logged } = make();
  ctx.registry.tokenFrames.register("porthole", {});
  ctx.dispose(() => {
    throw new Error("boom");
  });
  await revoke();
  assert.equal(registries.registry("tokenFrames").has("porthole"), false);
  assert.equal(logged[0][0], "error");
});

test("callbacks into the plugin go through the loader's guard", () => {
  /** @type {string[]} */
  const guarded = [];
  const guard = (/** @type {string} */ where, /** @type {Function} */ fn) => {
    guarded.push(where);
    return fn;
  };
  const { ctx } = make({}, { guard });
  ctx.frame.request(() => {}, { still: () => {} });
  ctx.registry.tokenFrames.on("change", () => {});
  ctx.access.on("change", () => {});
  assert.deepEqual(guarded, ["frame", "frame", "hook", "hook"]);
});

test("frame callbacks are the plugin's, its own perf keys namespaced", () => {
  const { ctx, frame } = make({ id: "sea-pack" }, { bundled: false });
  /** @type {any[]} */
  const requests = [];
  const request = frame.request.bind(frame);
  frame.request = (callback, options) => {
    requests.push(options);
    return request(callback, options);
  };
  ctx.frame.request(() => {}, { fps: 30, perfKey: "shimmer" });
  ctx.frame.request(() => {}, { perfKey: "effects" });
  assert.equal(requests[0].owner, "sea-pack");
  assert.equal(requests[0].fps, 30);
  assert.equal(requests[0].perfKey, "sea-pack:shimmer");
  assert.equal(requests[1].perfKey, "effects");
});

test("me and access read the page's access, live", () => {
  const { ctx, access } = make();
  assert.equal(ctx.me.userId, 7);
  assert.equal(ctx.me.isGm, true);
  assert.equal(ctx.access.readOnly, false);
  let changed = 0;
  ctx.access.on("change", () => changed++);
  access.setLocked(true);
  assert.equal(ctx.access.readOnly, true);
  assert.equal(changed, 1);
  assert.equal(typeof ctx.access.may("tokens", "create"), "boolean");
  assert.throws(() => ctx.access.on(/** @type {any} */ ("lock"), () => {}), TypeError);
});

test("host is a frozen copy: no plugin changes what another one reads", () => {
  const { ctx } = make();
  assert.ok(Object.isFrozen(ctx.host.prefs.initial));
  assert.throws(() => {
    ctx.host.prefs.initial.color = "#000000";
  }, TypeError);
  assert.equal(HOST.prefs.initial.color, "#123456");
  // The capabilities are a live, read-only view of the host's set (see the next test).
  assert.ok(ctx.host.capabilities.has("rolls"));
});

test("ctx.host.capabilities follows the table's state and no plugin can change it", () => {
  const host = { ...HOST, capabilities: new Set(["core", "rolls"]) };
  const { ctx } = make({}, { host });
  const other = make({ id: "dice-skins" }, { host }).ctx;
  const capabilities = ctx.host.capabilities;
  // A new state refills the host's set: the view shows it at once.
  takeCapabilities(/** @type {any} */ (host), ["core", "fog"]);
  assert.deepEqual([capabilities.has("fog"), capabilities.has("rolls"), capabilities.size], [true, false, 2]);
  assert.deepEqual([...capabilities], ["core", "fog"]);
  assert.deepEqual([[...capabilities.values()], [...capabilities.keys()], [...capabilities.entries()]], [["core", "fog"], ["core", "fog"], [["core", "core"], ["fog", "fog"]]]);
  /** @type {unknown[][]} */
  const seen = [];
  capabilities.forEach((value, key, set) => seen.push([value, key, set === capabilities]));
  assert.deepEqual(seen, [["core", "core", true], ["fog", "fog", true]]);
  // No add, delete or clear, and the view itself is frozen.
  const view = /** @type {any} */ (capabilities);
  for (const name of ["add", "delete", "clear"]) assert.equal(view[name], undefined, name);
  assert.ok(Object.isFrozen(view));
  assert.throws(() => {
    view.add = () => {};
  }, TypeError);
  assert.throws(() => Set.prototype.add.call(view, "players"), TypeError);
  assert.deepEqual([...host.capabilities], ["core", "fog"], "the host's set stays as the table left it");
  assert.ok(other.host.capabilities.has("fog"));
});

test("prefs: the plugin's keys of the core's preferences, saved through the host", async () => {
  /** @type {[string, any][]} */
  const posts = [];
  const host = structuredClone({ ...HOST, capabilities: [] });
  host.prefs.save = async (/** @type {any} */ change) => (posts.push(["/prefs/", change]), { token_frame: "porthole" });
  host.prefs.dice.save = async () => ({ skin: "bone" });
  const { ctx } = make({}, { host });
  assert.equal(ctx.prefs.get("frame"), "classic");
  assert.equal(ctx.prefs.get("unknown"), undefined);
  assert.equal(await ctx.prefs.set("frame", "porthole"), "porthole");
  assert.deepEqual(posts, [["/prefs/", { token_frame: "porthole" }]]);
  await assert.rejects(ctx.prefs.set("unknown", 1), /no preference/);

  const dice = make({ id: "dice-skins" }, { host });
  assert.equal(dice.ctx.prefs.get("skin"), "light");
  assert.equal(await dice.ctx.prefs.set("skin", "bone"), "bone");
  // Without `save` (an offline table) the value lasts for the page.
  delete host.prefs.dice.save;
  assert.equal(await dice.ctx.prefs.set("skin", "dark"), "dark");
  assert.equal(dice.ctx.prefs.get("skin"), "dark");
});

test("local: per device, under the plugin's prefix, JSON", () => {
  const { ctx, storage } = make();
  assert.equal(ctx.local.get("zoom"), undefined);
  ctx.local.set("zoom", { level: 2 });
  assert.deepEqual(ctx.local.get("zoom"), { level: 2 });
  assert.equal(storage.values.get(`${LOCAL_PREFIX}token-frames.zoom`), '{"level":2}');
  ctx.local.set("zoom", undefined);
  assert.equal(storage.values.size, 0);
  storage.values.set(`${LOCAL_PREFIX}token-frames.bad`, "{");
  assert.equal(ctx.local.get("bad"), undefined);
  assert.throws(() => ctx.local.get(""), TypeError);
});

test("ui.notify and log are tagged and plain", () => {
  const { ctx, notices, logged } = make();
  ctx.ui.notify("Hello", "error");
  ctx.ui.notify("Hi", /** @type {any} */ ("loud"));
  assert.deepEqual(notices, [
    ["Hello", "error"],
    ["Hi", "info"],
  ]);
  ctx.log.warn("careful", 1);
  assert.deepEqual(logged, [["warn", "[plugin token-frames]", "careful", 1]]);
});

test("ctx.registry lists every registry; each view is made once, when the plugin first reads it", () => {
  const { ctx, registries } = make();
  assert.deepEqual(Object.keys(ctx.registry), REGISTRY_NAMES);
  assert.ok(Object.isFrozen(ctx.registry));
  assert.throws(() => {
    /** @type {any} */ (ctx.registry).tokenFrames = {};
  }, TypeError);
  assert.equal(ctx.registry.tokenFrames, ctx.registry.tokenFrames);
  assert.ok(Object.isFrozen(ctx.registry.tokenFrames));
  assert.deepEqual(Object.keys(ctx.registry.tokenFrames), ["register", "get", "resolve", "list", "label", "on"]);
  // A plugin may wrap it or build on it: the views are the same.
  assert.equal(new Proxy(ctx.registry, {}).tokenFrames, ctx.registry.tokenFrames);
  assert.equal(Object.create(ctx.registry).notePapers, ctx.registry.notePapers);
  // The page's view behind it is lazy too, and the same per registry.
  const view = registries.forPlugin({ id: "sea-pack", contributes: { tokenFrames: ["porthole"] } });
  assert.deepEqual(Object.keys(view), REGISTRY_NAMES);
  assert.equal(view.tokenFrames, view.tokenFrames);
  assert.throws(() => registries.forPlugin({ id: "core" }), RegistryError, "the reserved id is refused at once, not at the first read");
});

test("the mount points' view is made at the first registration, once, and the tools' HUD buttons use it", () => {
  const mounts = new Mounts();
  const tools = new Tools();
  let views = 0;
  const forPlugin = mounts.forPlugin.bind(mounts);
  mounts.forPlugin = (/** @type {any[]} */ ...args) => (views++, forPlugin(...args));
  const { ctx } = make({}, { mounts, tools });
  assert.equal(views, 0);
  ctx.ui.addMenu.contribute({ id: "porthole", label: "frame.porthole", run: () => {} });
  ctx.tools.register({ id: "spyglass", slot: "draw", label: "tool.spyglass", activate: () => {}, pointerDown: () => {} });
  ctx.ui.hud.button({ id: "lamp", label: "hud.lamp", run: () => {} });
  assert.equal(views, 1);
  assert.deepEqual(mounts.hud.list().map((item) => [item.id, item.def.group]), [["token-frames:spyglass", "tools"], ["token-frames:lamp", "tools"]]);
  assert.ok(mounts.addMenu.has("token-frames:porthole"));
  assert.equal(ctx.tools.isActive("spyglass"), false);
  assert.equal(ctx.tools.activate("spyglass"), true);
  assert.equal(ctx.tools.isActive("spyglass"), true);
});

test("host: the loader's shared copy is used as it is; without one the context makes its own", () => {
  const shared = Object.freeze({ i18n: Object.freeze({ lang: "de" }) });
  assert.equal(make({}, { hostCopy: shared }).ctx.host, shared);
  const one = make().ctx.host;
  const two = make().ctx.host;
  assert.notEqual(one, two);
  assert.deepEqual(one.prefs, two.prefs);
});

test("pluginFileUrl: a plain path behind a folder skips the URL parsing and gets the same answer as before", () => {
  const base = "/static/table/plugins/plain/";
  for (const path of ["a.css", "img/a.svg", "fonts/x-y_z.woff2", "a..b/c", "-a/_b"]) {
    assert.equal(pluginFileUrl("plain", base, path, "1"), `${base}${path}?v=1`, path);
    assert.equal(pluginFileUrl("plain", base, path, "2 b"), `${base}${path}?v=2%20b`, path);
  }
  // Paths that are not plain take the full check, as before: some are inside, some not.
  for (const path of [".hidden/x", "a//b", "a/", "./a.css"]) assert.equal(pluginFileUrl("plain", base, path, "1"), `${base}${path}?v=1`, path);
  for (const path of ["../x.svg", "./x/../../y", "x:y", "%2e%2e/x.svg", "a\\b", "a?b", "/a", "."]) {
    assert.throws(() => pluginFileUrl("plain", base, path, "1"), /is not a path inside the plugin/, path);
  }
  // A folder without its closing slash: the full check, which keeps such a path out.
  assert.throws(() => pluginFileUrl("plain", "/static/table/plugins/plain", "a.css", "1"), /is not a path inside the plugin/);
  assert.equal(pluginFileUrl("plain", "plugins/plain/", "a.css", "1"), "plugins/plain/a.css?v=1");
  assert.throws(() => pluginFileUrl("plain", "", "a.css", "1"), /the plugin's folder is unknown/);
});

test("messages: the plugin's own x.<id>.<name>, sent through the page's sync and heard until it stops", async () => {
  const sync = new Emitter();
  /** @type {unknown[][]} */
  const sent = [];
  /** @type {any} */ (sync).sendMessage = async (/** @type {string} */ type, /** @type {unknown} */ payload) => (sent.push([type, payload]), { segments: 4 });
  /** @type {string[]} */
  const guarded = [];
  const guard = (/** @type {string} */ where, /** @type {Function} */ fn) => (guarded.push(where), fn);
  const { ctx, revoke } = make({ id: "sea-pack" }, { bundled: false, guard, messages: pluginMessages(/** @type {any} */ (sync)) });
  assert.deepEqual(await ctx.messages.send("gull-cry", { loud: true }), { segments: 4 });
  assert.deepEqual(await ctx.messages.send("gull-cry"), { segments: 4 });
  assert.deepEqual(sent, [["x.sea-pack.gull-cry", { loud: true }], ["x.sea-pack.gull-cry", null]]);
  /** @type {unknown[][]} */
  const heard = [];
  ctx.messages.on("gull-cry", (/** @type {unknown} */ payload, /** @type {any} */ from) => heard.push([payload, from.by]));
  assert.deepEqual(guarded, ["message"]);
  sync.emit("message", { type: "x.sea-pack.gull-cry", payload: 1, by: 3 });
  sync.emit("message", { type: "x.other.gull-cry", payload: 2, by: 3 });
  sync.emit("message", { type: "x.sea-pack.other", payload: 3, by: 3 });
  assert.deepEqual(heard, [[1, 3]]);
  assert.throws(() => ctx.messages.send("x.sea-pack.gull-cry"), /is no message name/);
  assert.throws(() => ctx.messages.on("gull-cry", "nope"), /takes a function/);
  await revoke();
  sync.emit("message", { type: "x.sea-pack.gull-cry", payload: 4, by: 3 });
  assert.deepEqual(heard, [[1, 3]]);
  assert.throws(() => ctx.messages.send("gull-cry"), /was stopped/);
});

test("messages: a page without a sync for them rejects a send and hears nothing", async () => {
  const { ctx } = make();
  await assert.rejects(ctx.messages.send("hello"), (/** @type {any} */ error) => error.code === "message.unregistered");
  assert.equal(typeof ctx.messages.on("hello", () => {}), "function");
});

test("table: a page without one knows nothing, keeps nothing and rejects a write", async () => {
  const { ctx } = make();
  assert.deepEqual([ctx.table.info, ctx.table.ext()], [null, null]);
  await assert.rejects(ctx.table.setExt({}), (/** @type {any} */ error) => error.code === null);
  assert.equal(typeof ctx.table.on("change", () => {}), "function");
});
