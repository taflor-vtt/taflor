// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { isAbsolute, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { readBundle } from "../../scripts/bundle/sources.mjs";
import { Access, API_URL, coreRegistries, Emitter, ErrorReporter, PluginLoader, pluginMessages, pluginObjects, pluginTable } from "./client.js";
import { fakeHost } from "./host.js";
import { assertValidManifest, declaredMessages } from "./manifest.js";
import { perfProbe } from "./perf.js";
import { memorySync } from "./sync.js";

// A plugin imports the core's API by name (SPEC §7.1), through the page's import map; in Node
// the kit resolves that name for the plugin's modules.
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "@taflor/api") return { url: API_URL, shortCircuit: true, format: "module" };
    return nextResolve(specifier, context);
  },
});

/**
 * @typedef {Object} MountOptions
 * @property {{activate: (ctx: any) => unknown, deactivate?: () => unknown}} [plugin]  the entry
 *   module's default export; without it the entry is imported from `dir`
 * @property {string | URL} [dir]  the plugin's folder: the manifest's files are checked there,
 *   and its entry, labels and data files are read from it
 * @property {boolean | string | URL} [bundle]  with `dir`: start the plugin from its bundle
 *   (scripts/bundle, bundle format 1) instead of its source entry; `true` takes `<dir>/_bundle/`,
 *   a path another folder that holds a `bundle.json` (`bundle-plugins.mjs --out`). Throws when the
 *   bundle is missing, of another plugin or stale (built from other sources)
 * @property {import("../../server/taflor_server/static/table/js/types.js").ClientHost} [host]
 *   default `fakeHost()`
 * @property {import("./sync.js").MemorySync} [sync]  default a `memorySync()` with the host's
 *   user and role
 * @property {Record<string, unknown>} [settings]  the plugin's settings (its lock entry's)
 * @property {boolean} [bundled]  a bundled plugin, as its lock entry says (its ids are
 *   `<plugin>:<name>` like every plugin's); default false
 * @property {import("./client.js").Registries} [registries]  default fresh ones that hold the
 *   core's entries (its Performance switches, object kinds, ...)
 * @property {import("./perf.js").PerfProbe} [probe]  runs `ctx.frame`; default a new one
 * @property {number} [timeoutMs]  how long `activate` may take; default the loader's 5 s
 * @property {boolean} [allowFailure]  return a plugin that failed instead of throwing
 * @property {any} [mounts]  a table's mount points (`table.mounts`): the plugin's "Add" entries,
 *   HUD buttons and menus go there, as on its page; default its own
 * @property {any} [tools]  a table's tool chain (`table.tools`): the plugin's tools go there;
 *   default its own
 * @property {import("../../server/taflor_server/static/table/js/plugins/hooks.js").Hooks} [hooks]
 *   the page's hooks (`ctx.hooks`, SPEC §7.10): a test emits, applies and asks providers there and
 *   sees the plugin's handlers, guarded and gone after `unmount`; default its own
 */

/**
 * @typedef {Object} Mounted
 * @property {Readonly<Record<string, any>>} ctx  what `activate` got
 * @property {unknown} activated  what `activate` returned (awaited); the loader itself drops it
 * @property {import("./client.js").Registries} registry  every registry, the plugin's entries in them
 * @property {(message: Record<string, any>) => void} emit  delivers a server message to the page,
 *   as the sync would
 * @property {Record<string, any>[]} messages  the server messages of the sync, emitted ones too
 * @property {import("./sync.js").MemorySync} sync
 * @property {import("../../server/taflor_server/static/table/js/types.js").ClientHost} host
 * @property {import("./perf.js").PerfProbe} probe
 * @property {"active" | "failed" | "skipped" | "stopped" | "pending"} state
 * @property {string | null} reason  why it is not active
 * @property {[string, string][]} notices  what the GM was told, `[message, level]`
 * @property {unknown[][]} logged  console lines, `["warn" | "error", ...args]`
 * @property {Record<string, any>[]} reports  the `plugin.error` messages the page sent
 * @property {any} loader  the `PluginLoader`
 * @property {() => Promise<void>} unmount  `deactivate`, then the rollback of everything it set up
 */

