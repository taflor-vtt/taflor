// @ts-check

/**
 * The client hooks (SPEC §7.10): listeners, filters and providers on the core's events, as
 * `ctx.hooks` gives them to a plugin.
 *
 * - Listener `on(name, fn)`: observes; its return value is ignored. It is guarded: an error, or a
 *   rejected promise, is reported with the plugin's id and never reaches the core.
 * - Filter `filter(name, fn, {priority})`: gets a value and returns the value, changed or not.
 *   Filters chain by ascending priority (default 0); a tie goes by the lock order of their
 *   plugins (the core's first), then by registration. A filter that throws, or returns
 *   `undefined` or a promise, is skipped: the chain goes on with the value it was given.
 * - Provider `provide(name, impl)`: the one implementation of a slot. A second one is a conflict:
 *   `provide` throws, naming both plugins, so the plugin's activation fails and the loader rolls
 *   it back (§7.4).
 *
 * The names are those of the catalogue `HOOKS` (§7.10.2), which is `hooks.json` of
 * `@taflor/protocol` (a test compares them). An unknown name, or one of another role, throws.
 * `message.<x.id.name>` is not a hook of its own: plugins get it through `ctx.messages.on`.
 *
 * The core calls `emit` / `apply` / `provider`. None of them runs on a per-frame path (P-1, P-7):
 * `bindTableHooks` feeds the object hooks from the store's `added`, `changed` and `removed`,
 * never from `moved`, and not for an object being dragged or while a full state is applied.
 * Payloads are frozen copies, built only when someone listens.
 */

/**
 * @typedef {"listener" | "filter" | "provider"} HookRole
 * @typedef {{role: HookRole, since: string}} HookSpec
 */

/** The catalogue of api 1.0 (§7.10.2): every hook a plugin may use, by name. */
export const HOOKS = Object.freeze(
  /** @type {Record<string, HookSpec>} */ ({
    "table.state": { role: "listener", since: "1.0.0" },
    "object.added": { role: "listener", since: "1.0.0" },
    "object.changed": { role: "listener", since: "1.0.0" },
    "object.removed": { role: "listener", since: "1.0.0" },
    "object.create": { role: "filter", since: "1.0.0" },
    "selection.changed": { role: "listener", since: "1.0.0" },
    "access.changed": { role: "listener", since: "1.0.0" },
    "camera.settled": { role: "listener", since: "1.0.0" },
    "menu.object": { role: "filter", since: "1.0.0" },
    "menu.table": { role: "filter", since: "1.0.0" },
    "dice.rolled": { role: "listener", since: "1.0.0" },
    "dice.classify": { role: "provider", since: "1.0.0" },
    "dice.summary": { role: "provider", since: "1.0.0" },
    "token.overlays": { role: "filter", since: "1.0.0" },
    "sheet.message": { role: "listener", since: "1.0.0" },
  }),
);

/** The owner of the core's own hooks. */
export const CORE_OWNER = "core";

/** A use of a hook the rules refuse: an unknown name, the wrong role, a second provider. */
export class HookError extends Error {
  /** @param {string} message */
  constructor(message) {
    super(message);
    this.name = "HookError";
  }
}

/**
 * @typedef {Object} Handler
 * @property {string} owner
 * @property {Function} fn
 * @property {number} priority
 * @property {number} seq  registration order, the last tie-break
 */

/**
 * @typedef {(error: unknown, where: {hook: string, owner: string}) => void} HookReporter
 */

/** @type {HookReporter} */
const consoleReport = (error, { hook, owner }) => console.error(`[plugin ${owner}] hook ${hook} failed`, error);

/**
 * Freeze a plain value and everything in it (a payload the plugins share).
 * @template T
 * @param {T} value
 * @returns {Readonly<T>}
 */
export function deepFreeze(value) {
  if (value && typeof value === "object" && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const key of Object.keys(value)) deepFreeze(/** @type {any} */ (value)[key]);
  }
  return value;
}

/**
 * A read-only copy of plain data for a payload: what `structuredClone` makes of it, frozen. Plain
 * objects and arrays (sparse ones, shared and cyclic ones too) are copied here, which is faster for
 * the small defs and payloads of a page. Anything else in it (a Date, a Map, a class instance, a
 * function) goes to `structuredClone`, which also throws for what it can't copy. It gets this copy,
 * so every getter of the value runs once.
 * @template T
 * @param {T} value
 * @returns {Readonly<T>}
 */
export function frozenCopy(value) {
  const state = { plain: true, copies: new Map() };
  const copy = copyData(value, state);
  return state.plain ? copy : deepFreeze(structuredClone(copy));
}

