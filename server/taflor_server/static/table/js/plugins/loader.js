// @ts-check
import { t as coreT } from "../i18n.js";
import { createContext, hostCopy, pluginFileUrl } from "./context.js";
import { declaredNames, persistedId, RegistryError, RESERVED_PLUGIN_IDS, SHORT_NAME_RE } from "./registry.js";

/**
 * The plugin loader of a table page (SPEC §7.4): it starts the plugins of the game's lock, in lock
 * order, before the table starts (`Table.start()` waits for it).
 *
 * 1. Safe mode: `?safe` (GM only) loads the bundled base plugins alone, `?safe=all` none. For
 *    anyone else the flag is ignored, with a line in the console. In S4 every plugin is bundled,
 *    so `?safe` changes nothing yet.
 * 2. Crash loop: `sessionStorage["table.activating"]` names the plugins being imported or
 *    activated, comma-separated. If the key is still set when the page loads, the page stopped
 *    while they started: they are skipped on this load, with a notice that a reload starts them
 *    again (the key is cleared). A page that is left normally (`pagehide`: a reload, a link)
 *    clears it, so only a page that hung or crashed leaves it behind. The key is right at every
 *    task boundary, not after every statement: when an activation ends, the key names the plugin
 *    until the loader's next write, which comes before the next task (`_activate`).
 * 3. Data first: every plugin gets its `ctx`; the loader registers its Performance switches, its
 *    stylesheets, its labels and the data files of its `contributes` (`{data: "file.json"}`, an
 *    object of short name → def; when the manifest lists `names` too, only those). A def's file fields
 *    (`ASSET_FIELDS`, e.g. a cloth pattern's `tile`) are paths inside the plugin; they are
 *    registered as the file's URL with the asset version (`ctx.plugin.assetUrl`). The files are
 *    fetched in parallel, registered in lock order.
 * 4. Code: the entries of all plugins whose requirements can still run are imported at once,
 *    alongside step 3 (their module graphs load in parallel; the server preloads them,
 *    `table_plugin_preloads`). Then one plugin after the other, in lock order, waits for its
 *    import and runs `activate(ctx)`. The import and `activate` have `timeoutMs` (5 s) each, both
 *    from the plugin's turn: the import's head start is extra time, never less than before. A
 *    plugin that never gets to activate (its data or a requirement failed) may still have had its
 *    module evaluated.
 * 5. A plugin that fails in 3 or 4 is rolled back (`ctx` revoked: its dispose callbacks, its
 *    registrations, frame callbacks and listeners, its stylesheets) and the plugins that require
 *    it are skipped, rolled back as well; the GM gets a notice naming both.
 * 6. Every call into plugin code goes through `guard()`: an error is caught, logged, reported to
 *    the server (`plugin.error`, folded and rate-limited by `ErrorReporter`, queued until the
 *    socket is open) and counted. Past the error budget (20 errors in 60 s) the plugin is stopped
 *    for this page load (`deactivate`, then the same rollback) with its dependents; the GM is told.
 *
 * Only a GM gets notices; everyone else finds the same in the console.
 */

/** @typedef {import("../types.js").PluginLockEntry} PluginLockEntry */
/** @typedef {import("../types.js").ClientHost} ClientHost */
/** @typedef {import("./context.js").ContextServices} ContextServices */
/** @typedef {import("./context.js").PluginContextHandle} PluginContextHandle */

/** How long `activate` may take (SPEC §7.4 step 3). */
export const ACTIVATE_TIMEOUT_MS = 5000;

/** The error budget per plugin (SPEC §7.4 step 6). */
export const ERROR_BUDGET = Object.freeze({ errors: 20, windowMs: 60_000 });

/** The session key of the crash-loop detection (SPEC §7.4 step 7). */
export const ACTIVATING_KEY = "table.activating";

/**
 * The plugin kinds that run no code (§7.2, §10.4: content T0, skin T1): data, CSS and fonts.
 * @type {ReadonlySet<string | undefined>}  asked with a manifest's kind, which may be missing
 */
export const CODELESS_KINDS = Object.freeze(new Set(["content", "skin"]));

/** `plugin.error` reports per window, as the server takes them (`PLUGIN_ERROR_LIMIT`). */
export const REPORT_LIMIT = Object.freeze({ reports: 10, windowMs: 60_000 });

/** The server cuts a report's message to this length. */
const MAX_MESSAGE = 500;

/**
 * The fields of a content plugin's data defs that name one of its files, per registry (§7.6): the
 * loader turns them into the file's URL with the asset version.
 * @type {Readonly<Record<string, readonly string[]>>}
 */
