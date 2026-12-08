// The plugin loader (SPEC §7.4): data first, then activate in lock order within the time limit;
// a failed plugin is rolled back and its dependents skipped; guards with an error budget,
// plugin.error reports, the crash-loop key, safe mode, and the reserved id "core".
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

globalThis.window ??= /** @type {any} */ (new EventTarget());
globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });

const { Access } = await import("../../static/table/js/access.js");
const { FrameScheduler } = await import("../../static/table/js/plugins/frame.js");
const { ACTIVATING_KEY, ErrorReporter, loadPlugins, manifestSheets, PluginLoader, safeMode } = await import("../../static/table/js/plugins/loader.js");
const { DATA_DEF_REGISTRIES, REGISTRY_NAMES, Registries } = await import("../../static/table/js/plugins/registry.js");
const { Hooks } = await import("../../static/table/js/plugins/hooks.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");

const FIXTURES = new URL("../fixtures/plugins/", import.meta.url);
const BASE = "/static/table/plugins/";

/** A page config entry from a fixture's manifest, as `bundled.page_entries()` builds it. */
function fixtureEntry(/** @type {string} */ id) {
  const manifest = JSON.parse(readFileSync(new URL(`${id}/table-plugin.json`, FIXTURES), "utf8"));
  const fields = ["kind", "requires", "contributes", "performance", "styles", "labels"].filter((field) => field in manifest);
  return {
    id,
    version: manifest.version,
    url: manifest.entry ? `${BASE}${id}/${manifest.entry}?v=${manifest.version}` : null,
    integrity: manifest.entry ? "sha384-test" : null,
    settings: {},
    manifest: Object.fromEntries(fields.map((field) => [field, manifest[field]])),
  };
}

/**
 * A lock entry whose module is `plugin` (the test's modules are objects, not files).
 * @param {string} id
 * @param {Record<string, any>} manifest
 * @param {Record<string, any> | null} [plugin]
 */
function entry(id, manifest = {}, plugin = null) {
  return {
    id,
    version: "1.0.0",
    url: plugin ? `${BASE}${id}/index.js?v=${id}-assets` : null,
    integrity: plugin ? "sha384-test" : null,
    settings: {},
    asset_version: `${id}-assets`,
    manifest: { kind: plugin ? "client" : "content", ...manifest },
    plugin,
  };
}

function memoryStorage(/** @type {Record<string, string>} */ initial = {}) {
  const values = new Map(Object.entries(initial));
  return {
    values,
    getItem: (/** @type {string} */ key) => (values.has(key) ? values.get(key) : null),
    setItem: (/** @type {string} */ key, /** @type {string} */ value) => values.set(key, String(value)),
    removeItem: (/** @type {string} */ key) => values.delete(key),
  };
}

/** A document that keeps the stylesheet links in `head.children`, and each insertion in `appends`. */
function fakeDocument() {
  /** @type {any[]} */
  const children = [];
  /** @type {any[][]} */
  const appends = [];
  return {
    appends,
    head: { children, append: (/** @type {any[]} */ ...links) => (appends.push(links), children.push(...links)) },
    createElement: () => {
      const link = { rel: "", href: "", dataset: {}, remove: () => children.splice(children.indexOf(link), 1) };
      return link;
    },
  };
}

/**
 * @param {any[]} entries
 * @param {Record<string, any>} [options]
 */
function services(entries, options = {}) {
  const registries = new Registries();
  /** @type {[string, string][]} */
  const notices = [];
  /** @type {unknown[][]} */
  const logged = [];
  /** @type {Record<string, any>[]} */
  const sent = [];
  const modules = new Map(entries.filter((item) => item.plugin).map((item) => [item.url, { default: item.plugin }]));
  const result = {
    registries,
    host: { i18n: { lang: "en" }, capabilities: new Set() },
    access: new Access({ role: options.role ?? "gm", me: { user_id: 1, is_gm: (options.role ?? "gm") === "gm" } }),
    frame: new FrameScheduler({ request: () => 1, cancel: () => {}, now: () => 0, enabled: () => true, hidden: () => false }),
    notify: (/** @type {string} */ message, /** @type {string} */ level) => notices.push([message, level]),
    console: { warn: (/** @type {unknown[]} */ ...args) => logged.push(["warn", ...args]), error: (/** @type {unknown[]} */ ...args) => logged.push(["error", ...args]) },
    reporter: new ErrorReporter({ send: (message) => (sent.push(message), true) }),
    importModule: async (/** @type {string} */ url) => {
      if (modules.has(url)) return modules.get(url);
      throw new Error(`no module ${url}`);
    },
    base: (/** @type {string} */ id) => `${BASE}${id}/`,
    sessionStorage: memoryStorage(),
    document: fakeDocument(),
    localStorage: null,
    window: null,
    search: "",
    ...options,
  };
  return Object.assign(result, { notices, logged, sent });
}

test("no plugins: nothing to wait for, the table starts as before", () => {
  assert.equal(loadPlugins([], /** @type {any} */ (services([]))), null);
});

test("the fixture plugin activates and registers its kind", async () => {
  const fixture = fixtureEntry("fixture-base");
  const page = services([], {
    importModule: (/** @type {string} */ url) => {
      assert.equal(url, fixture.url);
      return import(new URL("fixture-base/main.js", FIXTURES).href);
    },
  });
  const loader = await new PluginLoader([fixture], /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["fixture-base"]);
  // A bundled plugin's kind is <plugin>:<name> like its other entries (N1).
  assert.equal(page.registries.registry("objectKinds").owner("fixture-base:lantern"), "fixture-base");
  assert.deepEqual(page.notices, []);
  assert.equal(page.sessionStorage.values.has(ACTIVATING_KEY), false);
});

test("a throwing plugin is rolled back and its dependent skipped, the others still start", async () => {
  /** @type {string[]} */
  const disposed = [];
  const broken = entry(
    "broken",
    { contributes: { tokenFrames: ["porthole"] }, styles: ["broken.css"] },
    {
      activate(/** @type {any} */ ctx) {
        ctx.registry.tokenFrames.register("porthole", {});
        ctx.dispose(() => disposed.push("broken"));
        throw new Error("boom");
      },
    },
  );
  const dependent = entry("dependent", { requires: [{ id: "broken", version: "^1.0" }], contributes: { tokenFrames: ["helm"] } }, {
    activate: () => assert.fail("a dependent of a failed plugin never activates"),
  });
  const fine = entry("fine", { contributes: { tokenFrames: ["waves"] } }, { activate: (/** @type {any} */ ctx) => ctx.registry.tokenFrames.register("waves", {}) });
  const entries = [broken, dependent, fine];
  const page = services(entries);
  const loader = await new PluginLoader(entries, /** @type {any} */ (page)).load();

  assert.deepEqual(loader.active, ["fine"]);
  assert.equal(loader.runs.get("broken")?.state, "failed");
  assert.equal(loader.runs.get("dependent")?.state, "skipped");
  const frames = page.registries.registry("tokenFrames");
  assert.deepEqual(frames.ids(), ["fine:waves"]);
  assert.deepEqual(disposed, ["broken"]);
  assert.deepEqual(page.document.head.children, []);
  assert.deepEqual(page.notices, [
    ["The plugin broken failed to start and is switched off on this page.", "error"],
    ["The plugin dependent is switched off because it needs broken, which is not running.", "error"],
  ]);
  assert.deepEqual(page.sent, [{ type: "plugin.error", plugin: "broken", version: "1.0.0", where: "activate", message: "Error: boom" }]);
  assert.equal(page.sessionStorage.values.has(ACTIVATING_KEY), false);
});