/**
 * Plain objects and arrays copied and frozen, each object once (a shared or cyclic one stays so),
 * the rest as it is; `state.plain` turns false when the rest holds something that is not data.
 * @param {unknown} value
 * @param {{plain: boolean, copies: Map<object, object>}} state
 * @returns {any}
 */
function copyData(value, state) {
  if (value === null || typeof value !== "object") {
    if (typeof value === "function" || typeof value === "symbol") state.plain = false;
    return value;
  }
  const known = state.copies.get(value);
  if (known) return known;
  const isArray = Array.isArray(value);
  if (!isArray) {
    const proto = Object.getPrototypeOf(value);
    if (proto !== Object.prototype && proto !== null) {
      state.plain = false;
      return value;
    }
  }
  const keys = Object.keys(value);
  /** @type {any} */
  const copy = isArray ? new Array(/** @type {unknown[]} */ (value).length) : {};
  state.copies.set(value, copy);
  const source = /** @type {any} */ (value);
  // Dense and nothing else: the indices are all the keys, the last one `length - 1`. (A sparse
  // array with as many other properties as holes has as many keys as its length.)
  if (isArray && keys.length === source.length && (keys.length === 0 || keys[keys.length - 1] === String(keys.length - 1))) {
    for (let index = 0; index < keys.length; index++) put(copy, index, copyData(source[index], state));
  } else {
    // A sparse array keeps its holes and other properties, as in structuredClone's copy.
    for (const key of keys) put(copy, key, copyData(source[key], state));
  }
  return Object.freeze(copy);
}

/**
 * Give `target` its own property `key`, as structuredClone does: a key that an inherited property
 * has (`__proto__`, a setter or a read-only property someone put on a prototype) is defined, so
 * nothing inherited takes or refuses the value.
 * @param {any} target
 * @param {string | number} key
 * @param {unknown} item
 */
function put(target, key, item) {
  if (key in target) Object.defineProperty(target, key, { value: item, writable: true, enumerable: true, configurable: true });
  else target[key] = item;
}

/** The hooks of a page (or of a test). */
export class Hooks {
  /** @param {{catalogue?: Readonly<Record<string, HookSpec>>, report?: HookReporter}} [options] */
  constructor({ catalogue = HOOKS, report = consoleReport } = {}) {
    this.catalogue = catalogue;
    this.report = report;
    /** @type {Map<string, Handler[]>} listeners and filters by hook, filters in chain order */
    this._handlers = new Map();
    /** @type {Map<string, {owner: string, impl: unknown}>} */
    this._providers = new Map();
    /** @type {Map<string, number>} plugin id → its place in the lock */
    this._lockRank = new Map();
    this._seq = 0;
  }

  /**
   * The plugins' lock order (§7.4), which breaks ties between filters of equal priority. The
   * loader sets it before it activates the first plugin.
   * @param {string[]} ids
   */
  setLockOrder(ids) {
    this._lockRank = new Map(ids.map((id, index) => [id, index]));
    for (const [name, handlers] of this._handlers) {
      if (this.catalogue[name]?.role === "filter") handlers.sort((a, b) => this._compare(a, b));
    }
  }

  /**
   * Whether `name` has a listener or filter: the core builds no payload otherwise.
   * @param {string} name
   */
  has(name) {
    return (this._handlers.get(name)?.length ?? 0) > 0;
  }

  /**
   * Add a listener.
   * @param {string} name
   * @param {(payload: any) => unknown} fn
   * @param {string} [owner]
   * @returns {() => void}  removes it (again: nothing)
   */
  on(name, fn, owner = CORE_OWNER) {
    this._spec(name, "listener", owner);
    return this._add(name, fn, 0, owner, false);
  }

  /**
   * Add a filter.
   * @param {string} name
   * @param {(value: any, context?: any) => any} fn
   * @param {{priority?: number}} [options]
   * @param {string} [owner]
   * @returns {() => void}
   */
  filter(name, fn, { priority = 0 } = {}, owner = CORE_OWNER) {
    this._spec(name, "filter", owner);
    if (typeof priority !== "number" || !Number.isFinite(priority)) {
      throw new HookError(`${owner}: the priority of a filter on ${name} is a finite number`);
    }
    return this._add(name, fn, priority, owner, true);
  }