export const ASSET_FIELDS = Object.freeze({ clothPatterns: Object.freeze(["tile"]), skins: Object.freeze(["stylesheet"]) });

/** @typedef {"activate" | "deactivate" | "render" | "frame" | "menu" | "tool" | "message" | "hook" | "attach" | "offline" | "dragHandle"} GuardPlace */

/**
 * @typedef {Object} PluginErrorReport  the `plugin.error` message without its `type`
 * @property {string} plugin
 * @property {string} version
 * @property {GuardPlace} where
 * @property {string} message
 * @property {number} [count]
 */

/**
 * `plugin.error` reports on their way to the server: identical reports are folded into one with
 * a `count`, at most `limit.reports` go out per `limit.windowMs`, and what can't go out yet
 * (socket not open, window full) waits for the next `flush()`.
 */
export class ErrorReporter {
  /**
   * @param {{send?: (message: Record<string, any>) => boolean, now?: () => number,
   *   setTimeout?: (run: () => void, ms: number) => unknown, limit?: {reports: number, windowMs: number}}} [options]
   *   `send` returns whether the message went out (false while the socket is closed)
   */
  constructor({ send = () => false, now = () => Date.now(), setTimeout: later = (run, ms) => globalThis.setTimeout(run, ms), limit = REPORT_LIMIT } = {}) {
    this.send = send;
    this._now = now;
    this._later = later;
    this._limit = limit;
    /** @type {Map<string, PluginErrorReport & {count: number}>} */
    this.pending = new Map();
    /** @type {number[]} */
    this._sent = [];
    this._timer = false;
  }

  /** @param {PluginErrorReport} report */
  add(report) {
    const message = report.message.slice(0, MAX_MESSAGE);
    const key = JSON.stringify([report.plugin, report.version, report.where, message]);
    const known = this.pending.get(key);
    if (known) known.count += report.count ?? 1;
    else this.pending.set(key, { ...report, message, count: report.count ?? 1 });
    this.flush();
  }

  /** Send what may go out now; call it when the socket opens. */
  flush() {
    const now = this._now();
    this._sent = this._sent.filter((time) => now - time < this._limit.windowMs);
    for (const [key, report] of this.pending) {
      if (this._sent.length >= this._limit.reports) {
        this._wait(this._sent[0] + this._limit.windowMs - now);
        return;
      }
      const { count, ...rest } = report;
      if (!this.send({ type: "plugin.error", ...rest, ...(count > 1 ? { count } : {}) })) return;
      this.pending.delete(key);
      this._sent.push(now);
    }
  }

  /** @param {number} ms */
  _wait(ms) {
    if (this._timer) return;
    this._timer = true;
    this._later(() => {
      this._timer = false;
      this.flush();
    }, Math.max(ms, 0));
  }
}

/**
 * The safe mode a page's query asks for, honoured for a GM only (SPEC §7.4 step 7).
 * @param {string} search  `location.search`
 * @param {boolean} isGm
 * @param {Pick<Console, "warn">} [out]
 * @returns {"base" | "all" | null}
 */
export function safeMode(search, isGm, out = console) {
  const params = new URLSearchParams(search);
  if (!params.has("safe")) return null;
  if (!isGm) {
    out.warn("[table] ?safe is for the GM; the plugins load as usual");
    return null;
  }
  return params.get("safe") === "all" ? "all" : "base";
}

/**
 * Whether a lock entry is a bundled plugin (the core's labels, the core-only kind hooks). Only the
 * server decides it, never the plugin's manifest: the game's lock gives an installed plugin's
 * entry its `scope` ("instance" or "game", SPEC §10.5) and a bundled one's none.
 * @param {PluginLockEntry} entry
 */
export function isBundledEntry(entry) {
  return entry.scope === undefined || entry.scope === null;
}

/**
 * @typedef {Object} LoaderServices  the context services, plus what the loader itself needs
 * @property {(url: string) => Promise<any>} [importModule]
 * @property {(id: string) => string} [base]  the URL of a bundled plugin's folder, ending in "/"
 *   (an installed plugin's entry names its own, `base`)
 * @property {(entry: PluginLockEntry) => boolean} [isBundled]  from the server's list (the lock)
 * @property {number} [timeoutMs]
 * @property {{errors: number, windowMs: number}} [budget]
 * @property {Pick<Storage, "getItem" | "setItem" | "removeItem"> | null} [sessionStorage]
 * @property {string} [search]  `location.search`
 * @property {ErrorReporter} [reporter]
 * @property {Document | null} [document]  for the stylesheets
 * @property {() => number} [now]
 * @property {(run: () => void, ms: number) => unknown} [setTimeout]
 * @property {(handle: any) => void} [clearTimeout]
 */