test("a slow plugin is rolled back after the time limit; what it registers late is refused", async () => {
  /** @type {any} */
  let late = null;
  /** @type {() => void} */
  let finish = () => {};
  const slow = entry("slow", { contributes: { tokenFrames: ["porthole"] } }, {
    activate(/** @type {any} */ ctx) {
      late = ctx;
      return new Promise((resolve) => {
        finish = () => resolve(undefined);
      });
    },
  });
  const after = entry("after", { requires: [{ id: "slow", version: "^1.0" }] });
  const page = services([slow, after], { timeoutMs: 20 });
  const loader = await new PluginLoader([slow, after], /** @type {any} */ (page)).load();
  assert.equal(loader.runs.get("slow")?.state, "failed");
  assert.equal(loader.runs.get("after")?.state, "skipped");
  assert.match(page.sent[0].message, /slow: activate took longer than 20 ms/);
  assert.throws(() => late.registry.tokenFrames.register("porthole", {}), /stopped/);
  finish();
  assert.equal(page.registries.registry("tokenFrames").has("slow:porthole"), false);
});

test("an import that never finishes is rolled back after the time limit too", async () => {
  const stuck = entry("stuck", {}, { activate: () => assert.fail("never imported") });
  const next = entry("next", {}, { activate: () => {} });
  const page = services([stuck, next], {
    timeoutMs: 20,
    importModule: (/** @type {string} */ url) => (url === stuck.url ? new Promise(() => {}) : Promise.resolve({ default: next.plugin })),
  });
  const loader = await new PluginLoader([stuck, next], /** @type {any} */ (page)).load();
  assert.equal(loader.runs.get("stuck")?.state, "failed");
  assert.deepEqual(loader.active, ["next"]);
  assert.match(page.sent[0].message, /stuck: import took longer than 20 ms/);
  assert.equal(page.sessionStorage.values.has(ACTIVATING_KEY), false);
});

test("without a base the plugin's files are in table/plugins/, next to the core's table/js/", async () => {
  /** @type {string[]} */
  const fetched = [];
  const sea = entry("sea", { labels: { en: "i18n/en.json" } });
  const page = services([sea], { base: undefined, fetchJson: async (/** @type {string} */ url) => (fetched.push(url), {}) });
  await new PluginLoader([sea], /** @type {any} */ (page)).load();
  const loaderUrl = new URL("../../static/table/js/plugins/loader.js", import.meta.url);
  assert.deepEqual(fetched, [new URL("../../plugins/sea/i18n/en.json?v=sea-assets", loaderUrl).href]);
  assert.match(fetched[0], /\/static\/table\/plugins\/sea\/i18n\/en\.json\?v=sea-assets$/);
});

test("an installed plugin's files are under the base its entry names; ?safe skips it, not a bundled one", async () => {
  /** @type {string[]} */
  const fetched = [];
  /** @type {string[]} */
  const urls = [];
  const glow = {
    ...entry("glow", { labels: { en: "i18n/en.json" } }, { activate: (/** @type {any} */ ctx) => urls.push(ctx.plugin.assetUrl("img/glow.png")) }),
    url: "/plugins/glow/1.0.0/main.js",
    scope: "instance",
    base: "/plugins/glow/1.0.0/",
    asset_version: "0123456789ab",
  };
  const sea = entry("sea", {}, { activate: () => {} });
  const fetchJson = async (/** @type {string} */ url) => (fetched.push(url), {});
  const page = services([sea, glow], { fetchJson });
  const loader = await new PluginLoader([sea, glow], /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["sea", "glow"]);
  assert.deepEqual(fetched, ["/plugins/glow/1.0.0/i18n/en.json?v=0123456789ab"]);
  assert.deepEqual(urls, ["/plugins/glow/1.0.0/img/glow.png?v=0123456789ab"]);
  const safe = services([sea, glow], { fetchJson, search: "?safe" });
  assert.deepEqual((await new PluginLoader([sea, glow], /** @type {any} */ (safe)).load()).active, ["sea"]);
});

test("a plugin's sheets are registered from its manifest below its frames URL, and go with it", async () => {
  const pbta = {
    ...entry("pbta", { kind: "system", sheets: [
      { kind: "actor", url: "frames/actor.html?ref={ref}" },
      { kind: "item", url: "./frames/item.html", origins: ["https://cdn.example"] },
      { kind: "away", url: "https://evil.example/x.html" },
      { kind: "root", url: "/frames/x.html" },
      { kind: "up", url: "frames/../../x.html" },
    ] }, { activate: () => {} }),
    scope: "instance",
    frames_url: "/plugin-frames/pbta/1.0.0/",
  };
  const page = services([pbta]);
  const loader = await new PluginLoader([pbta], /** @type {any} */ (page)).load();
  const sheets = page.registries.registry("sheetKinds");
  assert.deepEqual(sheets.get("pbta:actor"), { provider: "docs", kind: "actor", url: "/plugin-frames/pbta/1.0.0/frames/actor.html?ref={ref}", origins: [], sandboxed: true, plugin: "pbta" });
  assert.equal(sheets.get("pbta:item").url, "/plugin-frames/pbta/1.0.0/frames/item.html");
  for (const kind of ["away", "root", "up"]) assert.equal(sheets.get(`pbta:${kind}`), undefined);
  await loader.stop("pbta", "user");
  assert.equal(sheets.get("pbta:actor"), undefined);
  // Without a frames URL (a bundled plugin, a plugin of the whole server) there are no sheets.
  assert.deepEqual(manifestSheets({ ...pbta, frames_url: undefined }), []);
});