  /**
   * Take a provider slot; a taken slot is a conflict.
   * @param {string} name
   * @param {unknown} impl
   * @param {string} [owner]
   * @returns {() => void}  frees the slot
   */
  provide(name, impl, owner = CORE_OWNER) {
    this._spec(name, "provider", owner);
    if (impl == null) throw new HookError(`${owner}: provide(${name}) needs an implementation`);
    const known = this._providers.get(name);
    if (known) throw new HookError(`${name}: ${known.owner} provides it already, ${owner} can't provide it too`);
    const slot = { owner, impl };
    this._providers.set(name, slot);
    return () => {
      if (this._providers.get(name) === slot) this._providers.delete(name);
    };
  }

  /**
   * The implementation in a provider slot, or undefined.
   * @param {string} name
   */
  provider(name) {
    return this._providers.get(name)?.impl;
  }

  /**
   * Call the provider of `name` with `args`, guarded: its result, or `fallback` without a
   * provider or when it throws (reported against its plugin, like a listener's error).
   * @template T
   * @param {string} name
   * @param {T} fallback
   * @param {...unknown} args
   * @returns {unknown}
   */
  callProvider(name, fallback, ...args) {
    const slot = this._providers.get(name);
    if (typeof slot?.impl !== "function") return fallback;
    try {
      return slot.impl(...args);
    } catch (error) {
      this._report(error, name, slot.owner);
      return fallback;
    }
  }

  /**
   * Who provides `name`, or undefined.
   * @param {string} name
   */
  providerOwner(name) {
    return this._providers.get(name)?.owner;
  }

  /**
   * Call the listeners of `name`, each guarded. `payload` may be a function that builds it: it
   * runs only when someone listens, once.
   * @param {string} name
   * @param {unknown} payload
   */
  emit(name, payload) {
    const handlers = this._handlers.get(name);
    if (!handlers?.length) return;
    const value = typeof payload === "function" ? payload() : payload;
    // A listener that adds or removes listeners changes the next emit, not this one.
    for (const { fn, owner } of [...handlers]) {
      try {
        const result = fn(value);
        if (result && typeof (/** @type {any} */ (result).then) === "function") {
          /** @type {Promise<unknown>} */ (result).then(undefined, (error) => this._report(error, name, owner));
        }
      } catch (error) {
        this._report(error, name, owner);
      }
    }
  }

  /**
   * Run `value` through the filters of `name`, in chain order.
   * @template T
   * @param {string} name
   * @param {T} value
   * @param {unknown} [context]  read-only facts the filters may look at (e.g. the object of a menu)
   * @returns {T}
   */
  apply(name, value, context) {
    const handlers = this._handlers.get(name);
    if (!handlers?.length) return value;
    let current = value;
    for (const { fn, owner } of [...handlers]) {
      try {
        const next = fn(current, context);
        if (next === undefined) throw new HookError(`a filter on ${name} returned nothing`);
        if (next && typeof next.then === "function") {
          next.then(undefined, () => {});
          throw new HookError(`a filter on ${name} returned a promise; filters are synchronous`);
        }
        current = next;
      } catch (error) {
        this._report(error, name, owner);
      }
    }
    return current;
  }

  /**
   * Remove everything `owner` added: listeners, filters, providers.
   * @param {string} owner
   * @returns {number}  how many
   */
  dropOwner(owner) {
    let count = 0;
    for (const [name, handlers] of this._handlers) {
      const kept = handlers.filter((handler) => handler.owner !== owner);
      count += handlers.length - kept.length;
      if (kept.length) this._handlers.set(name, kept);
      else this._handlers.delete(name);
    }
    for (const [name, slot] of [...this._providers]) {
      if (slot.owner !== owner) continue;
      this._providers.delete(name);
      count++;
    }
    return count;
  }

  /**
   * `ctx.hooks` of one plugin: everything it adds is recorded under its id.
   * @param {{id: string}} plugin
   * @returns {Readonly<{on: (name: string, fn: (payload: any) => unknown) => () => void,
   *   filter: (name: string, fn: (value: any, context?: any) => any, options?: {priority?: number}) => () => void,
   *   provide: (name: string, impl: unknown) => () => void}>}
   */
  forPlugin(plugin) {
    const owner = plugin.id;
    if (typeof owner !== "string" || !owner || owner === CORE_OWNER) throw new HookError(`not a plugin id: ${JSON.stringify(owner)}`);
    return Object.freeze({
      on: (/** @type {string} */ name, /** @type {(payload: any) => unknown} */ fn) => this.on(name, fn, owner),
      filter: (/** @type {string} */ name, /** @type {(value: any, context?: any) => any} */ fn, /** @type {{priority?: number}} */ options = {}) =>
        this.filter(name, fn, options, owner),
      provide: (/** @type {string} */ name, /** @type {unknown} */ impl) => this.provide(name, impl, owner),
    });
  }