/**
 * @typedef {Object} PluginRun  one plugin of the lock, as far as the loader got with it
 * @property {PluginLockEntry} entry
 * @property {"pending" | "active" | "failed" | "skipped" | "stopped"} state
 * @property {PluginContextHandle | null} handle
 * @property {any} module  the entry's default export
 * @property {Element[]} styles
 * @property {number[]} errors  times of the errors in the budget's window
 * @property {string | null} [reason]  why it is not active
 * @property {Promise<{module: any} | {error: unknown}>} [imported]  its entry's import, started
 *   early (settles, never rejects)
 */

export class PluginLoader {
  /**
   * @param {PluginLockEntry[]} entries  the page config's `plugins`, in lock order
   * @param {ContextServices & LoaderServices} services
   */
  constructor(entries, services) {
    this.services = services;
    this.out = services.console ?? console;
    this.timeoutMs = services.timeoutMs ?? ACTIVATE_TIMEOUT_MS;
    this.budget = services.budget ?? ERROR_BUDGET;
    this.reporter = services.reporter ?? new ErrorReporter();
    this._now = services.now ?? (() => Date.now());
    this._later = services.setTimeout ?? ((run, ms) => globalThis.setTimeout(run, ms));
    this._clear = services.clearTimeout ?? ((handle) => globalThis.clearTimeout(handle));
    this._import = services.importModule ?? ((url) => import(url));
    // A bundled plugin's folder, table/plugins/<id>/, next to the core's table/js/ (D1). An
    // installed plugin's entry names its folder (`base`, /plugins/<id>/<version>/, SPEC §10.8).
    this._base = services.base ?? ((id) => new URL(`../../plugins/${id}/`, import.meta.url).href);
    this._isBundled = services.isBundled ?? isBundledEntry;
    this._session = services.sessionStorage === undefined ? safeSessionStorage() : services.sessionStorage;
    this._document = services.document === undefined ? (typeof document === "undefined" ? null : document) : services.document;
    /** @type {EventTarget | null} for `pagehide` */
    this._window = services.window === undefined ? (typeof window === "undefined" ? null : window) : services.window;
    /** The plugins whose entry is being imported, for the crash-loop key. */
    /** @type {Set<string>} */
    this._importing = new Set();
    /** @type {string | null} the plugin being activated */
    this._activating = null;
    /** @type {string | null} the plugin whose turn waits for its import: its import's end writes no key */
    this._turn = null;
    /** @type {string | null | undefined} the key as last written (null: none), undefined while unknown */
    this._mark = undefined;
    /** @type {Map<string, PluginRun>} */
    this.runs = new Map();
    /** @type {Map<string, string>} each plugin's folder URL (`base`), made once */
    this._bases = new Map();
    /** @type {Readonly<Record<string, any>> | null} `ctx.host` of every context it creates (`hostCopy`) */
    this._hostCopy = null;
    for (const entry of entries) {
      if (this.runs.has(entry.id)) continue;
      /** @type {PluginRun} */
      const run = { entry, state: "pending", handle: null, module: null, styles: [], errors: [] };
      this.runs.set(entry.id, run);
      // A plugin with the core's id would register as the core, and its rollback would drop the
      // core's entries: it never gets a ctx.
      if (RESERVED_PLUGIN_IDS.has(entry.id)) {
        this._set(run, "failed", "reserved");
        this.out.error(`[table] the plugin id ${entry.id} is reserved for the core; not loaded`);
        this._tell(coreT("plugin.failed", { plugin: entry.id }));
      } else if (CODELESS_KINDS.has(entry.manifest?.kind) && (entry.url || entry.manifest?.entry)) {
        // A content or skin plugin runs no code (§7.2, §10.4; the manifest schema refuses its
        // `entry` too): one that names an entry is refused whole, never imported.
        this._set(run, "failed", "codeless");
        this.out.error(`[table] ${entry.id} is a ${entry.manifest?.kind} plugin, which runs no code, but names an entry; not loaded`);
        this._tell(coreT("plugin.failed", { plugin: entry.id }));
      }
    }
  }

  /** The ids of the running plugins, in lock order. */
  get active() {
    return [...this.runs.values()].filter((run) => run.state === "active").map((run) => run.entry.id);
  }