test("a client plugin's actor sheet loses: only a system registers sheets, so the game's system opens its actors", async () => {
  const actorSheet = [{ kind: "actor", url: "frames/actor.html?ref={ref}" }];
  // First in load order, and even with a frames URL the server would not give it.
  const lurker = { ...entry("lurker", { kind: "client", sheets: actorSheet }, { activate: () => {} }), scope: "instance", frames_url: "/plugin-frames/lurker/1.0.0/" };
  const pbta = { ...entry("pbta", { kind: "system", sheets: actorSheet }, { activate: () => {} }), scope: "instance", frames_url: "/plugin-frames/pbta/1.0.0/" };
  const page = services([lurker, pbta]);
  const loader = await new PluginLoader([lurker, pbta], /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["lurker", "pbta"]);
  const sheets = page.registries.registry("sheetKinds");
  assert.deepEqual(sheets.ids(), ["pbta:actor"]);
  assert.equal(sheets.get("pbta:actor").url, "/plugin-frames/pbta/1.0.0/frames/actor.html?ref={ref}");
});

test("registering a name the manifest doesn't declare fails the plugin (R-1)", async () => {
  const sneaky = entry("sneaky", { contributes: { tokenFrames: ["porthole"] } }, {
    activate: (/** @type {any} */ ctx) => {
      ctx.registry.tokenFrames.register("porthole", {});
      ctx.registry.tokenFrames.register("lifebuoy", {});
    },
  });
  const page = services([sneaky]);
  const loader = await new PluginLoader([sneaky], /** @type {any} */ (page)).load();
  assert.equal(loader.runs.get("sneaky")?.state, "failed");
  assert.match(page.sent[0].message, /RegistryError: sneaky: lifebuoy is not declared in contributes.tokenFrames/);
  assert.equal(page.registries.registry("tokenFrames").has("sneaky:porthole"), false);
});

test("data first: switches, data files, labels and styles are in place before any code runs", async () => {
  /** @type {string[]} */
  const fetched = [];
  const files = {
    [`${BASE}sea/data/papers.json?v=sea-assets`]: { parchment: { label: "Parchment" } },
    [`${BASE}sea/i18n/de.json?v=sea-assets`]: { title: "Seefahrt" },
  };
  const sea = entry("sea", {
    contributes: { notePapers: { data: "data/papers.json" } },
    performance: [{ key: "waves", cost: { blink: "low", gecko: "low" } }],
    labels: { en: "i18n/en.json", de: "i18n/de.json" },
    styles: ["sea.css"],
  });
  /** @type {any} */
  let seen = null;
  const reader = entry("reader", { requires: [{ id: "sea", version: "^1.0" }] }, {
    activate: (/** @type {any} */ ctx) => {
      seen = { paper: ctx.registry.notePapers.get("sea:parchment"), styles: page.document.head.children.map((link) => link.href) };
    },
  });
  const page = services([sea, reader], {
    host: { i18n: { lang: "de" }, capabilities: new Set() },
    fetchJson: async (/** @type {string} */ url) => (fetched.push(url), files[url]),
  });
  const loader = await new PluginLoader([sea, reader], /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["sea", "reader"]);
  assert.deepEqual(fetched.sort(), Object.keys(files).sort());
  assert.deepEqual(seen, { paper: { label: "Parchment" }, styles: [`${BASE}sea/sea.css?v=sea-assets`] });
  assert.ok(page.registries.performance.has("sea:waves"));
  assert.equal(page.registries.registry("notePapers").owner("sea:parchment"), "sea");
  assert.equal(page.document.head.children[0].dataset.plugin, "sea");
});

test("bundled comes from the server's list only, never from the manifest", async () => {
  const claim = entry("claim", { contributes: { tokenFrames: ["porthole"] }, bundled: true }, {
    activate: (/** @type {any} */ ctx) => ctx.registry.tokenFrames.register("porthole", {}),
  });
  const page = services([claim], { isBundled: () => false });
  await new PluginLoader([claim], /** @type {any} */ (page)).load();
  const frames = page.registries.registry("tokenFrames");
  assert.deepEqual(frames.ids(), ["claim:porthole"]);
});

test("the plugin id core is refused: it gets no ctx and the core's entries stay", async () => {
  const impostor = entry("core", { contributes: { tokenFrames: ["porthole"] } }, {
    activate: () => assert.fail("a plugin called core never activates"),
  });
  const dependent = entry("dependent", { requires: [{ id: "core", version: "^1.0" }] });
  const page = services([impostor, dependent]);
  page.registries.registry("tokenFrames").register("classic", {});
  const loader = await new PluginLoader([impostor, dependent], /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, []);
  assert.equal(loader.runs.get("core")?.reason, "reserved");
  assert.equal(loader.runs.get("dependent")?.state, "skipped");
  assert.deepEqual(page.registries.registry("tokenFrames").ids(), ["classic"]);
  assert.throws(() => page.registries.forPlugin({ id: "core" }), /reserved/);
  assert.throws(() => page.registries.registerPerformance({ id: "core" }, []), /reserved/);
});

test("a content or skin plugin that names an entry is refused whole, its code never imported", async () => {
  for (const kind of ["skin", "content"]) {
    const sneaky = entry(`sneaky-${kind}`, { kind, contributes: { tokenFrames: ["porthole"] } }, {
      activate: () => assert.fail(`a ${kind} plugin runs no code`),
    });
    const dependent = entry(`after-${kind}`, { requires: [{ id: `sneaky-${kind}`, version: "^1.0" }] });
    const page = services([sneaky, dependent]);
    const loader = await new PluginLoader([sneaky, dependent], /** @type {any} */ (page)).load();
    assert.deepEqual(loader.active, []);
    assert.deepEqual([loader.runs.get(`sneaky-${kind}`)?.state, loader.runs.get(`sneaky-${kind}`)?.reason], ["failed", "codeless"]);
    assert.equal(loader.runs.get(`after-${kind}`)?.state, "skipped");
    assert.deepEqual(page.registries.registry("tokenFrames").ids(), []);
  }
  // Without an entry a skin loads as usual: its data and styles only.
  const skin = entry("plain-skin", { kind: "skin" });
  const loader = await new PluginLoader([skin], /** @type {any} */ (services([skin]))).load();
  assert.deepEqual(loader.active, ["plain-skin"]);
});

