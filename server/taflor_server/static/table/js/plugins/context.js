// @ts-check
import { effectEnabled, effectsReduced, EFFECTS_EVENT, onMotionReducedChange } from "../effectSettings.js";
import { t as coreT, setPluginLabels } from "../i18n.js";
import { ERROR, refusal } from "../errorCodes.js";
import { withKindSpec } from "../objects/kind.js";
import { Hooks } from "./hooks.js";
import { entryId } from "./ids.js";
import { Tools } from "../tools.js";
import { Mounts } from "./mounts.js";
import { MessageError } from "./messages.js";
import { OBJECT_EVENTS } from "./objects.js";
import { lazyRecord, persistedId } from "./registry.js";

/**
 * The `ctx` of one plugin (SPEC §7.5): a frozen object with the members the base plugins of rows
 * 1-6 need, `messages` (§6.6), `table` and `objects`. The rest of §7.5 (`selection`, `camera`,
 * the rest of `ui`, `sound`, `documents`) comes with the tasks that need it.
 *
 * It exposes no part of the core: no `Table`, `ObjectStore`, `Camera` or DOM node. What it hands
 * out are narrow views (`access`, `me`), the plugin's registry view (R-1, §7.11) and functions
 * that record what the plugin set up, so `revoke()` can take it all back: the loader revokes the
 * context of a plugin that failed or went over its error budget, after which every call that
 * would add something throws.
 */

/** @typedef {import("../types.js").PluginLockEntry} PluginEntry */
/** @typedef {import("../types.js").ClientHost} ClientHost */
/** @typedef {import("./registry.js").Registries} Registries */
/** @typedef {import("./frame.js").FrameScheduler} FrameScheduler */
/** @typedef {import("../access.js").Access} Access */

/**
 * The preferences plugins may read and write (`ctx.prefs`, per user): the keys of the core's
 * `UserPrefs` named after the base plugins (D19, `preferences.CORE_KEYS`), mapped to the fields
 * of the preferences API (`host.prefs`; the dice ones `host.prefs.dice`). Other keys have no
 * storage yet (M2): `get` gives undefined, `set` rejects.
 */
export const PREF_FIELDS = Object.freeze({
  "token-frames.frame": ["table", "token_frame"],
  "pings.style": ["table", "ping_style"],
  "core.color": ["table", "color"],
  "cursors.style": ["table", "cursor_style"],
  "trails.style": ["table", "trail_style"],
  "dice-skins.skin": ["dice", "skin"],
  "dice-effects.effects": ["dice", "effects"],
  "dice-effects.tint": ["dice", "effect_tint"],
});

/** The permission `ctx.objects` needs to write (`permissions.json`, §7.3). */
const OBJECTS_WRITE = "objects.write";

/** The prefix of a plugin's per-device keys in `localStorage` (`ctx.local`). */
export const LOCAL_PREFIX = "table.plugin.";

/**
 * @typedef {Object} ContextServices  what the page gives every context (tests pass fakes)
 * @property {Registries} registries
 * @property {ClientHost} host
 * @property {Access} access
 * @property {FrameScheduler} frame
 * @property {Hooks} [hooks]  the page's hooks (`ctx.hooks`, SPEC §7.10); without, a context of its own
 * @property {(message: string, level?: "info" | "error") => void} notify
 * @property {Storage | null} [localStorage]
 * @property {(url: string, init?: RequestInit) => Promise<any>} [fetchJson]
 * @property {(key: string, vars?: Record<string, unknown>) => string} [t]
 * @property {Pick<Console, "warn" | "error">} [console]
 * @property {EventTarget | null} [window]
 * @property {import("./mounts.js").Mounts} [mounts]  the chrome's mount points (`ctx.ui`, §7.9)
 * @property {Tools} [tools]  the table's tool chain (`ctx.tools`, §7.8)
 * @property {import("./messages.js").PluginMessages} [messages]  the page's namespaced messages
 *   (`ctx.messages`, §6.6); without, a plugin's `send` rejects and `on` hears nothing
 * @property {import("./objects.js").PluginObjects} [objects]  the page's objects (`ctx.objects`); without,
 *   there are none and writes reject
 * @property {import("./tableExt.js").PluginTable} [table]  the page's table (`ctx.table`); without,
 *   it stays unknown: `info` and `ext()` are null and `setExt` rejects
 */