  /**
   * Start the plugins. Never rejects: what fails is rolled back and told.
   * @returns {Promise<PluginLoader>}
   */
  async load() {
    // Filters of equal priority run in lock order (§7.10.1).
    this.services.hooks?.setLockOrder([...this.runs.keys()]);
    const mode = safeMode(this.services.search ?? "", this.services.access.isGm, this.out);
    for (const run of this.runs.values()) {
      if (run.state !== "pending") continue;
      if (mode === "all" || (mode === "base" && !this._isBundled(run.entry))) this._set(run, "skipped", "safe");
    }
    if (mode) this.out.warn(`[table] safe mode (${mode}): ${this._ids("skipped").join(", ") || "no plugin"} left out`);
    this._skipCrashed();
    // Leaving the page normally (a reload, a link) is no crash: the next load starts every plugin.
    const left = () => {
      this._importing.clear();
      this._activating = null;
      this._writeMark(true);
    };
    this._window?.addEventListener("pagehide", left);
    try {
      await this._start();
    } finally {
      this._window?.removeEventListener("pagehide", left);
      // An import still pending now belongs to a plugin that failed or was skipped (one that
      // timed out may never settle): it no longer names a plugin that is starting.
      this._importing.clear();
      this._writeMark();
    }
    return this;
  }

  /** The data and code steps of `load()`. */
  async _start() {
    const waiting = [...this.runs.values()].filter((run) => run.state === "pending");
    // The code loads while the data does: every entry whose requirements can still run.
    for (const run of waiting) {
      if (run.entry.url && !this._missingRequirement(run)) this._startImport(run);
    }
    // One write names them all: no plugin code runs before this loop has started every import.
    this._writeMark();
    const assets = await Promise.all(waiting.map((run) => this._fetchAssets(run).catch((error) => ({ error }))));
    const byRun = new Map(waiting.map((run, index) => [run, assets[index]]));
    for (const run of waiting) {
      if (run.state !== "pending") continue;
      if (this._skipForRequires(run)) continue;
      try {
        const loaded = byRun.get(run);
        if (loaded && "error" in loaded) throw loaded.error;
        this._prepare(run, /** @type {Assets} */ (loaded));
      } catch (error) {
        await this._fail(run, "activate", error);
      }
    }
    // The stylesheets of the plugins whose data is in, in lock order, in one insertion.
    const links = waiting.flatMap((run) => (run.state === "pending" ? run.styles : []));
    if (links.length) this._document?.head.append(...links);

    for (const run of this.runs.values()) {
      if (run.state !== "pending") continue;
      if (this._skipForRequires(run)) continue;
      if (!run.entry.url) {
        run.state = "active";
        continue;
      }
      try {
        await this._activate(run);
        run.state = "active";
      } catch (error) {
        await this._fail(run, "activate", error);
      }
    }
  }

  /**
   * Wrap a call into plugin code (SPEC §7.4 step 6): it runs only while the plugin is active, an
   * error (thrown or rejected) is caught, counted and reported, and the call returns undefined.
   * @template {(...args: any[]) => any} F
   * @param {string} id
   * @param {GuardPlace} where
   * @param {F} fn
   * @returns {F}
   */
  guard(id, where, fn) {
    const loader = this;
    // The runs are fixed when the loader is made: the plugin's is looked up once.
    const run = this.runs.get(id);
    return /** @type {F} */ (
      /** @this {any} */
      function guarded(...args) {
        if (!run || (run.state !== "active" && run.state !== "pending")) return undefined;
        try {
          const result = fn.apply(this, args);
          if (result && typeof result.then === "function") {
            return result.then(undefined, (/** @type {unknown} */ error) => {
              loader.fault(id, where, error);
              return undefined;
            });
          }
          return result;
        } catch (error) {
          loader.fault(id, where, error);
          return undefined;
        }
      }
    );
  }

  /**
   * Wrap a teardown in plugin code (what a kind's `attach` returned): unlike `guard`, it runs
   * whatever the plugin's state, since the rollback of a stopped or failed plugin calls it. An
   * error (thrown or rejected) is caught and reported (`fault`) and the call returns undefined.
   * @template {(...args: any[]) => any} F
   * @param {string} id
   * @param {GuardPlace} where
   * @param {F} fn
   * @returns {F}
   */
  teardown(id, where, fn) {
    const loader = this;
    return /** @type {F} */ (
      /** @this {any} */
      function tornDown(...args) {
        try {
          const result = fn.apply(this, args);
          if (result && typeof result.then === "function") {
            return result.then(undefined, (/** @type {unknown} */ error) => {
              loader.fault(id, where, error);
              return undefined;
            });
          }
          return result;
        } catch (error) {
          loader.fault(id, where, error);
          return undefined;
        }
      }
    );
  }