/**
 * The table and the objects of a sync, as far as `ctx.table` and `ctx.objects` read them from the
 * page's `ObjectStore`, without its elements: from the messages, those that came before included.
 * @param {import("./sync.js").MemorySync} sync
 */
function storeOf(sync) {
  const objects = new Map();
  const store = Object.assign(new Emitter(), {
    table: /** @type {any} */ (null),
    objects,
    confirmed: new Map(),
    interacting: new Set(),
    applyingState: false,
  });
  const upsert = (/** @type {any} */ data) => {
    const known = objects.get(data.id);
    if (known) known.data = data;
    else objects.set(data.id, { id: data.id, data });
    store.emit(known ? "changed" : "added", objects.get(data.id));
  };
  const remove = (/** @type {string} */ id) => {
    const object = objects.get(id);
    if (objects.delete(id)) store.emit("removed", object);
  };
  const take = (/** @type {any} */ message) => {
    if (message.type === "state") {
      store.table = message.table;
      store.applyingState = true;
      const ids = new Set((message.objects ?? []).map((/** @type {any} */ data) => data.id));
      for (const id of [...objects.keys()]) if (!ids.has(id)) remove(id);
      for (const data of message.objects ?? []) upsert(data);
      store.emit("state", message.table);
      store.applyingState = false;
    } else if (message.type === "table.updated") {
      store.table = message.table;
      store.emit("table", message.table);
    } else if (message.type === "object.upserted") upsert(message.object);
    else if (message.type === "object.deleted") remove(message.id);
  };
  for (const message of sync.messages ?? []) take(message);
  sync.on("message", take);
  return /** @type {any} */ (store);
}

/**
 * Start one plugin as the page's loader does (SPEC §7.4): the manifest checked (§7.15), its
 * Performance switches, labels and data files registered, then `activate(ctx)` with a real
 * context (§7.5) over a fake host, an in-memory sync and its own registries. Throws when the
 * plugin fails to start, with what the loader logged (unless `allowFailure`).
 * @param {Record<string, any>} manifest  its `table-plugin.json`
 * @param {MountOptions} [options]
 * @returns {Promise<Mounted>}
 */