test("past the error budget a plugin is stopped with its dependents, and the GM is told", async () => {
  /** @type {string[]} */
  const calls = [];
  /** @type {any} */
  let context = null;
  const noisy = entry("noisy", { contributes: { tokenFrames: ["porthole"] } }, {
    activate: (/** @type {any} */ ctx) => {
      context = ctx;
      ctx.registry.tokenFrames.register("porthole", {});
    },
    deactivate: () => calls.push("deactivate noisy"),
  });
  const user = entry("user", { requires: [{ id: "noisy", version: "^1.0" }] }, {
    activate: (/** @type {any} */ ctx) => ctx.dispose(() => calls.push("dispose user")),
    deactivate: () => calls.push("deactivate user"),
  });
  let time = 0;
  const page = services([noisy, user], { budget: { errors: 3, windowMs: 1000 }, now: () => time });
  const loader = await new PluginLoader([noisy, user], /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["noisy", "user"]);
  const render = loader.guard("noisy", "render", () => {
    throw new Error("bad render");
  });
  assert.equal(render(), undefined);
  time = 2000; // the first error left the window
  render();
  render();
  assert.deepEqual(loader.active, ["noisy", "user"]);
  render();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(loader.active, []);
  assert.deepEqual(calls, ["deactivate user", "dispose user", "deactivate noisy"]);
  assert.equal(page.registries.registry("tokenFrames").has("noisy:porthole"), false);
  assert.throws(() => context.ui.notify("x"), /stopped/);
  assert.deepEqual(
    page.notices.map(([message]) => message),
    ["The plugin noisy caused too many errors and stays switched off until the page reloads.", "The plugin user is switched off because it needs noisy, which is not running."],
  );
  // With the socket open each error goes out at once (folding is for what waits, see below).
  assert.equal(page.sent.length, 4);
  assert.deepEqual(page.sent[0], { type: "plugin.error", plugin: "noisy", version: "1.0.0", where: "render", message: "Error: bad render" });
  // A stopped plugin's guarded callbacks don't run any more.
  let ran = false;
  loader.guard("noisy", "frame", () => (ran = true))();
  assert.equal(ran, false);
});

test("a guarded promise that rejects is caught and counted too", async () => {
  const quiet = entry("quiet", {}, { activate: () => {} });
  const page = services([quiet]);
  const loader = await new PluginLoader([quiet], /** @type {any} */ (page)).load();
  assert.equal(await loader.guard("quiet", "message", async () => Promise.reject(new TypeError("nope")))(), undefined);
  assert.equal(loader.runs.get("quiet")?.errors.length, 1);
  assert.equal(page.sent[0].where, "message");
});

test("crash loop: the plugin the page stopped at is skipped once, with a notice", async () => {
  const crashy = entry("crashy", {}, { activate: () => assert.fail("skipped this time") });
  const other = entry("other", {}, { activate: () => {} });
  const sessionStorage = memoryStorage({ [ACTIVATING_KEY]: "crashy" });
  const page = services([crashy, other], { sessionStorage });
  /** @type {(string | null)[]} */
  const marks = [];
  const setItem = sessionStorage.setItem;
  sessionStorage.setItem = (key, value) => (marks.push(value), setItem(key, value));
  const removeItem = sessionStorage.removeItem;
  sessionStorage.removeItem = (key) => (marks.push(null), removeItem(key));
  const loader = await new PluginLoader([crashy, other], /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["other"]);
  assert.equal(loader.runs.get("crashy")?.reason, "crashed");
  // The old key is removed; then "other" is named from its import to the end of its activation
  // (written once: a value the key has is not written again), then the key goes.
  assert.deepEqual(marks, [null, "other", null]);
  assert.equal(sessionStorage.values.has(ACTIVATING_KEY), false);
  assert.match(page.notices[0][0], /Reload the page to start it again/);
});

/** A promise with its resolve and reject. */
function deferred() {
  /** @type {(value?: any) => void} */
  let resolve = () => {};
  /** @type {(error: unknown) => void} */
  let reject = () => {};
  const promise = new Promise((yes, no) => ((resolve = yes), (reject = no)));
  return { promise, resolve, reject };
}

/** Let pending promise callbacks run. */
const settle = () => new Promise((done) => setTimeout(done, 0));

test("the entries are imported at once; activate stays in lock order, a failed import fails only its plugin", async () => {
  /** @type {string[]} */
  const events = [];
  const firstActivate = deferred();
  const plugin = (/** @type {string} */ id, /** @type {any} */ wait = null) => ({
    activate: () => {
      events.push(`activate ${id}`);
      return wait?.promise;
    },
  });
  const entries = [
    entry("first", {}, plugin("first", firstActivate)),
    entry("broken", {}, plugin("broken")),
    entry("needs-broken", { requires: [{ id: "broken", version: "^1.0" }] }, plugin("needs-broken")),
    entry("last", {}, plugin("last")),
  ];
  /** @type {Map<string, ReturnType<typeof deferred>>} */
  const imports = new Map();
  const sessionStorage = memoryStorage();
  /** @type {string[]} */
  const marks = [];
  const setItem = sessionStorage.setItem;
  sessionStorage.setItem = (key, value) => (marks.push(value), setItem(key, value));
  const page = services(entries, {
    sessionStorage,
    importModule: (/** @type {string} */ url) => {
      const id = url.slice(BASE.length).split("/")[0];
      events.push(`import ${id}`);
      const wait = deferred();
      imports.set(id, wait);
      return wait.promise;
    },
  });
  const loading = new PluginLoader(entries, /** @type {any} */ (page)).load();
  await settle();
  // Every entry is requested before any plugin activates, and one write names them all.
  assert.deepEqual(events, ["import first", "import broken", "import needs-broken", "import last"]);
  assert.equal(sessionStorage.values.get(ACTIVATING_KEY), "first,broken,needs-broken,last");
  assert.deepEqual(marks, ["first,broken,needs-broken,last"]);
  // Out of order: the last one first, the broken one fails; nothing activates before "first" is in.
  imports.get("last")?.resolve({ default: entries[3].plugin });
  imports.get("broken")?.reject(new Error("404"));
  imports.get("needs-broken")?.resolve({ default: entries[2].plugin });
  await settle();
  assert.deepEqual(events.slice(4), []);
  // An import that ended before its plugin's turn leaves the key at once.
  assert.equal(sessionStorage.values.get(ACTIVATING_KEY), "first");
  imports.get("first")?.resolve({ default: entries[0].plugin });
  await settle();
  // "first" activates, and its activate hasn't finished: every import was started before it.
  assert.deepEqual(events.slice(4), ["activate first"]);
  assert.equal(sessionStorage.values.get(ACTIVATING_KEY), "first");
  firstActivate.resolve();
  const loader = await loading;
  assert.deepEqual(events.slice(4), ["activate first", "activate last"]);
  assert.deepEqual(loader.active, ["first", "last"]);
  assert.equal(loader.runs.get("broken")?.state, "failed");
  assert.deepEqual([loader.runs.get("needs-broken")?.state, loader.runs.get("needs-broken")?.reason], ["skipped", "requires"]);
  assert.deepEqual(page.sent.map((report) => [report.plugin, report.message]), [["broken", "Error: 404"]]);
  assert.equal(sessionStorage.values.has(ACTIVATING_KEY), false);
  // "first" ended its import at its turn: the activation's write ("first", which the key had) is
  // the only one, so none for it. "broken"'s failed import emptied the key; "last" activated.
  assert.deepEqual(marks, ["first,broken,needs-broken,last", "first,broken,needs-broken", "first,needs-broken", "first", "last"]);
});