  /**
   * An error of plugin `id`'s code: logged, reported and counted against its budget.
   * @param {string} id
   * @param {GuardPlace} where
   * @param {unknown} error
   */
  fault(id, where, error) {
    const run = this.runs.get(id);
    if (!run) return;
    this.out.error(`[plugin ${id}] ${where} failed`, error);
    this._report(run, where, error);
    if (run.state !== "active") return;
    const now = this._now();
    run.errors = [...run.errors.filter((time) => now - time < this.budget.windowMs), now];
    if (run.errors.length >= this.budget.errors) void this.stop(id, "budget");
  }

  /**
   * Stop a running plugin for this page load (`deactivate`, then the rollback) with the plugins
   * that require it.
   * @param {string} id
   * @param {"budget" | "requires" | "unmount"} [reason]  ("unmount": the testkit's `mountPlugin`)
   */
  async stop(id, reason = "budget") {
    const run = this.runs.get(id);
    if (!run || run.state !== "active") return;
    this._set(run, "stopped", reason);
    if (reason === "budget") this._tell(coreT("plugin.stopped", { plugin: id }));
    for (const other of this.runs.values()) {
      if (other.state === "active" && requires(other.entry).includes(id)) {
        this._tell(coreT("plugin.skipped", { plugin: other.entry.id, required: id }));
        await this.stop(other.entry.id, "requires");
      }
    }
    const deactivate = run.module?.deactivate;
    if (typeof deactivate === "function") {
      try {
        await this._inTime(Promise.resolve().then(() => deactivate.call(run.module)), `${id}: deactivate`);
      } catch (error) {
        this.out.error(`[plugin ${id}] deactivate failed`, error);
        this._report(run, "deactivate", error);
      }
    }
    await this._rollback(run);
  }

  // -- steps ------------------------------------------------------------------

  /** Skip the plugin the page stopped at last time (the key is still set), once. */
  _skipCrashed() {
    let marked = null;
    try {
      marked = this._session?.getItem(ACTIVATING_KEY) ?? null;
      if (marked) this._session?.removeItem(ACTIVATING_KEY);
      this._mark = null;
    } catch {
      return;
    }
    for (const id of marked ? marked.split(",") : []) {
      const run = this.runs.get(id);
      if (!run || run.state !== "pending") continue;
      this._set(run, "skipped", "crashed");
      this._tell(coreT("plugin.crashed", { plugin: run.entry.id }));
    }
  }

  /**
   * Skip a plugin whose requirement is not running, with a notice naming both.
   * @param {PluginRun} run
   * @returns {boolean}  skipped
   */
  _skipForRequires(run) {
    const missing = this._missingRequirement(run);
    if (!missing) return false;
    this._set(run, "skipped", "requires");
    this._tell(coreT("plugin.skipped", { plugin: run.entry.id, required: missing }));
    void this._rollback(run);
    return true;
  }

  /**
   * A requirement of the plugin that is not running and won't be, or undefined.
   * @param {PluginRun} run
   * @returns {string | undefined}
   */
  _missingRequirement(run) {
    return requires(run.entry).find((id) => {
      const other = this.runs.get(id);
      return !other || (other.state !== "pending" && other.state !== "active");
    });
  }

  /**
   * Start importing the plugin's entry, named in the crash-loop key while it loads. The promise
   * settles with the module or the error and never rejects: a failed import fails its plugin when
   * its turn comes (`_activate`, which also gives it its time limit), not the others.
   *
   * The key is written by the caller before any plugin code can run (`_start` once for all
   * imports, `_activate`), and when the import ends, unless the plugin's turn waits for it: then
   * `_activate` writes the key in the same run of promise callbacks, before any task.
   * @param {PluginRun} run
   * @returns {Promise<{module: any} | {error: unknown}>}
   */
  _startImport(run) {
    if (run.imported) return run.imported;
    const { id, url } = run.entry;
    this._importing.add(id);
    run.imported = Promise.resolve()
      .then(() => this._import(/** @type {string} */ (url)))
      .then((module) => ({ module }), (error) => ({ error }))
      .then((result) => {
        this._importing.delete(id);
        if (this._turn !== id) this._writeMark();
        return result;
      });
    return run.imported;
  }