/**
 * @typedef {Object} ContextOptions  what the loader knows of one plugin
 * @property {<F extends Function>(where: string, fn: F) => F} [guard]  wraps a callback into the
 *   plugin's code (the loader's guard, SPEC §7.4 step 6)
 * @property {<F extends Function>(where: string, fn: F) => F} [teardown]  wraps a teardown in the
 *   plugin's code: like `guard`, but it runs also while the plugin stops or fails (its rollback)
 * @property {Record<string, string> | null} [labels]  the plugin's labels in the page's language
 * @property {boolean} [bundled]  a bundled plugin (the core's labels, the core-only kind hooks);
 *   only the server's list says so (the lock), never the plugin's manifest
 * @property {string} [base]  the URL of the plugin's folder, ending in "/"
 * @property {(where: string, error: Error) => void} [report]  reports a problem of the plugin's
 *   that is no error of its code (a key conflict, D12) as `plugin.error`
 * @property {Readonly<ClientHost>} [hostCopy]  `ctx.host`: the host's frozen copy (`hostCopy()`),
 *   which the loader makes once for all the plugins it starts; without, the context makes its own
 */

/**
 * @typedef {Object} PluginContextHandle
 * @property {Readonly<Record<string, any>>} ctx  what `activate(ctx)` gets
 * @property {() => Promise<void>} revoke  runs the `dispose` callbacks (newest first), removes the
 *   registrations, frame callbacks and listeners it handed out; later calls through `ctx` throw
 * @property {(off: () => void) => () => void} track  records a registration the loader made for
 *   the plugin (its data, its Performance switches), so `revoke` removes it too
 */

/**
 * @param {PluginEntry} entry  the lock entry with its manifest
 * @param {ContextServices & ContextOptions} services
 * @returns {PluginContextHandle}
 */