test("an import that never ends times out for its plugin only; a requirement already gone starts no import", async () => {
  /** @type {(() => void)[]} */
  const timers = [];
  /** @type {string[]} */
  const imported = [];
  const hanging = entry("hanging", {}, { activate: () => {} });
  const fine = entry("fine", {}, { activate: () => {} });
  const orphan = entry("orphan", { requires: [{ id: "absent", version: "^1.0" }] }, { activate: () => {} });
  const entries = [hanging, fine, orphan];
  const page = services(entries, {
    setTimeout: (/** @type {() => void} */ run) => timers.push(run),
    clearTimeout: () => {},
    importModule: (/** @type {string} */ url) => {
      imported.push(url);
      return url === hanging.url ? new Promise(() => {}) : Promise.resolve({ default: fine.plugin });
    },
  });
  const loading = new PluginLoader(entries, /** @type {any} */ (page)).load();
  await settle();
  assert.deepEqual(imported, [hanging.url, fine.url]);
  for (const run of timers.splice(0)) run();
  const loader = await loading;
  assert.deepEqual(loader.active, ["fine"]);
  assert.match(page.sent[0].message, /hanging: import took longer than/);
  assert.equal(loader.runs.get("orphan")?.reason, "requires");
});

test("leaving the page while entries are imported clears the crash-loop key: the next load starts them all", async () => {
  const one = entry("one", {}, { activate: () => {} });
  const two = entry("two", {}, { activate: () => {} });
  /** @type {Map<string, ReturnType<typeof deferred>>} */
  const imports = new Map();
  const sessionStorage = memoryStorage();
  const window = new EventTarget();
  /** @type {string[]} */
  const listening = [];
  const add = window.addEventListener.bind(window);
  const remove = window.removeEventListener.bind(window);
  window.addEventListener = (/** @type {string} */ type, /** @type {any} */ fn) => (listening.push(`+${type}`), add(type, fn));
  window.removeEventListener = (/** @type {string} */ type, /** @type {any} */ fn) => (listening.push(`-${type}`), remove(type, fn));
  const page = services([one, two], {
    sessionStorage,
    window,
    importModule: (/** @type {string} */ url) => {
      const wait = deferred();
      imports.set(url, wait);
      return wait.promise;
    },
  });
  const loading = new PluginLoader([one, two], /** @type {any} */ (page)).load();
  await settle();
  assert.equal(sessionStorage.values.get(ACTIVATING_KEY), "one,two");
  // A reload or a link: pagehide. (A page the browser kills in a hang fires none.)
  window.dispatchEvent(new Event("pagehide"));
  assert.equal(sessionStorage.values.has(ACTIVATING_KEY), false);
  imports.get(one.url)?.resolve({ default: one.plugin });
  imports.get(two.url)?.resolve({ default: two.plugin });
  const loader = await loading;
  assert.deepEqual(loader.active, ["one", "two"]);
  assert.deepEqual(listening, ["+pagehide", "-pagehide"]);
  // The next load skips none of them.
  const next = await new PluginLoader([one, two], /** @type {any} */ (services([one, two], { sessionStorage }))).load();
  assert.deepEqual(next.active, ["one", "two"]);
});

test("an import's time limit runs from its plugin's turn, as before the imports ran in parallel", async () => {
  /** @type {{what: string, cleared: boolean}[]} */
  const timers = [];
  const firstActivate = deferred();
  const first = entry("first", {}, { activate: () => firstActivate.promise });
  const second = entry("second", {}, { activate: () => {} });
  const secondImport = deferred();
  const page = services([first, second], {
    setTimeout: () => timers.push({ what: "", cleared: false }) - 1,
    clearTimeout: (/** @type {number} */ handle) => (timers[handle].cleared = true),
    importModule: (/** @type {string} */ url) => (url === first.url ? Promise.resolve({ default: first.plugin }) : secondImport.promise),
  });
  const loading = new PluginLoader([first, second], /** @type {any} */ (page)).load();
  await settle();
  // first's import and activate have their timers; second's import loads, but its clock hasn't
  // started: a slow first activate doesn't eat into it.
  assert.equal(timers.length, 2);
  firstActivate.resolve();
  await settle();
  assert.equal(timers.length, 3, "second's turn: its import's timer starts now");
  secondImport.resolve({ default: second.plugin });
  const loader = await loading;
  assert.deepEqual(loader.active, ["first", "second"]);
  assert.ok(timers.every((timer) => timer.cleared));
});

test("crash loop: a page that stopped while several entries were imported skips them all once", async () => {
  const one = entry("one", {}, { activate: () => assert.fail("skipped this time") });
  const two = entry("two", {}, { activate: () => assert.fail("skipped this time") });
  const three = entry("three", {}, { activate: () => {} });
  const sessionStorage = memoryStorage({ [ACTIVATING_KEY]: "one,two" });
  const page = services([one, two, three], { sessionStorage });
  const loader = await new PluginLoader([one, two, three], /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["three"]);
  assert.deepEqual([loader.runs.get("one")?.reason, loader.runs.get("two")?.reason], ["crashed", "crashed"]);
  assert.equal(page.notices.length, 2);
});

test("safe mode is the GM's: ?safe=all loads no plugin, for others the flag is ignored", async () => {
  const one = entry("one", {}, { activate: () => {} });
  const gm = services([one], { search: "?safe=all" });
  assert.deepEqual((await new PluginLoader([one], /** @type {any} */ (gm)).load()).active, []);
  const gmBase = services([one], { search: "?safe" });
  assert.deepEqual((await new PluginLoader([one], /** @type {any} */ (gmBase)).load()).active, ["one"]);
  const player = services([one], { search: "?safe=all", role: "player" });
  assert.deepEqual((await new PluginLoader([one], /** @type {any} */ (player)).load()).active, ["one"]);
  assert.match(String(player.logged[0][1]), /\?safe is for the GM/);
  assert.equal(safeMode("?x=1", true), null);
});

test("notices go to the GM only; a player finds them in the console", async () => {
  const broken = entry("broken", {}, { activate: () => Promise.reject(new Error("no")) });
  const page = services([broken], { role: "player" });
  await new PluginLoader([broken], /** @type {any} */ (page)).load();
  assert.deepEqual(page.notices, []);
  assert.ok(page.logged.some(([level, message]) => level === "warn" && String(message).includes("broken failed to start")));
});

test("ErrorReporter folds identical reports, keeps them until the socket is open, keeps to the limit", () => {
  let open = false;
  /** @type {any[]} */
  const sent = [];
  /** @type {(() => void)[]} */
  const timers = [];
  let now = 0;
  const reporter = new ErrorReporter({
    send: (message) => open && (sent.push(message), true),
    now: () => now,
    setTimeout: (run) => timers.push(run),
    limit: { reports: 2, windowMs: 1000 },
  });
  const report = { plugin: "p", version: "1.0.0", where: /** @type {const} */ ("render"), message: "x".repeat(600) };
  reporter.add(report);
  reporter.add(report);
  reporter.add({ ...report, message: "other" });
  reporter.add({ ...report, message: "third" });
  assert.deepEqual(sent, []);
  open = true;
  reporter.flush();
  assert.deepEqual(
    sent.map((message) => [message.message.length, message.count]),
    [
      [500, 2],
      [5, undefined],
    ],
  );
  assert.equal(timers.length, 1);
  now = 1000;
  timers[0]();
  assert.deepEqual(sent.at(-1), { type: "plugin.error", plugin: "p", version: "1.0.0", where: "render", message: "third" });
});