  /**
   * The plugin's files the data step needs: its labels (the page's language, else English) and
   * the data files of its `contributes`.
   * @param {PluginRun} run
   * @returns {Promise<Assets>}
   */
  async _fetchAssets(run) {
    const manifest = run.entry.manifest;
    /** @type {Assets} */
    const assets = { labels: null, data: {} };
    if (!manifest) return assets;
    const getJson = this.services.fetchJson ?? ((/** @type {string} */ url) => fetch(url).then((response) => {
      if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
      return response.json();
    }));
    const lang = this.services.host.i18n?.lang ?? "en";
    const labelsPath = manifest.labels?.[lang] ?? manifest.labels?.en;
    const jobs = [];
    if (labelsPath) jobs.push(getJson(this._url(run, labelsPath)).then((labels) => (assets.labels = labels)));
    for (const [registry, contribution] of Object.entries(manifest.contributes ?? {})) {
      const path = contribution && typeof contribution === "object" && !Array.isArray(contribution) ? contribution.data : undefined;
      if (typeof path === "string" && registry !== "objectKinds") {
        jobs.push(getJson(this._url(run, path)).then((data) => (assets.data[registry] = data)));
      }
    }
    await Promise.all(jobs);
    return assets;
  }

  /**
   * The data step: the plugin's `ctx`, its Performance switches, stylesheets and data files.
   * @param {PluginRun} run
   * @param {Assets} assets
   */
  _prepare(run, assets) {
    const { entry } = run;
    const id = entry.id;
    const bundled = this._isBundled(entry);
    // The page's services, read through the prototype (a copy of them per plugin costs more), and
    // the plugin's own. Every context of this load shares one frozen copy of the host: no plugin
    // code runs before the last of them is made.
    /** @type {ContextServices & import("./context.js").ContextOptions} */
    const services = Object.create(this.services);
    Object.assign(services, {
      guard: (/** @type {string} */ where, /** @type {Function} */ fn) => this.guard(id, /** @type {GuardPlace} */ (where), /** @type {any} */ (fn)),
      teardown: (/** @type {string} */ where, /** @type {Function} */ fn) => this.teardown(id, /** @type {GuardPlace} */ (where), /** @type {any} */ (fn)),
      labels: assets.labels && typeof assets.labels === "object" ? assets.labels : null,
      bundled,
      base: this._baseOf(entry),
      report: (/** @type {string} */ where, /** @type {unknown} */ error) => this._report(run, /** @type {GuardPlace} */ (where), error),
      hostCopy: (this._hostCopy ??= hostCopy(this.services.host)),
    });
    run.handle = createContext(entry, services);
    const manifest = entry.manifest;
    if (!manifest) return;
    const plugin = { id, bundled, contributes: manifest.contributes ?? {}, performance: (manifest.performance ?? []).map((item) => item.key) };
    if (manifest.performance?.length) {
      run.handle.track(this.services.registries.registerPerformance(plugin, /** @type {any} */ (manifest.performance)));
    }
    // The manifest's sheets (§7.14): document sheets in sandboxed frames from the frames route.
    const sheetKinds = this.services.registries.registry("sheetKinds");
    for (const def of manifestSheets(entry)) run.handle.track(sheetKinds.register(`${id}:${def.kind}`, def, id));
    for (const [name, data] of Object.entries(assets.data)) {
      const registry = this.services.registries.registry(name);
      // Markup and code come from a plugin's code only (§10.4): a data file can't fill this one.
      if (!registry.dataDefs) throw new RegistryError(`${id}: contributes.${name} can't come from a data file, only from the plugin's code`);
      if (!data || typeof data !== "object" || Array.isArray(data)) throw new RegistryError(`${id}: the data of contributes.${name} is not an object`);
      // A data file's names are its own, unless the manifest lists them (`names`): then they match.
      const contribution = /** @type {any} */ (plugin.contributes[name]);
      const declared = Array.isArray(contribution?.names) ? declaredNames(contribution, name) : null;
      const assetUrl = run.handle.ctx.plugin.assetUrl;
      for (const [short, def] of Object.entries(data)) {
        if (!SHORT_NAME_RE.test(short)) throw new RegistryError(`${id}: ${JSON.stringify(short)} is not a short name for ${name}`);
        if (declared && !declared.has(short)) throw new RegistryError(`${id}: ${short} is not declared in contributes.${name} of its manifest`);
        run.handle.track(registry.register(persistedId(plugin, name, short), withAssetUrls(def, ASSET_FIELDS[name] ?? [], assetUrl), id));
      }
    }
    // Inserted with the other plugins' after the data step (`_start`).
    for (const path of manifest.styles ?? []) {
      const link = this._document?.createElement("link");
      if (!link) break;
      link.rel = "stylesheet";
      link.href = this._url(run, path);
      link.dataset.plugin = id;
      run.styles.push(link);
    }
  }