export async function mountPlugin(manifest, options = {}) {
  const dir = options.dir === undefined ? null : resolve(options.dir instanceof URL ? fileURLToPath(options.dir) : options.dir);
  assertValidManifest(manifest, dir ? { dir } : {});
  const id = manifest.id;
  const host = options.host ?? fakeHost();
  const me = host.identity.me;
  const role = me.role === "denied" ? "viewer" : me.role;
  // The manifest's messages, its payloads checked against their schemas in `dir` (`ctx.messages`).
  const sync = options.sync ?? memorySync({ role: /** @type {any} */ (role), userId: me.userId ?? 1, messages: declaredMessages(manifest, { dir }) });
  const access = new Access({ role, me: { user_id: me.userId, is_gm: me.role === "gm" } });
  const registries = options.registries ?? coreRegistries();
  const probe = options.probe ?? perfProbe();
  const base = dir ? `${pathToFileURL(dir).href}/` : `testkit:/${id}/`;
  let plugin = options.plugin ?? null;
  if (!plugin && options.bundle) {
    if (!dir) throw new Error(`${id}: mountPlugin's bundle needs the plugin's folder (dir)`);
    const bundled = options.bundle === true ? join(dir, "_bundle") : resolve(options.bundle instanceof URL ? fileURLToPath(options.bundle) : options.bundle);
    const { entry } = readBundle(dir, id, bundled);
    plugin = (await import(pathToFileURL(join(bundled, entry)).href)).default;
  }
  if (!plugin && dir && typeof manifest.entry === "string") plugin = (await import(new URL(manifest.entry, base).href)).default;
  // The plugin as the loader gets it, with what `activate` returns kept: its own methods are called
  // on it, so `this` and private fields stay the plugin's.
  /** @type {unknown} */
  let activated;
  const started = plugin;
  // A plugin without an `activate` reaches the loader as it is, which refuses it in its own words.
  const recording = typeof started?.activate !== "function" ? started : {
    activate: async (/** @type {any} */ ctx) => (activated = await started.activate(ctx)),
    ...(typeof started.deactivate === "function" ? { deactivate: () => started.deactivate?.() } : {}),
  };
  /** @type {[string, string][]} */
  const notices = [];
  /** @type {unknown[][]} */
  const logged = [];
  /** @type {Record<string, any>[]} */
  const reports = [];
  const values = new Map();
  /** @type {any} the page config's lock entry, with its manifest */
  const entry = {
    id,
    version: manifest.version,
    url: plugin ? `${base}${manifest.entry ?? "index.js"}` : null,
    integrity: null,
    settings: { ...(options.settings ?? {}) },
    asset_version: manifest.version,
    manifest,
  };
  const store = storeOf(sync);
  const loader = new PluginLoader([entry], {
    registries,
    host,
    access,
    frame: probe.scheduler,
    notify: (/** @type {string} */ message, /** @type {string} */ level = "info") => notices.push([message, level]),
    console: {
      warn: (/** @type {unknown[]} */ ...args) => logged.push(["warn", ...args]),
      error: (/** @type {unknown[]} */ ...args) => logged.push(["error", ...args]),
    },
    reporter: new ErrorReporter({ send: (message) => (reports.push(message), true) }),
    messages: pluginMessages(sync),
    table: pluginTable({ store, sync, access }),
    objects: pluginObjects({ store, sync, access }),
    importModule: async () => ({ default: recording }),
    base: () => base,
    isBundled: () => options.bundled === true,
    // The plugin's files (labels, data) from its folder.
    fetchJson: async (/** @type {string} */ url) => {
      if (!dir) throw new Error(`${id}: ${url} needs the plugin's folder (mountPlugin's dir)`);
      const path = fileURLToPath(url.split("?")[0]);
      if (!isAbsolute(path) || !path.startsWith(join(dir, "/"))) throw new Error(`${id}: ${url} is not a file of the plugin`);
      return JSON.parse(readFileSync(path, "utf8"));
    },
    timeoutMs: options.timeoutMs,
    ...(options.mounts ? { mounts: options.mounts } : {}),
    ...(options.tools ? { tools: options.tools } : {}),
    ...(options.hooks ? { hooks: options.hooks } : {}),
    sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    localStorage: /** @type {any} */ ({
      getItem: (/** @type {string} */ key) => (values.has(key) ? values.get(key) : null),
      setItem: (/** @type {string} */ key, /** @type {string} */ value) => values.set(key, String(value)),
      removeItem: (/** @type {string} */ key) => values.delete(key),
    }),
    document: null,
    window: null,
    search: "",
  });
  await loader.load();
  const run = loader.runs.get(id);
  if (run.state !== "active" && !options.allowFailure) {
    const errors = logged.filter(([level]) => level === "error").map((line) => line.slice(1).map(String).join(" "));
    throw new Error(`${id} did not start (${run.state}${run.reason ? `: ${run.reason}` : ""})${errors.length ? `:\n  ${errors.join("\n  ")}` : ""}`);
  }
  return {
    ctx: run.handle?.ctx ?? null,
    get activated() {
      return activated;
    },
    registry: registries,
    emit: (message) => sync.emit("message", /** @type {any} */ (message)),
    messages: sync.messages,
    sync,
    host,
    probe,
    get state() {
      return run.state;
    },
    get reason() {
      return run.reason ?? null;
    },
    notices,
    logged,
    reports,
    loader,
    // The loader's own stop: `deactivate` within the time limit, then the rollback (the context
    // revoked, `run.handle` cleared, its registrations and styles gone). A `deactivate` that
    // throws or runs out of time is reported as on the page, and fails the test here.
    async unmount() {
      if (run.state !== "active") return;
      const before = reports.length;
      await loader.stop(id, "unmount");
      const failed = reports.slice(before).find((report) => report.where === "deactivate");
      if (failed) throw new Error(`${id}: deactivate failed: ${failed.message}`);
    },
  };
}