export function createContext(entry, services) {
  const { registries, host, access, frame, notify } = services;
  const id = entry.id;
  const manifest = entry.manifest ?? { kind: "client" };
  const out = services.console ?? console;
  const guard = services.guard ?? ((_where, fn) => fn);
  const teardown = services.teardown ?? ((_where, fn) => fn);
  const labels = services.labels ?? null;
  const translate = services.t ?? coreT;
  const storage = services.localStorage === undefined ? safeLocalStorage() : services.localStorage;
  const win = services.window === undefined ? (typeof window === "undefined" ? null : window) : services.window;
  const bundled = services.bundled === true;
  const hooks = services.hooks ?? new Hooks();
  const plugin = {
    id,
    bundled,
    contributes: /** @type {Record<string, unknown>} */ (manifest.contributes ?? {}),
    performance: (manifest.performance ?? []).map((item) => item.key),
  };

  let revoked = false;
  /** @type {(() => void | Promise<void>)[]} */
  const disposers = [];
  /** @type {(() => void)[]} */
  const cleanups = [];
  const live = () => {
    if (revoked) throw new Error(`${id}: the plugin was stopped`);
  };
  /**
   * @param {() => void} off
   * @returns {() => void}  once
   */
  const tracked = (off) => {
    let done = false;
    const once = () => {
      if (done) return;
      done = true;
      off();
    };
    cleanups.push(once);
    return once;
  };
  // The plugin's own labels for the label keys of its registry defs (`labelFrom`), while it runs.
  if (labels) tracked(setPluginLabels(id, labels));

  const pluginHooks = hooks.forPlugin({ id });

  /**
   * The page's objects for a write, once the manifest asks for the permission (§7.3). It keeps a
   * plugin to what its admin was shown. It is no sandbox: a plugin's code runs in the page.
   */
  const writableObjects = () => {
    live();
    if (!manifest.permissions?.some((permission) => permission.name === OBJECTS_WRITE)) {
      throw new MessageError(`${id} may not write objects: its manifest's "permissions" lacks "${OBJECTS_WRITE}"`, ERROR.roleDenied);
    }
    if (!services.objects) throw new MessageError("this page has no table", null);
    return services.objects;
  };
  /**
   * The full id of a kind the plugin names: its own kinds by their short names, before a core
   * kind of the same name.
   * @param {string} kind
   */
  const kindNamed = (kind) => (Object.hasOwn(/** @type {object} */ (plugin.contributes.objectKinds ?? {}), kind) ? persistedId(plugin, "objectKinds", kind) : kind);

  /**
   * A kind as registered (§7.7): its manifest half merged in (`withKindSpec`), its context menu
   * (`KindDef.menu`) through the guard like `ui.contextMenu`'s, the build and every item's
   * action, a bundled kind's `attach` through the guard and what it returns as a teardown (it
   * runs when the plugin stops or fails too), its `dragHandle` and the drag it returns through
   * the guard, and its offline rules (`KindDef.offline`) through
   * the guard, so a throw there counts against the plugin. A failed `create` or `refuse` refuses,
   * a failed `update` throws, so OfflineSync takes the update back. The rest of the def stays as
   * it is (getters too).
   * @param {string} short
   * @param {any} def
   */
  const kindAsRegistered = (short, def) => {
    if (!def || typeof def !== "object") return def;
    const spec = /** @type {Record<string, any>} */ (plugin.contributes.objectKinds ?? {})[short];
    const kindId = persistedId(plugin, "objectKinds", short);
    const copy = withKindSpec(def, spec, kindId);
    if (typeof def.menu === "function") {
      const build = guard("menu", def.menu);
      copy.menu = (/** @type {any[]} */ ...args) => {
        const list = build(...args);
        if (!Array.isArray(list)) return [];
        return list.map((item) => (item && typeof item.action === "function" ? { ...item, action: guard("menu", item.action) } : item));
      };
    }
    if (typeof def.attach === "function") {
      const attach = guard("attach", def.attach);
      copy.attach = function (/** @type {any} */ table) {
        const detach = attach.call(this, table);
        return typeof detach === "function" ? teardown("attach", detach) : undefined;
      };
    }
    if (typeof def.dragHandle === "function") {
      // A throw, there or in the drag it returns, counts against the plugin; the drag then moves nothing.
      const handle = guard("dragHandle", def.dragHandle);
      copy.dragHandle = function (/** @type {any} */ object, /** @type {string} */ role) {
        const drag = handle.call(this, object, role);
        return typeof drag === "function" ? guard("dragHandle", drag) : null;
      };
    }
    if (def.offline && typeof def.offline === "object") copy.offline = guardedOffline(kindId, def.offline);
    return copy;
  };

  /**
   * A kind's offline rules through the guard (`KindOffline`); a rule that throws (or a plugin
   * that no longer runs) refuses.
   * @param {string} kindId
   * @param {Record<string, any>} offline
   */
  const guardedOffline = (kindId, offline) => {
    const failed = `object kind ${kindId}: its offline rules failed`;
    /** @param {Function} fn */
    const boxed = (fn) => guard("offline", (/** @type {any[]} */ ...args) => ({ value: fn(...args) }));
    const copy = { ...offline };
    if (typeof offline.create === "function") {
      const create = boxed(offline.create);
      copy.create = (/** @type {any} */ props, /** @type {any} */ me) => {
        const result = create(props, me);
        return result ? result.value : { refused: refusal(failed, ERROR.payloadInvalid) };
      };
    }
    if (typeof offline.refuse === "function") {
      const refuse = boxed(offline.refuse);
      copy.refuse = (/** @type {any} */ object, /** @type {any} */ patch) => {
        const result = refuse(object, patch);
        return result ? result.value : failed;
      };
    }
    if (typeof offline.update === "function") {
      const update = boxed(offline.update);
      copy.update = (/** @type {any} */ object, /** @type {any} */ patch) => {
        if (!update(object, patch)) throw new Error(failed);
      };
    }
    return Object.freeze(copy);
  };

  // The registries: the plugin's view (R-1), with every registration and listener recorded. Both
  // views are made per registry when the plugin first reads it (`lazyRecord`).
  const viewOf = registries.viewsFor(plugin);
  const registry = lazyRecord(registries.pluginNames(), (name) => {
    const one = viewOf(name);
    return Object.freeze({
      register: (/** @type {string} */ short, /** @type {any} */ def) => {
        live();
        return tracked(one.register(short, name === "objectKinds" ? kindAsRegistered(short, def) : def));
      },
      get: one.get,
      resolve: one.resolve,
      list: one.list,
      label: one.label,
      on: (/** @type {"change"} */ event, /** @type {Function} */ handler) => {
        live();
        return tracked(one.on(event, /** @type {any} */ (guard("hook", handler))));
      },
    });
  });

  // The chrome's mount points (§7.9) as the plugin sees them; each registration is recorded, so
  // `revoke` takes it back. A page without a table (a test) gets mount points of its own. The
  // view is made at the plugin's first registration, and its tools' HUD buttons use it too.
  const mounts = services.mounts ?? new Mounts();
  /** @type {ReturnType<Mounts["forPlugin"]> | null} */
  let mountView = null;
  const mountsView = () =>
    (mountView ??= mounts.forPlugin(
      { id },
      {
        guard,
        t: (key) => ctx.plugin.t(key),
        onError: (error) => out.error(`[plugin ${id}] a teardown failed`, error),
        warn: (message) => out.warn(`[plugin ${id}]`, message),
      },
    ));
  const mountPoints = () => {
    /** @param {(view: ReturnType<Mounts["forPlugin"]>) => (...args: any[]) => () => void} pick */
    const wrap = (pick) => (/** @type {any[]} */ ...args) => {
      live();
      return tracked(pick(mountsView())(...args));
    };
    return {
      addMenu: Object.freeze({ contribute: wrap((view) => view.addMenu.contribute) }),
      hud: Object.freeze({ button: wrap((view) => view.hud.button) }),
      settings: Object.freeze({ tab: wrap((view) => view.settings.tab) }),
      looks: Object.freeze({ section: wrap((view) => view.looks.section) }),
      modal: wrap((view) => view.modal),
      contextMenu: Object.freeze({ contribute: wrap((view) => view.contextMenu.contribute) }),
      inspector: Object.freeze({ fieldset: wrap((view) => view.inspector.fieldset) }),
      drawer: Object.freeze({ open: wrap((view) => view.drawer.open) }),
      imageOverlay: wrap((view) => view.imageOverlay),
    };
  };

  // The tool chain (§7.8): the plugin's tools, each registration recorded. A tool with a label
  // and `activate` gets a HUD button ("tools" group) that switches it on and off. A key binding
  // that takes another owner's key stays off and is reported (D12): to the GM's management UI
  // later (M2), meanwhile as `plugin.error` and in the console.
  const tools = services.tools ?? new Tools();
  // Each side of a key conflict hears of it: the plugin whose new tool takes a key, and the one
  // that had it (both bindings stay off).
  tracked(
    tools.on("conflict", (conflict) => {
      if (conflict.owner !== id) return;
      const error = new Error(`the key ${conflict.key} of the tool ${conflict.tool} is taken by ${conflict.with} (${conflict.withOwner}); it stays off until the GM resolves the conflict`);
      out.warn(`[plugin ${id}]`, error.message);
      services.report?.("tool", error);
    }),
  );
  const toolPoint = () => {
    /** @type {ReturnType<Tools["forPlugin"]> | null} */
    let toolView = null;
    const view = () => (toolView ??= tools.forPlugin({ id }, { guard, t: (key) => ctx.plugin.t(key) }));
    return Object.freeze({
      /** @param {any} def */
      register(def) {
        live();
        const off = view().register(def);
        const fullId = entryId(id, def.id);
        let offButton = () => {};
        if (typeof def.activate === "function" && typeof def.label === "string" && def.label) {
          try {
            offButton = mountsView().hud.button({
              id: def.id,
              label: def.label,
              icon: def.icon,
              group: "tools",
              gate: def.gate,
              toggle: () => tools.isActive(fullId),
              run: () => tools.toggle(fullId),
            });
          } catch (error) {
            off();
            throw error;
          }
        }
        return tracked(() => {
          offButton();
          off();
        });
      },
      /** @param {string} name */
      activate: (name) => {
        live();
        return view().activate(name);
      },
      /** @param {string} name */
      deactivate: (name) => view().deactivate(name),
      /** @param {string} name */
      isActive: (name) => view().isActive(name),
    });
  };

  /** @type {Readonly<Record<string, any>>} */
  const ctx = Object.freeze({
    plugin: Object.freeze({
      id,
      version: entry.version,
      settings: Object.freeze({ ...(entry.settings ?? {}) }),
      /** A file of the plugin: its static URL with `?v=<asset version>` (§6.4). @param {string} path */
      assetUrl(path) {
        return pluginFileUrl(id, services.base ?? "", path, entry.asset_version || entry.version);
      },
      /**
       * A label of the plugin's own (`labels` of its manifest, §7.13); a bundled base plugin falls
       * back to the core's catalogue (D4), any other to the key.
       * @param {string} key
       * @param {Record<string, unknown>} [vars]
       */
      t(key, vars) {
        const own = labels && typeof labels[key] === "string" ? labels[key] : null;
        if (own === null) return bundled ? translate(/** @type {any} */ (key), /** @type {any} */ (vars)) : key;
        return vars ? own.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match)) : own;
      },
    }),
    me: Object.freeze({
      get userId() {
        return access.userId;
      },
      get role() {
        return access.role;
      },
      get isGm() {
        return access.isGm;
      },
    }),
    access: Object.freeze({
      /** @param {string} kind @param {string} what */
      may: (kind, what) => access.may(kind, what),
      /** @param {any} object */
      mayEdit: (object) => access.mayEdit(object),
      get seesHidden() {
        return access.seesHidden;
      },
      get readOnly() {
        return access.readOnly;
      },
      /** @param {"change"} event @param {Function} handler */
      on(event, handler) {
        live();
        if (event !== "change") throw new TypeError(`${id}: access has no event ${event}`);
        return tracked(access.on("change", /** @type {any} */ (guard("hook", handler))));
      },
    }),
    // TODO(B2): the ClientHost object; until then the page config's, read-only.
    host: services.hostCopy ?? hostCopy(host),
    registry: Object.freeze(registry),
    frame: Object.freeze({
      /**
       * @param {(time: number, dt: number) => void} callback
       * @param {{fps?: number, perfKey?: string, still?: () => void}} [options]
       */
      request(callback, options = {}) {
        live();
        const perfKey = typeof options.perfKey === "string" && plugin.performance.includes(options.perfKey) ? persistedId(plugin, "performance", options.perfKey) : options.perfKey;
        const still = typeof options.still === "function" ? guard("frame", options.still) : undefined;
        return tracked(frame.request(guard("frame", callback), { fps: options.fps, perfKey, still, owner: id }));
      },
    }),
    // The hooks (§7.10): the plugin's view, every handler through the guard. A filter the guard
    // caught (it returns undefined) leaves the value as it was given.
    hooks: Object.freeze({
      /** @param {string} name @param {(payload: any) => unknown} handler */
      on(name, handler) {
        live();
        return tracked(pluginHooks.on(name, guard("hook", handler)));
      },
      /** @param {string} name @param {(value: any, context?: any) => any} handler @param {{priority?: number}} [options] */
      filter(name, handler, options = {}) {
        live();
        const run = guard("hook", handler);
        return tracked(pluginHooks.filter(name, (value, context) => {
          const next = run(value, context);
          return next === undefined ? value : next;
        }, options));
      },
      /** @param {string} name @param {unknown} impl  a function is called through the guard */
      provide(name, impl) {
        live();
        return tracked(pluginHooks.provide(name, typeof impl === "function" ? guard("hook", impl) : impl));
      },
    }),
    perf: Object.freeze({
      /** @param {string} key  one of the plugin's own keys, or a core switch */
      enabled(key) {
        return effectEnabled(plugin.performance.includes(key) ? persistedId(plugin, "performance", key) : key);
      },
      get reduced() {
        return effectsReduced();
      },
      /** @param {"change"} event @param {() => void} handler */
      on(event, handler) {
        live();
        if (event !== "change") throw new TypeError(`${id}: perf has no event ${event}`);
        const run = /** @type {() => void} */ (guard("hook", handler));
        const offMotion = onMotionReducedChange(run);
        win?.addEventListener(EFFECTS_EVENT, run);
        win?.addEventListener("storage", run);
        return tracked(() => {
          offMotion?.();
          win?.removeEventListener(EFFECTS_EVENT, run);
          win?.removeEventListener("storage", run);
        });
      },
    }),
    prefs: Object.freeze({
      /** @param {string} key */
      get(key) {
        const field = prefField(id, key);
        if (!field) return undefined;
        const [group, name] = field;
        const initial = group === "dice" ? host.prefs?.dice?.initial : host.prefs?.initial;
        return initial ? /** @type {any} */ (initial)[name] : undefined;
      },
      /** @param {string} key @param {unknown} value */
      async set(key, value) {
        live();
        const field = prefField(id, key);
        const target = field && (field[0] === "dice" ? host.prefs?.dice : host.prefs);
        if (!field || !target) throw new Error(`${id}: no preference ${key}`);
        // Saved through the host's provider; without `save` (an offline table) it lasts for the page.
        /** @type {Record<string, unknown> | null} */
        const saved = target.save ? await target.save({ [field[1]]: value }) : { [field[1]]: value };
        if (target.initial) /** @type {any} */ (target.initial)[field[1]] = saved?.[field[1]] ?? value;
        return saved?.[field[1]];
      },
    }),
    local: Object.freeze({
      /** @param {string} key */
      get(key) {
        const raw = storage?.getItem(localKey(id, key));
        if (raw == null) return undefined;
        try {
          return JSON.parse(raw);
        } catch {
          return undefined;
        }
      },
      /** @param {string} key @param {unknown} value */
      set(key, value) {
        live();
        if (value === undefined) storage?.removeItem(localKey(id, key));
        else storage?.setItem(localKey(id, key), JSON.stringify(value));
      },
    }),
    ui: Object.freeze({
      /** @param {string} message @param {"info" | "error"} [level] */
      notify(message, level = "info") {
        live();
        notify(String(message), level === "error" ? "error" : "info");
      },
      // The mount points (§7.9): each registration is taken back with the plugin.
      ...mountPoints(),
    }),
    tools: toolPoint(),
    // Namespaced messages (§6.6): `x.<id>.<name>` of this plugin, as its manifest declares them.
    // Queries come with 1.x (§14.5).
    messages: Object.freeze({
      /**
       * Send a message to the server, which relays it or hands it to the extension's command.
       * Resolves with a command's reply once the server took it, rejects with its refusal
       * (`MessageError`, with the error's `code`).
       * @param {string} name @param {unknown} [payload]
       */
      send(name, payload) {
        live();
        const type = messageType(id, name);
        if (!services.messages) return Promise.reject(new MessageError("this page sends no plugin messages", "message.unregistered"));
        return services.messages.send(type, payload === undefined ? null : payload);
      },
      /**
       * Hear the relayed messages `name`: `handler(payload, {by})`, `by` the sender's user id.
       * @param {string} name @param {(payload: unknown, from: {by: number | null}) => void} handler
       */
      on(name, handler) {
        live();
        const type = messageType(id, name);
        if (typeof handler !== "function") throw new TypeError(`${id}: messages.on takes a function`);
        return tracked(services.messages?.on(type, guard("message", handler)) ?? (() => {}));
      },
    }),
    // The table's objects: frozen copies, and writes the server checks like the user's own.
    objects: Object.freeze({
      /** @param {string} objectId */
      get: (objectId) => services.objects?.get(objectId) ?? null,
      /** @param {import("./objects.js").ObjectFilter} [filter] */
      all: (filter) => services.objects?.all(filter) ?? [],
      /** @param {string} kind @param {Record<string, any>} [props] */
      async create(kind, props) {
        const objects = writableObjects();
        if (typeof kind !== "string") throw new TypeError(`${id}: objects.create takes a kind`);
        return objects.create(id, kindNamed(kind), props);
      },
      /** @param {string} objectId @param {Record<string, any>} patch */
      async update(objectId, patch) {
        await writableObjects().update(id, objectId, patch);
      },
      /** @param {string} objectId */
      async delete(objectId) {
        await writableObjects().delete(objectId);
      },
      /** @param {"added" | "changed" | "removed" | "state"} event @param {(object?: any) => void} handler */
      on(event, handler) {
        live();
        if (event !== "state" && !OBJECT_EVENTS.includes(event)) throw new TypeError(`${id}: objects has no event ${event}`);
        if (typeof handler !== "function") throw new TypeError(`${id}: objects.on takes a function`);
        const run = guard("hook", handler);
        if (event === "state") return tracked(services.objects?.onState(() => void run()) ?? (() => {}));
        return tracked(services.objects?.on(event, (object) => void run(object)) ?? (() => {}));
      },
    }),
    // The table, and what this plugin keeps on it (`table.ext.<id>`, §7.11), its own only.
    table: Object.freeze({
      get info() {
        return services.table?.info() ?? null;
      },
      /** What the plugin keeps on the table: a frozen copy, or null. */
      ext: () => services.table?.ext(id) ?? null,
      /**
       * Replace the plugin's whole value, or remove it with null (GM only). Resolves once
       * `ext()` gives it, rejects with a `MessageError`.
       * @param {Record<string, any> | null} value
       */
      setExt(value) {
        live();
        if (!services.table) return Promise.reject(new MessageError("this page has no table", null));
        return services.table.setExt(id, value);
      },
      /** @param {"change"} event @param {() => void} handler */
      on(event, handler) {
        live();
        if (event !== "change") throw new TypeError(`${id}: table has no event ${event}`);
        if (typeof handler !== "function") throw new TypeError(`${id}: table.on takes a function`);
        const run = guard("hook", handler);
        return tracked(services.table?.on(id, () => void run()) ?? (() => {}));
      },
    }),
    /** @param {() => void | Promise<void>} fn  runs when the plugin stops */
    dispose(fn) {
      live();
      if (typeof fn !== "function") throw new TypeError(`${id}: dispose takes a function`);
      disposers.push(fn);
    },
    log: Object.freeze({
      /** @param {...unknown} args */
      warn: (...args) => out.warn(`[plugin ${id}]`, ...args),
      /** @param {...unknown} args */
      error: (...args) => out.error(`[plugin ${id}]`, ...args),
    }),
  });

  return {
    ctx,
    track: (off) => tracked(off),
    async revoke() {
      if (revoked) return;
      revoked = true;
      for (const fn of disposers.splice(0).reverse()) {
        try {
          await fn();
        } catch (error) {
          out.error(`[plugin ${id}] a dispose callback failed`, error);
        }
      }
      for (const off of cleanups.splice(0).reverse()) off();
      registries.dropOwner(id);
      hooks.dropOwner(id);
    },
  };
}