  /**
   * The code step: `import()` the entry and `activate(ctx)` in time, with the crash-loop key set.
   * @param {PluginRun} run
   */
  async _activate(run) {
    const { entry } = run;
    // The import has the time limit too, from the plugin's turn as before the imports ran in
    // parallel: 20 imports sharing a slow link get no less time than one did alone. An entry whose
    // evaluation never ends (a top-level await) would keep the table from starting.
    const importing = this._startImport(run);
    this._turn = entry.id;
    /** @type {{module: any} | {error: unknown}} */
    let imported;
    try {
      // An import still loading may take tasks, in which other entries are evaluated: the key
      // names what is starting now (the previous plugin's activation is over).
      if (this._importing.has(entry.id)) this._writeMark();
      imported = await this._inTime(importing, `${entry.id}: import`);
    } finally {
      this._turn = null;
    }
    if ("error" in imported) {
      this._writeMark();
      throw imported.error;
    }
    this._activating = entry.id;
    this._writeMark();
    try {
      const plugin = imported.module?.default;
      if (!plugin || typeof plugin.activate !== "function") {
        throw new TypeError(`${entry.id}: its entry exports no default {activate}`);
      }
      run.module = plugin;
      const handle = /** @type {PluginContextHandle} */ (run.handle);
      await this._inTime(Promise.resolve().then(() => plugin.activate(handle.ctx)), `${entry.id}: activate`);
    } finally {
      // The key keeps its name until the next write: the next plugin's turn (before it waits for
      // a task), a failure (`_fail`) or the end of `load()`. Until then only promise callbacks
      // run. Most are this plugin's or the loader's, but one that another plugin queued earlier
      // may run among them too: a page that hangs there is blamed on this plugin. Writing here
      // would not close that window (such a callback can run before this line as well, while the
      // key names this plugin), and it would cost one more synchronous write per plugin.
      this._activating = null;
    }
  }

  /**
   * Roll a plugin back after it failed, skip the plugins that require it.
   * @param {PluginRun} run
   * @param {GuardPlace} where
   * @param {unknown} error
   */
  async _fail(run, where, error) {
    const id = run.entry.id;
    this._set(run, "failed", "error");
    // Its rollback may take tasks: the key no longer names it as activating.
    this._writeMark();
    this.out.error(`[plugin ${id}] ${where} failed`, error);
    this._report(run, where, error);
    this._tell(coreT("plugin.failed", { plugin: id }));
    await this._rollback(run);
  }

  /** @param {PluginRun} run */
  async _rollback(run) {
    const handle = run.handle;
    run.handle = null;
    if (handle) await handle.revoke();
    else if (!RESERVED_PLUGIN_IDS.has(run.entry.id)) this.services.registries.dropOwner(run.entry.id);
    for (const link of run.styles.splice(0)) link.remove();
  }

  // -- helpers ----------------------------------------------------------------

  /**
   * @param {Promise<unknown>} promise
   * @param {string} what
   */
  _inTime(promise, what) {
    /** @type {unknown} */
    let timer;
    const timeout = new Promise((_resolve, reject) => {
      timer = this._later(() => reject(new Error(`${what} took longer than ${this.timeoutMs} ms`)), this.timeoutMs);
    });
    return Promise.race([promise, timeout]).finally(() => this._clear(timer));
  }

  /**
   * The crash-loop key: the plugin being activated and those being imported, or nothing. It is
   * written only when it changes (a synchronous storage write each time).
   * @param {boolean} [force]  write it even if it seems unchanged (leaving the page)
   */
  _writeMark(force = false) {
    const ids = [...new Set([this._activating, ...this._importing].filter((id) => id !== null))];
    const mark = ids.length ? ids.join(",") : null;
    if (mark === this._mark && !force) return;
    try {
      if (mark) this._session?.setItem(ACTIVATING_KEY, mark);
      else this._session?.removeItem(ACTIVATING_KEY);
      this._mark = mark;
    } catch {
      // No session storage (private mode): no crash-loop detection.
    }
  }

  /**
   * @param {PluginRun} run
   * @param {GuardPlace} where
   * @param {unknown} error
   */
  _report(run, where, error) {
    const message = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
    this.reporter.add({ plugin: run.entry.id, version: run.entry.version, where, message });
  }

  /**
   * A notice for the GM; everyone else gets it in the console.
   * @param {string} message
   */
  _tell(message) {
    if (this.services.access.isGm) this.services.notify(message, "error");
    else this.out.warn(`[table] ${message}`);
  }

  /**
   * @param {PluginRun} run
   * @param {PluginRun["state"]} state
   * @param {string} reason
   */
  _set(run, state, reason) {
    run.state = state;
    run.reason = reason;
  }

  /** @param {PluginRun["state"]} state */
  _ids(state) {
    return [...this.runs.values()].filter((run) => run.state === state).map((run) => run.entry.id);
  }