  /**
   * @param {string} name
   * @param {HookRole} role
   * @param {string} owner
   */
  _spec(name, role, owner) {
    const spec = typeof name === "string" ? this.catalogue[name] : undefined;
    if (!spec) {
      const hint = typeof name === "string" && name.startsWith("message.") ? " (plugin messages come through ctx.messages.on)" : "";
      throw new HookError(`${owner}: there is no hook ${JSON.stringify(name)}${hint}`);
    }
    if (spec.role !== role) throw new HookError(`${owner}: ${name} is a ${spec.role}, not a ${role}`);
    return spec;
  }

  /**
   * @param {string} name
   * @param {Function} fn
   * @param {number} priority
   * @param {string} owner
   * @param {boolean} ordered  a filter: kept in chain order
   */
  _add(name, fn, priority, owner, ordered) {
    if (typeof fn !== "function") throw new HookError(`${owner}: a handler of ${name} is a function`);
    /** @type {Handler} */
    const handler = { owner, fn, priority, seq: this._seq++ };
    const handlers = this._handlers.get(name) ?? [];
    handlers.push(handler);
    if (ordered) handlers.sort((a, b) => this._compare(a, b));
    this._handlers.set(name, handlers);
    return () => {
      const list = this._handlers.get(name);
      const index = list ? list.indexOf(handler) : -1;
      if (index < 0) return;
      list?.splice(index, 1);
      if (!list?.length) this._handlers.delete(name);
    };
  }

  /**
   * Chain order: priority, then lock order (the core first, plugins outside the lock last), then
   * registration.
   * @param {Handler} a
   * @param {Handler} b
   */
  _compare(a, b) {
    return a.priority - b.priority || this._rank(a.owner) - this._rank(b.owner) || a.seq - b.seq;
  }

  /** @param {string} owner */
  _rank(owner) {
    if (owner === CORE_OWNER) return -1;
    return this._lockRank.get(owner) ?? Number.MAX_SAFE_INTEGER;
  }

  /**
   * @param {unknown} error
   * @param {string} hook
   * @param {string} owner
   */
  _report(error, hook, owner) {
    try {
      this.report(error, { hook, owner });
    } catch {
      // A reporter that fails must not reach the core either.
    }
  }
}

/**
 * @typedef {Object} HookedTable  what `bindTableHooks` listens to
 * @property {import("../Emitter.js").Emitter<any> & {interacting: Set<string>, applyingState?: boolean,
 *   access: import("../Emitter.js").Emitter<any> & {role: string | null, userId: number | null, isGm: boolean,
 *   seesHidden: boolean, readOnly: boolean}}} store  the `ObjectStore`
 * @property {import("../Emitter.js").Emitter<any>} selection
 * @property {import("../Emitter.js").Emitter<any> & {viewRect: () => {x: number, y: number, width: number, height: number}}} camera
 */

/**
 * Feed the table's listener hooks (§7.10.2) from its store, selection, access and camera. The
 * object hooks come from `added`, `changed` and `removed` only: never from `moved` (each pointer
 * event of a drag, each frame of a glide), never for an object the user is dragging, and not
 * during a full state, after which `table.state` fires (P-1, P-7). With no listener a store event
 * costs one map lookup.
 * @param {Hooks} target
 * @param {HookedTable} table
 * @returns {() => void}  stops feeding them
 */
export function bindTableHooks(target, { store, selection, camera }) {
  /** @type {(() => void)[]} */
  const offs = [];
  const quiet = (/** @type {any} */ object) => store.applyingState || store.interacting.has(object.id);
  for (const event of /** @type {const} */ (["added", "changed", "removed"])) {
    const name = `object.${event}`;
    offs.push(
      store.on(event, (/** @type {any} */ object) => {
        if (!target.has(name) || quiet(object)) return;
        target.emit(name, () => frozenCopy(object.data));
      }),
    );
  }
  offs.push(store.on("state", (/** @type {any} */ { me, table, first }) => target.emit("table.state", () => frozenCopy({ me, table, first }))));
  offs.push(selection.on("change", (/** @type {string[]} */ ids) => target.emit("selection.changed", () => Object.freeze([...ids]))));
  offs.push(
    store.access.on("change", (/** @type {any} */ access) =>
      target.emit("access.changed", () =>
        Object.freeze({ role: access.role, userId: access.userId, isGm: access.isGm, seesHidden: access.seesHidden, readOnly: access.readOnly }),
      ),
    ),
  );
  offs.push(camera.on("settle", () => target.emit("camera.settled", () => Object.freeze(camera.viewRect()))));
  return () => {
    for (const off of offs) off?.();
  };
}

/** The hooks of this page. */
export const hooks = new Hooks();