/** A short name (`common/v1.json` `shortName`). */
const SHORT_NAME_RE = /^[a-z0-9][a-z0-9-]{0,31}$/;

/**
 * The wire type of plugin `id`'s message `name`: `x.<id>.<name>`.
 * @param {string} id
 * @param {unknown} name
 */
function messageType(id, name) {
  if (typeof name !== "string" || !SHORT_NAME_RE.test(name)) throw new TypeError(`${id}: ${JSON.stringify(name)} is no message name`);
  return `x.${id}.${name}`;
}

/**
 * The preferences field of `ctx.prefs` key `key` of plugin `id`, or null.
 * @param {string} id
 * @param {string} key
 * @returns {readonly [string, string] | null}
 */
function prefField(id, key) {
  if (typeof key !== "string") return null;
  return /** @type {Record<string, readonly [string, string]>} */ (/** @type {unknown} */ (PREF_FIELDS))[`${id}.${key}`] ?? null;
}

/**
 * @param {string} id
 * @param {string} key
 */
function localKey(id, key) {
  if (typeof key !== "string" || !key) throw new TypeError(`${id}: a key is a non-empty string`);
  return `${LOCAL_PREFIX}${id}.${key}`;
}

/** @returns {Storage | null} */
function safeLocalStorage() {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

/**
 * A frozen view of a Set that reads through to it (has, size, iteration) and has no add, delete
 * or clear: the plugins see the host's capabilities change, and none can change them.
 * @template T
 * @param {Set<T>} set
 * @returns {ReadonlySet<T>}
 */
export function readOnlySet(set) {
  return Object.freeze({
    has: (/** @type {T} */ item) => set.has(item),
    get size() {
      return set.size;
    },
    values: () => set.values(),
    keys: () => set.keys(),
    entries: () => set.entries(),
    forEach(/** @type {(value: T, key: T, set: ReadonlySet<T>) => void} */ callback, /** @type {any} */ thisArg) {
      for (const item of set) callback.call(thisArg, item, item, this);
    },
    [Symbol.iterator]: () => set.values(),
  });
}

/**
 * `ctx.host`: the host's frozen copy (`deepFreeze`). The loader makes it once for all the
 * contexts it creates before any plugin runs (`ContextOptions.hostCopy`), so they share it.
 * @param {ClientHost} host
 * @returns {Readonly<ClientHost>}
 */
export function hostCopy(host) {
  return deepFreeze(host);
}

/**
 * A frozen deep copy of plain data (the host config), so no plugin changes what another reads.
 * Functions (the providers' methods) stay as they are. A Set becomes a live read-only view of
 * the host's (`readOnlySet`): `capabilities` follows every state (`takeCapabilities`). Data is
 * a snapshot of the page: `ctx.host.prefs.initial` keeps the values the page opened with, so
 * plugins read the preferences with `ctx.prefs.get`, which sees later saves.
 * @template T
 * @param {T} value
 * @returns {T}
 */
export function deepFreeze(value) {
  if (value instanceof Set) return /** @type {any} */ (readOnlySet(value));
  if (!value || typeof value !== "object") return value;
  const copy = /** @type {any} */ (Array.isArray(value) ? [] : {});
  for (const [key, item] of Object.entries(value)) copy[key] = deepFreeze(item);
  return Object.freeze(copy);
}

/** Encoded dots, slashes and backslashes, which the URL parser may turn into a step out. */
const ENCODED_SEPARATOR_RE = /%(?:2e|2f|5c)/i;
/** Only to resolve a relative base: the paths are compared, never fetched from it. */
const RESOLVE_ORIGIN = "https://plugin.invalid/";

/**
 * A plain relative path: segments of ASCII letters, digits, `.`, `_` and `-`, none empty or
 * starting with a dot. Behind a folder whose URL ends in `/` (`simpleBase`) such a path resolves
 * to that folder's path plus itself: no scheme, no dot segment, nothing the URL parser encodes.
 */
const SIMPLE_PATH_RE = /^[A-Za-z0-9_-][A-Za-z0-9._-]*(?:\/[A-Za-z0-9_-][A-Za-z0-9._-]*)*$/;

/** @type {Map<string, boolean>} per folder: whether a plain relative path resolves inside it */
const simpleBases = new Map();

/**
 * Whether `base` (a non-empty string) is a folder that a plain path (`SIMPLE_PATH_RE`) resolves
 * into as `base` + path, so `pluginFileUrl` needs no URL parsing for it. Found once per folder.
 * @param {string} base
 */
function simpleBase(base) {
  let simple = simpleBases.get(base);
  if (simple === undefined) {
    try {
      const root = new URL(base, RESOLVE_ORIGIN);
      simple = root.pathname.endsWith("/") && new URL("a-b_c.d/e", root).href === `${root.origin}${root.pathname}a-b_c.d/e`;
    } catch {
      simple = false;
    }
    simpleBases.set(base, simple);
  }
  return simple;
}

/**
 * A file of a plugin: `base` + `path` + `?v=<version>`, if `path` stays inside the plugin's folder.
 * Refused: no or an empty string, a leading `/`, a `..` segment, a backslash, `?` or `#`, an
 * encoded `.`, `/` or `\` (`%2e`, `%2f`, `%5c`), and anything that, resolved against `base`
 * as the URL parser does it (`%2e%2e/`, `..\`, `https:`, `//host`), leaves the folder. The
 * guard of every file a manifest or a data file names (§6.4): `ctx.plugin.assetUrl`, the
 * loader's labels, data files, styles and `ASSET_FIELDS`. Without a `base` (a context without
 * its folder) nothing is a file of the plugin: a scheme-relative `https:host/x` would pass the
 * check against the dummy origin, but leave the page's.
 * @param {string} id the plugin, for the error
 * @param {string} base the plugin's folder, ending in `/` (absolute or not; not empty)
 * @param {unknown} path
 * @param {string} version
 * @returns {string}
 */
export function pluginFileUrl(id, base, path, version) {
  const refused = () => new TypeError(`${id}: ${JSON.stringify(path)} is not a path inside the plugin`);
  if (typeof base !== "string" || !base) throw new TypeError(`${id}: the plugin's folder is unknown, so ${JSON.stringify(path)} is no file of it`);
  if (typeof path === "string" && SIMPLE_PATH_RE.test(path) && simpleBase(base)) return `${base}${path}?v=${encodeURIComponent(version)}`;
  if (typeof path !== "string" || !path || path.startsWith("/") || /[\\?#]/.test(path) || ENCODED_SEPARATOR_RE.test(path)) {
    throw refused();
  }
  if (path.split("/").includes("..")) throw refused();
  let root;
  let url;
  try {
    root = new URL(base, RESOLVE_ORIGIN);
    url = new URL(path, root);
  } catch {
    throw refused();
  }
  if (url.origin !== root.origin || !url.pathname.startsWith(root.pathname) || url.pathname === root.pathname) throw refused();
  return `${base}${path}?v=${encodeURIComponent(version)}`;
}