  /** @param {PluginLockEntry} entry */
  _baseOf(entry) {
    let base = this._bases.get(entry.id);
    if (base === undefined) {
      base = typeof entry.base === "string" && entry.base ? entry.base : this._base(entry.id);
      this._bases.set(entry.id, base);
    }
    return base;
  }

  /**
   * A file of the plugin, versioned like its entry: `?v=<asset version>`, the hash over the
   * plugin's files (SPEC §6.4). A path that leaves the plugin's folder fails the plugin
   * (`pluginFileUrl`).
   * @param {PluginRun} run
   * @param {string} path
   */
  _url(run, path) {
    return pluginFileUrl(run.entry.id, this._baseOf(run.entry), path, assetVersion(run.entry));
  }
}

/** @typedef {{labels: Record<string, string> | null, data: Record<string, unknown>}} Assets */

/**
 * A plugin sheet in the `sheetKinds` registry (SPEC §7.14): for documents of provider `docs` and
 * `kind` (their type), a page in a sandboxed frame. `url` has `{ref}` for the URL-encoded JSON of
 * the sheet's reference, `plugin` is whose `plugin-state` documents the frame may read too.
 * @typedef {{provider: string, kind: string, url: string, origins: string[], sandboxed: boolean,
 *   plugin: string | null}} SheetKindDef
 */

/**
 * The sheets of a lock entry's manifest as `sheetKinds` defs: below the plugin's folder on the
 * frames route (`frames_url`), none without one, and none of a plugin that is no system. A URL that isn't a plain path inside it is left
 * out, as the server refuses such a manifest.
 * @param {PluginLockEntry} entry
 * @returns {SheetKindDef[]}
 */
export function manifestSheets(entry) {
  const base = entry.frames_url;
  const sheets = entry.manifest?.sheets;
  // Documents open only in their system's sheets (§8.3): the server gives the game's system
  // plugin alone a frames URL, and a plugin of another kind registers none either way.
  if (entry.manifest?.kind !== "system" || typeof base !== "string" || !base.endsWith("/") || !Array.isArray(sheets)) return [];
  return sheets.flatMap((sheet) => {
    const url = typeof sheet?.url === "string" ? sheet.url.replace(/^\.\//, "") : "";
    const kind = typeof sheet?.kind === "string" ? sheet.kind : "";
    if (!SHORT_NAME_RE.test(kind) || !url || /^[a-z][a-z0-9+.-]*:|^\/|\\/i.test(url) || url.split(/[/?#]/).includes("..")) return [];
    const origins = Array.isArray(sheet.origins) ? sheet.origins.filter((origin) => typeof origin === "string") : [];
    return [{ provider: "docs", kind, url: base + url, origins, sandboxed: true, plugin: entry.id }];
  });
}

/**
 * The `?v` of a plugin's files: its asset version (a content hash), else its version.
 * @param {PluginLockEntry} entry
 */
export function assetVersion(entry) {
  return entry.asset_version || entry.version;
}

/**
 * The plugin ids a lock entry requires (not the server extensions).
 * @param {PluginLockEntry} entry
 * @returns {string[]}
 */
function requires(entry) {
  // The plugins it needs: a server extension it needs is the server's to check (the lock).
  return (entry.manifest?.requires ?? []).filter((item) => (item.type ?? "plugin") === "plugin").map((item) => item.id);
}

/** @returns {Pick<Storage, "getItem" | "setItem" | "removeItem"> | null} */
function safeSessionStorage() {
  try {
    return typeof sessionStorage === "undefined" ? null : sessionStorage;
  } catch {
    return null;
  }
}

/**
 * Start the page's plugins; null when there are none (the table starts at once, as before).
 * @param {PluginLockEntry[]} entries
 * @param {ContextServices & LoaderServices} services
 * @returns {Promise<PluginLoader> | null}
 */
export function loadPlugins(entries, services) {
  if (!entries.length) return null;
  return new PluginLoader(entries, services).load();
}

/**
 * `def` with its file fields as the plugin's asset URLs; a def that names no files as it is.
 * @param {unknown} def
 * @param {readonly string[]} fields
 * @param {(path: string) => string} assetUrl  throws for a path outside the plugin
 */
function withAssetUrls(def, fields, assetUrl) {
  if (!fields.length || !def || typeof def !== "object") return def;
  const resolved = /** @type {Record<string, unknown>} */ ({ ...def });
  for (const field of fields) {
    if (field in resolved) resolved[field] = assetUrl(/** @type {any} */ (resolved)[field]);
  }
  return resolved;
}