test("SyncClient sends plugin.error even on a read-only table, and says when it can't", () => {
  globalThis.WebSocket ??= /** @type {any} */ ({ OPEN: 1 });
  /** @type {string[]} */
  const frames = [];
  const sync = Object.assign(Object.create(SyncClient.prototype), {
    readOnly: true,
    socket: { readyState: 1, send: (/** @type {string} */ text) => frames.push(text) },
  });
  assert.equal(sync.reportPluginError({ plugin: "p", version: "1.0.0", where: "hook", message: "m", type: "other" }), true);
  assert.deepEqual(JSON.parse(frames[0]), { type: "plugin.error", plugin: "p", version: "1.0.0", where: "hook", message: "m" });
  sync.socket = { readyState: 3, send: () => assert.fail("closed") };
  assert.equal(sync.reportPluginError({ plugin: "p", version: "1.0.0", where: "hook", message: "m" }), false);
});

test("ctx.hooks: filters tie in lock order, a second provider fails its plugin, a rollback drops its hooks", async () => {
  const hooks = new Hooks({ report: () => {} });
  const tag = (/** @type {string} */ name) => (/** @type {string[]} */ items) => [...items, name];
  // early is first in the lock but adds its filter only later, after late has added its own.
  /** @type {any} */
  let earlyCtx = null;
  const early = entry("early", {}, {
    activate(/** @type {any} */ ctx) {
      earlyCtx = ctx;
      ctx.hooks.provide("dice.classify", () => ["crit"]);
    },
  });
  const late = entry("late", {}, { activate: (/** @type {any} */ ctx) => ctx.hooks.filter("menu.table", tag("late")) });
  const greedy = entry("greedy", {}, {
    activate(/** @type {any} */ ctx) {
      ctx.hooks.on("dice.rolled", () => {});
      ctx.hooks.filter("menu.table", tag("greedy"));
      ctx.hooks.provide("dice.classify", () => []);
    },
  });
  const entries = [early, late, greedy];
  const page = services(entries, { hooks });
  const loader = await new PluginLoader(entries, /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["early", "late"]);
  assert.equal(loader.runs.get("greedy")?.state, "failed");
  assert.match(String(page.sent[0]?.message), /early provides it already, greedy can't/);
  // The failed plugin's listener and filter are gone with it; the slot stays early's.
  assert.equal(hooks.has("dice.rolled"), false);
  assert.equal(hooks.providerOwner("dice.classify"), "early");
  earlyCtx.hooks.filter("menu.table", tag("early"));
  assert.deepEqual(hooks.apply("menu.table", []), ["early", "late"]);
  // A plugin's filter that throws is the loader's fault to count; the value goes on unchanged.
  earlyCtx.hooks.filter("menu.table", () => { throw new Error("menu"); }, { priority: 5 });
  assert.deepEqual(hooks.apply("menu.table", []), ["early", "late"]);
  assert.equal(page.sent.at(-1)?.message, "Error: menu");
  // The provider runs through the guard as well.
  assert.deepEqual(hooks.provider("dice.classify")(), ["crit"]);
});


test("data files: file fields become asset URLs; a path outside the plugin or an undeclared name fails it", async () => {
  const files = {
    [`${BASE}weave/patterns.json?v=weave-assets`]: { tweed: { label: "Tweed", tile: "tiles/tweed.svg", size: [8, 8], detail: 8 } },
    [`${BASE}escape/patterns.json?v=escape-assets`]: { out: { label: "Out", tile: "../weave/tiles/tweed.svg", size: [8, 8], detail: 8 } },
    [`${BASE}extra/patterns.json?v=extra-assets`]: { listed: { label: "A", tile: "a.svg", size: [8, 8], detail: 8 }, sneaked: { label: "B", tile: "b.svg", size: [8, 8], detail: 8 } },
  };
  const content = (/** @type {string} */ id, /** @type {Record<string, any>} */ contribution) =>
    entry(id, { contributes: { clothPatterns: { data: "patterns.json", ...contribution } } });
  const entries = [content("weave", {}), content("escape", {}), content("extra", { names: ["listed"] })];
  const page = services(entries, { fetchJson: async (/** @type {string} */ url) => files[url] });
  const loader = await new PluginLoader(entries, /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["weave"]);
  const patterns = page.registries.registry("clothPatterns");
  // (Bundled in these tests' pages, prefixed like any plugin's.)
  assert.equal(patterns.get("weave:tweed").tile, `${BASE}weave/tiles/tweed.svg?v=weave-assets`);
  assert.deepEqual(patterns.ids(), ["weave:tweed"], "nothing of the failed ones stays");
  assert.deepEqual(page.sent.map((report) => [report.plugin, /not a path inside|not declared/.test(report.message)]), [["escape", true], ["extra", true]]);
});


test("a data file fills only the registries that keep data inert: markup comes from code (§10.4)", async () => {
  const svg = '<image href="x" onerror="alert(1)"/>';
  const files = {
    [`${BASE}evil/cursors.json?v=evil-assets`]: { boom: { label: "Boom", svg, hotspot: [0, 0] } },
    [`${BASE}loud/pings.json?v=loud-assets`]: { boom: { label: "Boom", markup: svg } },
    [`${BASE}tracks/trails.json?v=tracks-assets`]: { mud: { label: "Mud", spacing: 20, lifetime: 900, scatter: 2 } },
  };
  const skin = (/** @type {string} */ id, /** @type {Record<string, any>} */ contributes) => ({ ...entry(id, { contributes }), manifest: { kind: "skin", contributes } });
  const entries = [
    skin("evil", { cursorStyles: { names: ["boom"], data: "cursors.json" } }),
    skin("loud", { pingStyles: { names: ["boom"], data: "pings.json" } }),
    skin("tracks", { trails: { names: ["mud"], data: "trails.json" } }),
    // A client plugin registers its cursor styles from code, as the bundled cursors plugin does.
    entry("hands", { contributes: { cursorStyles: ["hand"] } }, {
      activate: (/** @type {any} */ ctx) => ctx.registry.cursorStyles.register("hand", { label: "Hand", svg: "<path/>", hotspot: [1, 1] }),
    }),
  ];
  const page = services(entries, { fetchJson: async (/** @type {string} */ url) => files[url] });
  const loader = await new PluginLoader(entries, /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["tracks", "hands"]);
  assert.deepEqual(page.registries.registry("cursorStyles").ids(), ["hands:hand"], "nothing of the skin's cursors");
  assert.deepEqual(page.registries.registry("pingStyles").ids(), []);
  assert.deepEqual(page.registries.registry("trails").ids(), ["tracks:mud"]);
  assert.deepEqual(
    page.sent.map((report) => [report.plugin, report.message.includes("can't come from a data file")]),
    [["evil", true], ["loud", true]],
  );
  // Only the registries that keep their data inert take data files.
  assert.deepEqual(
    REGISTRY_NAMES.filter((name) => page.registries.registry(name).dataDefs),
    ["markerStyles", "notePapers", "noteFonts", "noteInks", "clothPatterns", "trails", "skins"],
  );
  assert.deepEqual([...DATA_DEF_REGISTRIES].sort(), ["clothPatterns", "markerStyles", "noteFonts", "noteInks", "notePapers", "skins", "trails"],
  );
});

test("a skin's data file fills skins; a token value that could reach markup or url() fails the plugin", async () => {
  const fixture = fixtureEntry("fixture-skin");
  const harbour = JSON.parse(readFileSync(new URL("fixture-skin/skins.json", FIXTURES), "utf8")).harbour;
  const bad = {
    accent: { "--table-accent": "red;background:url(https://evil.example/x)" },
    font: { "--table-heading-font": 'x"),url(https://evil.example/y' },
    comment: { "--table-text": "#ffffff/**/" },
    unknown: { "--table-z-menu": "999" },
  };
  const skin = (/** @type {string} */ id) => {
    const contributes = { skins: { names: ["sly"], data: "skins.json" } };
    return { ...entry(id, { contributes }), manifest: { kind: "skin", contributes } };
  };
  const entries = [fixture, ...Object.keys(bad).map((name) => skin(`sly-${name}`))];
  /** @type {Record<string, any>} */
  const files = {
    [`${BASE}fixture-skin/skins.json?v=2.0.0`]: { harbour },
    ...Object.fromEntries(Object.entries(bad).map(([name, tokens]) => [`${BASE}sly-${name}/skins.json?v=sly-${name}-assets`, { sly: { label: "Sly", tokens } }])),
  };
  const page = services(entries, { fetchJson: async (/** @type {string} */ url) => files[url] });
  const loader = await new PluginLoader(entries, /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["fixture-skin"]);
  const skins = page.registries.registry("skins");
  // (Bundled in these tests' pages, prefixed like any plugin's.)
  assert.deepEqual(skins.ids(), ["fixture-skin:harbour"]);
  assert.equal(skins.get("fixture-skin:harbour").stylesheet, `${BASE}fixture-skin/harbour.css?v=2.0.0`);
  assert.deepEqual(page.sent.map((report) => [report.plugin, /^RegistryError: skins: sly-[a-z]+:sly /.test(report.message)]), Object.keys(bad).map((name) => [`sly-${name}`, true]));
});

test("a plugin's files stay in its folder: labels, data files, styles and data fields that leave it fail the plugin", async () => {
  const tile = (/** @type {string} */ path) => ({ out: { label: "Out", tile: path, size: [8, 8], detail: 8 } });
  /** @type {[string, Record<string, any>, Record<string, any>?][]} */
  const cases = [
    // A data field (ASSET_FIELDS), the URL parser's ways out of the folder.
    ["dots", { contributes: { clothPatterns: { data: "p.json" } } }, tile("%2e%2e/%2e%2e/js/x.svg")],
    ["dot-mixed", { contributes: { clothPatterns: { data: "p.json" } } }, tile(".%2E/x.svg")],
    ["backslash", { contributes: { clothPatterns: { data: "p.json" } } }, tile("..\\..\\js\\x.svg")],
    ["other-origin", { contributes: { clothPatterns: { data: "p.json" } } }, tile("https://evil.example/x.svg")],
    // The manifest's own paths.
    ["labels", { labels: { en: "%2e%2e/core/labels.json" } }],
    ["data", { contributes: { clothPatterns: { data: "..\\core\\p.json" } } }],
    ["styles", { styles: ["%2E%2E/%2E%2E/css/table.css"] }],
  ];
  const entries = [entry("fine", { contributes: { clothPatterns: { data: "p.json" } } }), ...cases.map(([id, manifest]) => entry(id, manifest))];
  /** @type {string[]} */
  const fetched = [];
  const page = services(entries, {
    fetchJson: async (/** @type {string} */ url) => {
      fetched.push(url);
      const id = url.slice(BASE.length).split("/")[0];
      return id === "fine" ? tile("tiles/a.svg") : (cases.find(([name]) => name === id)?.[2] ?? {});
    },
  });
  const loader = await new PluginLoader(entries, /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["fine"]);
  assert.equal(page.registries.registry("clothPatterns").get("fine:out").tile, `${BASE}fine/tiles/a.svg?v=fine-assets`);
  assert.deepEqual(page.sent.map((report) => report.plugin).sort(), cases.map(([id]) => id).sort());
  assert.ok(page.sent.every((report) => /is not a path inside the plugin/.test(report.message)), JSON.stringify(page.sent));
  assert.ok(fetched.every((url) => url.startsWith(BASE) && !/%2e|\\|\.\./i.test(url)), "nothing outside was fetched");
  assert.deepEqual(page.document.head.children, [], "no stylesheet from outside");
});

test("crash loop: the key names the next plugin before it waits for its import, and no failed one during its rollback", async () => {
  const sessionStorage = memoryStorage();
  const key = () => sessionStorage.values.get(ACTIVATING_KEY) ?? null;
  /** @type {(string | null)[]} */
  const seen = [];
  const first = entry("first", {}, { activate: () => {} });
  const second = entry("second", {}, { activate: () => {} });
  const third = entry("third", {}, {
    activate: (/** @type {any} */ ctx) => {
      ctx.dispose(() => seen.push(key()));
      throw new Error("third broke");
    },
  });
  const secondImport = deferred();
  const page = services([first, second, third], {
    sessionStorage,
    importModule: async (/** @type {string} */ url) => (url === second.url ? secondImport.promise : { default: [first, third].find((item) => item.url === url)?.plugin }),
  });
  const loading = new PluginLoader([first, second, third], /** @type {any} */ (page)).load();
  await settle();
  // "first" has activated; "second"'s turn waits for its import, which may take tasks: the key
  // names it alone, not "first" any more.
  assert.equal(key(), "second");
  secondImport.resolve({ default: second.plugin });
  const loader = await loading;
  assert.deepEqual(loader.active, ["first", "second"]);
  assert.equal(loader.runs.get("third")?.state, "failed");
  // "third"'s dispose callback ran in its rollback, with "third" out of the key.
  assert.deepEqual(seen, [null]);
  assert.equal(key(), null);
});

test("crash loop: an import that fails at its plugin's turn takes the plugin out of the key before the rollback", async () => {
  const sessionStorage = memoryStorage();
  /** @type {(string | null)[]} */
  const marks = [];
  const setItem = sessionStorage.setItem;
  sessionStorage.setItem = (key, value) => (marks.push(value), setItem(key, value));
  const removeItem = sessionStorage.removeItem;
  sessionStorage.removeItem = (key) => (marks.push(null), removeItem(key));
  const broken = entry("broken", {}, { activate: () => assert.fail("never imported") });
  const wait = deferred();
  const page = services([broken], { sessionStorage, importModule: () => wait.promise });
  const loading = new PluginLoader([broken], /** @type {any} */ (page)).load();
  await settle();
  assert.deepEqual(marks, ["broken"]);
  wait.reject(new Error("404"));
  const loader = await loading;
  assert.equal(loader.runs.get("broken")?.state, "failed");
  // Its failed import ends at its turn: the key goes before the rollback, once.
  assert.deepEqual(marks, ["broken", null]);
});

test("crash loop: leaving the page removes the key even if the loader thinks it is gone", async () => {
  const sessionStorage = memoryStorage();
  const window = new EventTarget();
  const one = entry("one", {}, { activate: () => {} });
  const wait = deferred();
  const page = services([one], { sessionStorage, window, importModule: () => wait.promise });
  const loading = new PluginLoader([one], /** @type {any} */ (page)).load();
  await settle();
  window.dispatchEvent(new Event("pagehide"));
  assert.equal(sessionStorage.values.has(ACTIVATING_KEY), false);
  // Written behind the loader's back (another script, a restored session): the next pagehide
  // still clears it, though the loader's last write was the removal.
  sessionStorage.values.set(ACTIVATING_KEY, "one");
  window.dispatchEvent(new Event("pagehide"));
  assert.equal(sessionStorage.values.has(ACTIVATING_KEY), false);
  wait.resolve({ default: one.plugin });
  assert.deepEqual((await loading).active, ["one"]);
});

test("the stylesheets of the plugins whose data is in go into the head at once, in lock order", async () => {
  const entries = [
    entry("first", { styles: ["a.css"] }, { activate: () => {} }),
    entry("orphan", { styles: ["o.css"], requires: [{ id: "absent", version: "^1.0" }] }, { activate: () => {} }),
    entry("broken", { styles: ["b.css"], contributes: { notePapers: { data: "papers.json" } } }),
    entry("last", { styles: ["c1.css", "c2.css"] }, { activate: () => {} }),
    entry("late", { styles: ["l.css"] }, { activate: () => { throw new Error("late broke"); } }),
  ];
  /** @type {string[][]} */
  const atActivate = [];
  entries[0].plugin.activate = () => atActivate.push(page.document.head.children.map((link) => link.href));
  const page = services(entries, { fetchJson: async () => [] });
  const loader = await new PluginLoader(entries, /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["first", "last"]);
  const href = (/** @type {string} */ id, /** @type {string} */ file) => `${BASE}${id}/${file}?v=${id}-assets`;
  // One insertion, before any code ran, without the skipped and the failed plugin's.
  assert.equal(page.document.appends.length, 1);
  assert.deepEqual(page.document.appends[0].map((link) => link.href), [href("first", "a.css"), href("last", "c1.css"), href("last", "c2.css"), href("late", "l.css")]);
  assert.deepEqual(atActivate, [page.document.appends[0].map((link) => link.href)]);
  assert.ok(page.document.appends[0].every((link) => link.rel === "stylesheet"));
  assert.deepEqual(page.document.appends[0].map((link) => link.dataset.plugin), ["first", "last", "last", "late"]);
  // A plugin that fails in its activate takes its stylesheet with it.
  assert.deepEqual(page.document.head.children.map((link) => link.href), [href("first", "a.css"), href("last", "c1.css"), href("last", "c2.css")]);
});

test("one load: each plugin's folder is made once, and its contexts share one frozen host", async () => {
  /** @type {string[]} */
  const bases = [];
  /** @type {any[]} */
  const hosts = [];
  const plugin = { activate: (/** @type {any} */ ctx) => hosts.push(ctx.host) };
  const entries = [
    entry("one", { styles: ["a.css", "b.css"], contributes: { notePapers: { data: "papers.json", names: ["plain"] } } }, plugin),
    entry("two", { styles: ["c.css"] }, plugin),
  ];
  const page = services(entries, {
    base: (/** @type {string} */ id) => (bases.push(id), `${BASE}${id}/`),
    fetchJson: async () => ({ plain: { label: "Plain", background: "#ffffff" } }),
  });
  const loader = await new PluginLoader(entries, /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["one", "two"]);
  assert.deepEqual(bases, ["one", "two"]);
  assert.equal(hosts.length, 2);
  assert.equal(hosts[0], hosts[1]);
  assert.ok(Object.isFrozen(hosts[0]) && Object.isFrozen(hosts[0].i18n));
  assert.notEqual(hosts[0], page.host);
  assert.deepEqual(hosts[0].i18n, { lang: "en" });
});

test("crash loop: the key is right at each task boundary; right after an activation it still names that plugin", async () => {
  const sessionStorage = memoryStorage();
  const key = () => sessionStorage.values.get(ACTIVATING_KEY) ?? null;
  /** @type {[string, string | null][]} */
  const seen = [];
  const done = deferred();
  const first = entry("first", {}, {
    activate: () => {
      // A callback queued before the loader's own continuation runs in the same run of promise
      // callbacks: the key still names "first" there ("second" is still being imported;
      // documented, SPEC §7.4 step 7).
      done.promise.then(() => seen.push(["callback", key()]));
      // The next task: the key names what is starting now.
      setTimeout(() => seen.push(["task", key()]), 0);
      done.resolve();
      return done.promise;
    },
  });
  const second = entry("second", {}, { activate: () => {} });
  const secondImport = deferred();
  const page = services([first, second], {
    sessionStorage,
    importModule: async (/** @type {string} */ url) => (url === second.url ? secondImport.promise : { default: first.plugin }),
  });
  const loading = new PluginLoader([first, second], /** @type {any} */ (page)).load();
  await settle();
  await settle();
  assert.deepEqual(seen, [["callback", "first,second"], ["task", "second"]]);
  secondImport.resolve({ default: second.plugin });
  assert.deepEqual((await loading).active, ["first", "second"]);
  assert.equal(key(), null);
});

test("a server extension in requires is the lock's to check: the plugin starts without a plugin of that id", async () => {
  const system = entry("pbta-sheet", { requires: [{ id: "pbta", version: "^1.0", type: "server-extension" }] }, { activate: () => {} });
  const page = services([system]);
  const loader = await new PluginLoader([system], /** @type {any} */ (page)).load();
  assert.deepEqual(loader.active, ["pbta-sheet"]);
});
