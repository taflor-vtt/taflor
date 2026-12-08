// @ts-check
import { Emitter } from "../Emitter.js";
import { labelFrom, tOr } from "../i18n.js";
import { frozenCopy } from "./hooks.js";
import { entryId, shortName } from "./ids.js";
import { skinDefProblem } from "./skinDefs.js";

/**
 * The client registries (SPEC §7.6): every catalogue the core and the plugins fill, keyed by id.
 *
 * - `register(id, def, owner) → unregister`, `get(id)`, `list()`, `on("change", fn)`. The owner
 *   is the plugin id (`"core"` for the core); `Registries.dropOwner` removes everything a plugin
 *   registered, which is how the loader rolls back a plugin that failed to activate (§7.4).
 * - R-2: `resolve(id)` falls back to the registry's default for an unknown id and never writes
 *   anything back; readers use it instead of their own `readX` defaults.
 * - R-3: a def names its group in `group`; the `groups` registry holds `{label, order}` per group
 *   and `grouped()` lists the entries by it.
 * - R-4: an animated def (every table effect, any def with `animated: true`) names a `perfKey`
 *   registered in `performance`.
 * - R-5: a second registration of the same id is refused, naming both owners.
 * - R-1 and the namespaces of §7.11 are the plugin's view (`forPlugin`): it registers short names
 *   declared in its manifest's `contributes`, stored as `<plugin>:<name>` (`ids.js`), object
 *   kinds and bundled plugins included (N1). Bare ids are the core's. A def's `perfKey` that is
 *   one of the plugin's own keys is given short and stored namespaced too; any other `perfKey`
 *   names a core switch, bare.
 *
 * `performance` is the core's own registry of the Performance tab's switches (§7.10.3 P-4): the
 * core's keys (`effectSettings.js`) and the keys of the plugins' manifests, which the loader
 * registers with `registerPerformance` (plugins get no view of it). The `change` listeners a
 * plugin adds through its view are the loader's to remove when it drops the plugin.
 */

/** The registries of manifest `contributes`, in the order of `manifest/v2.json` (§7.3, §7.6). */
export const REGISTRY_NAMES = Object.freeze([
  "tableEffects",
  "tokenFrames",
  "imageFrames",
  "pathStyles",
  "pathMotions",
  "pathMarkers",
  "markerStyles",
  "notePapers",
  "noteFonts",
  "noteInks",
  "fogStyles",
  "clothPatterns",
  "trails",
  "cursorStyles",
  "pingStyles",
  "diceSkins",
  "diceEffects",
  "dieModels",
  "props",
  "icons",
  "skins",
  "diceSystems",
  "groups",
  "sheetKinds",
  "tokenOverlays",
  "objectKinds",
]);

/**
 * The registries a data file may fill (`contributes.<name>: {names, data}`, §7.6): their defs are
 * plain data that the core checks and uses as text, numbers, ids and asset URLs, never as markup
 * or code, so a plugin without code (T0 content, T1 skin, §10.4) may bring them. Every other
 * registry takes defs from code only (`activate`): the loader refuses its data file, and the
 * server a manifest that names one (`manifests.DATA_REGISTRIES` is the server's copy). Markup
 * registries (`cursorStyles`, `pingStyles`, the frames) are never on this list: a JSON string
 * there would reach `innerHTML`.
 */
export const DATA_DEF_REGISTRIES = Object.freeze(["markerStyles", "notePapers", "noteFonts", "noteInks", "clothPatterns", "trails", "skins"]);

/** Registries the core fills from other manifest fields: `performance` from `performance`. */
export const INTERNAL_REGISTRY_NAMES = Object.freeze(["performance"]);

/** The owner of the core's own entries. */
export const CORE_OWNER = "core";

/** Plugin ids no plugin may have (`manifests.RESERVED_PLUGIN_IDS`): it would pass for the core. */
export const RESERVED_PLUGIN_IDS = Object.freeze(new Set([CORE_OWNER]));

/**
 * @param {{id: string}} plugin
 */
function refuseReserved(plugin) {
  if (RESERVED_PLUGIN_IDS.has(plugin.id)) throw new RegistryError(`the plugin id ${plugin.id} is reserved for the core`);
}

/** A short name in a manifest (§7.3); `common/v1.json` `shortName`. */
export const SHORT_NAME_RE = /^[a-z0-9][a-z0-9-]{0,31}$/;

/**
 * The fallback of each registry for an unknown id (R-2), as the core's readers have it today.
 * Registries without one resolve an unknown id to nothing.
 * @type {Readonly<Record<string, string>>}
 */
export const DEFAULT_IDS = Object.freeze({
  tableEffects: "none",
  tokenFrames: "classic",
  pathStyles: "paths:solid",
  pathMarkers: "none",
  notePapers: "papers:sticky",
  noteFonts: "papers:default",
  noteInks: "papers:light",
  fogStyles: "fog-styles:plain",
  clothPatterns: "cloth-patterns:linen",
  trails: "trails:steps",
  cursorStyles: "arrow",
  pingStyles: "ripple",
  diceSkins: "dice-skins:light",
});

/** Registries whose every def is animated, so every def names a perf key (R-4). */
const ALWAYS_ANIMATED = new Set(["tableEffects"]);

/** A registration the rules refuse: a conflict, an undeclared name, a missing perf key. */
export class RegistryError extends Error {
  /** @param {string} message */
  constructor(message) {
    super(message);
    this.name = "RegistryError";
  }
}

/**
 * @template D
 * @typedef {Object} RegistryEntry
 * @property {string} id
 * @property {D} def
 * @property {string} owner
 */

/**
 * @typedef {Object} RegistryChange
 * @property {"added" | "removed"} type
 * @property {string} id
 * @property {string} owner
 */

/**
 * One registry. Entries keep their registration order, which is the order of `list()`.
 * @template [D=any]
 * @extends {Emitter<{change: RegistryChange}>}
 */
export class Registry extends Emitter {
  /**
   * @param {string} name
   * @param {{defaultId?: string | null, check?: (def: D, id: string) => void, dataDefs?: boolean, ownedIds?: boolean}} [options]
   *   `check` throws to refuse a def (R-4); `dataDefs`: a plugin's data file may fill it
   *   (`DATA_DEF_REGISTRIES`); `ownedIds`: `register` refuses a plugin's id that is not
   *   `<owner>:<name>` (the mount points and the tools, which plugins of the trusted table handle
   *   register on directly)
   */
  constructor(name, { defaultId = null, check, dataDefs = false, ownedIds = false } = {}) {
    super();
    this.name = name;
    this.defaultId = defaultId;
    /** Whether a plugin's id must be `<owner>:<name>` (N1: a bare id is the core's). */
    this.ownedIds = ownedIds;
    /** Whether a data file may fill it (`DATA_DEF_REGISTRIES`); otherwise defs come from code. */
    this.dataDefs = dataDefs;
    /** @type {((def: D, id: string) => void)[]} the checks a def must pass, in order */
    this._checks = check ? [check] : [];
    /** @type {Map<string, RegistryEntry<D>>} */
    this._entries = new Map();
    /** whether `register` keeps a frozen copy (`freezeDefs`) */
    this._frozen = false;
  }

  /**
   * @param {string} id  the persisted id (the plugin's view adds the prefix)
   * @param {D} def
   * @param {string} [owner]
   * @returns {() => void}  removes this registration (again: nothing)
   */
  register(id, def, owner = CORE_OWNER) {
    if (typeof id !== "string" || !id) throw new TypeError(`${this.name}: an id is a non-empty string`);
    if (def === null || typeof def !== "object") throw new TypeError(`${this.name}: the def of ${id} is not an object`);
    if (this.ownedIds && owner !== CORE_OWNER && !(SHORT_NAME_RE.test(shortName(id)) && id === entryId(owner, shortName(id)))) {
      throw new RegistryError(`${this.name}: ${owner} can't register ${id}: a plugin's id is ${entryId(owner, "<name>")}`);
    }
    const known = this._entries.get(id);
    if (known) {
      throw new RegistryError(`${this.name}: ${id} is registered by ${known.owner} already, ${owner} can't register it too`);
    }
    if (this._frozen) {
      try {
        def = frozenCopy(def);
      } catch {
        throw new RegistryError(`${this.name}: the def of ${id} is not plain data`);
      }
    }
    for (const check of this._checks) check(def, id);
    const entry = { id, def, owner };
    this._entries.set(id, entry);
    this.emit("change", { type: "added", id, owner });
    return () => {
      if (this._entries.get(id) === entry) this._remove(entry);
    };
  }

  /**
   * Keep a deep-frozen copy of each later def, made before the checks run: what was checked is
   * what is stored, and neither the registering code nor a reader of `get()` can change it.
   * For catalogues whose defs are plain data (e.g. `markerStyles`).
   */
  freezeDefs() {
    this._frozen = true;
  }

  /**
   * Add a check every later registration must pass, after the registry's own: a catalogue's
   * def shape (e.g. `markerStyles.checkMarkerDef`). It throws to refuse a def.
   * @param {(def: D, id: string) => void} check
   */
  addCheck(check) {
    this._checks.push(check);
  }

  /**
   * @param {string} id
   * @returns {D | undefined}
   */
  get(id) {
    return this._entry(id)?.def;
  }

  /** @param {string} id */
  has(id) {
    return this._entry(id) !== undefined;
  }

  /**
   * Who registered `id`, or undefined.
   * @param {string} id
   */
  owner(id) {
    return this._entry(id)?.owner;
  }

  /** @param {unknown} id */
  _entry(id) {
    return typeof id === "string" ? this._entries.get(id) : undefined;
  }

  /**
   * The entry of `id`, else the default's (R-2), else null. Stored data keeps its unknown id: the
   * caller shows the default and writes nothing.
   * @param {string | null | undefined} id
   * @returns {RegistryEntry<D> | null}
   */
  resolve(id) {
    const entry = this._entry(id);
    if (entry) return entry;
    return (this.defaultId !== null && this._entries.get(this.defaultId)) || null;
  }

  /** @returns {RegistryEntry<D>[]}  in registration order */
  list() {
    return [...this._entries.values()];
  }

  /**
   * The text of `id`'s label as pickers show it: its def's `label` read in its owner's labels, else
   * the core's, else as it is (`labelFrom`, SPEC §7.13), so an installed plugin's keys show its own
   * texts. Without a label (or an entry), the core's text of `fallback`, else the id.
   * @param {unknown} id
   * @param {string} [fallback]  a core label key (`frame.<name>`); the id when missing
   * @returns {string}
   */
  label(id, fallback) {
    const entry = this._entry(id);
    const label = /** @type {any} */ (entry?.def)?.label;
    if (entry && typeof label === "string" && label) return labelFrom(entry.owner, label);
    const text = typeof id === "string" ? id : "";
    return tOr(fallback ?? text, text);
  }

  /** @returns {string[]} */
  ids() {
    return [...this._entries.keys()];
  }

  /**
   * The entries by group (R-3): groups in `order` (then registration order), each with its
   * entries in registration order; entries without a known group come last, under `null`.
   * @param {Pick<Registry<{order?: number}>, "has" | "list">} groups
   * @returns {{group: string | null, entries: RegistryEntry<D>[]}[]}
   */
  grouped(groups) {
    /** @type {Map<string | null, RegistryEntry<D>[]>} */
    const byGroup = new Map();
    for (const entry of this._entries.values()) {
      const name = /** @type {any} */ (entry.def).group;
      const key = typeof name === "string" && groups.has(name) ? name : null;
      const list = byGroup.get(key);
      if (list) list.push(entry);
      else byGroup.set(key, [entry]);
    }
    const known = groups.list().map((group, index) => ({ group, index }));
    known.sort((a, b) => (a.group.def.order ?? 0) - (b.group.def.order ?? 0) || a.index - b.index);
    const result = known
      .filter(({ group }) => byGroup.has(group.id))
      .map(({ group }) => ({ group: /** @type {string | null} */ (group.id), entries: byGroup.get(group.id) ?? [] }));
    const rest = byGroup.get(null);
    if (rest) result.push({ group: null, entries: rest });
    return result;
  }

  /**
   * Remove every entry of `owner`.
   * @param {string} owner
   * @returns {number}  how many
   */
  dropOwner(owner) {
    const gone = this.list().filter((entry) => entry.owner === owner);
    for (const entry of gone) this._remove(entry);
    return gone.length;
  }

  /** @param {RegistryEntry<D>} entry */
  _remove(entry) {
    this._entries.delete(entry.id);
    this.emit("change", { type: "removed", id: entry.id, owner: entry.owner });
  }
}

/**
 * @typedef {Object} PluginInfo  what the plugin's view needs of its manifest (§7.3)
 * @property {string} id
 * @property {boolean} [bundled]  a bundled plugin: the server's list says so, and its kinds may
 *   use the core-only hooks (D21)
 * @property {Record<string, unknown>} [contributes]  the manifest's `contributes`
 * @property {string[]} [performance]  the keys of the manifest's `performance` list
 */

/**
 * @typedef {Object} PerformanceEntry  one item of a manifest's `performance` list (§7.3)
 * @property {string} key
 * @property {{blink: "high" | "medium" | "low", gecko: "high" | "medium" | "low"}} cost
 * @property {boolean} [reduced]  default true
 */

/**
 * @typedef {Object} PluginRegistry  one registry as `ctx.registry.<name>` (§7.5)
 * @property {(name: string, def: any) => () => void} register  a declared short name
 * @property {(id: string) => any} get  by persisted id
 * @property {(id: string | null | undefined) => RegistryEntry<any> | null} resolve
 * @property {() => RegistryEntry<any>[]} list
 * @property {(id: string, fallback?: string) => string} label  the entry's label as text
 * @property {(event: "change", handler: (change: RegistryChange) => void) => () => void} on
 */

/**
 * The `KindDef` fields that take the `Table` or core internals ("core" in `objects/kind.js`): only
 * the core's kinds and the bundled base plugins' may have them (D21).
 */
export const KIND_CORE_HOOKS = Object.freeze(["container", "doubleClick", "accessChanged", "ownMenu", "attach"]);

/**
 * A kind of a plugin that is not bundled (only the server's list says which are) is refused with
 * a core-only hook, so its plugin fails to start and the GM hears of it (`plugin.error`).
 * @param {any} def
 * @param {string} id
 */
function checkKindHooks(def, id) {
  const hooks = KIND_CORE_HOOKS.filter((hook) => def[hook] !== undefined);
  if (hooks.length) throw new RegistryError(`object kind ${id}: ${hooks.join(", ")} ${hooks.length > 1 ? "are" : "is"} for the core and bundled plugins only`);
}

/** Every registry of a page (or of a test). */
export class Registries {
  constructor() {
    /** @type {Map<string, Registry>} */
    this.byName = new Map();
    for (const name of [...REGISTRY_NAMES, ...INTERNAL_REGISTRY_NAMES]) {
      this.byName.set(name, new Registry(name, {
        defaultId: DEFAULT_IDS[name] ?? null,
        check: (def, id) => this._checkAnimated(name, def, id),
        dataDefs: DATA_DEF_REGISTRIES.includes(name),
      }));
    }
    /** @type {Set<string>} the bundled plugins that registered through a view (`trusts`) */
    this._bundled = new Set();
    // A skin's tokens reach CSS custom properties: each value matches its token's grammar.
    const skins = this.registry("skins");
    skins.freezeDefs();
    skins.addCheck((def, id) => {
      const problem = skinDefProblem(def);
      if (problem) throw new RegistryError(`skins: ${id} ${problem}`);
    });
  }

  /**
   * Whether entries of `owner` may use what only the core and the bundled plugins may: the
   * core-only `KindDef` hooks (D21). The id doesn't say it: every plugin's id is prefixed.
   * @param {string} owner
   */
  trusts(owner) {
    return owner === CORE_OWNER || this._bundled.has(owner);
  }

  /**
   * @param {string} name
   * @returns {Registry}
   */
  registry(name) {
    const registry = this.byName.get(name);
    if (!registry) throw new RegistryError(`there is no registry ${name}`);
    return registry;
  }

  /** The Performance tab's switches: `{cost: {blink, gecko}, reduced, rank?}` per key. */
  get performance() {
    return this.registry("performance");
  }

  /** The groups that defs name in `group` (R-3): `{label, order}`. */
  get groups() {
    return this.registry("groups");
  }

  /**
   * Remove everything `owner` registered, in every registry (a failed or disabled plugin).
   * @param {string} owner
   * @returns {number}
   */
  dropOwner(owner) {
    let count = 0;
    for (const registry of this.byName.values()) count += registry.dropOwner(owner);
    return count;
  }

  /**
   * Register the switches of a plugin's manifest (`performance`) under its namespace; the core's
   * rank stays the core's, so they sort by cost (`effectsByCost`). The loader calls it before
   * the plugin's code runs.
   * @param {PluginInfo} plugin
   * @param {PerformanceEntry[]} list
   * @returns {() => void}  removes them again
   */
  registerPerformance(plugin, list) {
    refuseReserved(plugin);
    /** @type {(() => void)[]} */
    const offs = [];
    try {
      for (const { key, cost, reduced = true } of list) {
        if (typeof key !== "string" || !SHORT_NAME_RE.test(key)) {
          throw new RegistryError(`${plugin.id}: ${JSON.stringify(key)} is not a short name for performance`);
        }
        offs.push(this.performance.register(persistedId(plugin, "performance", key), { cost, reduced }, plugin.id));
      }
    } catch (error) {
      for (const off of offs) off();
      throw error;
    }
    return () => {
      for (const off of offs) off();
    };
  }

  /**
   * The registries as one plugin sees them: it registers the short names its manifest declares
   * (R-1) and they are stored under its namespace (§7.11). `performance` is not among them. Each
   * registry's view is made the first time the plugin reads it (`lazyRecord`): most plugins use
   * a few of the registries.
   * @param {PluginInfo} plugin
   * @returns {Readonly<Record<string, PluginRegistry>>}
   */
  forPlugin(plugin) {
    return lazyRecord(this.pluginNames(), this.viewsFor(plugin));
  }

  /** The registries a plugin sees (`forPlugin`): all but `performance`. @returns {string[]} */
  pluginNames() {
    return [...this.byName.keys()].filter((name) => !INTERNAL_REGISTRY_NAMES.includes(name));
  }

  /**
   * What makes one registry's view for the plugin (`forPlugin`), each view once: for the plugin's
   * context, which wraps them in its own lazy record.
   * @param {PluginInfo} plugin
   * @returns {(name: string) => PluginRegistry}
   */
  viewsFor(plugin) {
    refuseReserved(plugin);
    if (plugin.bundled) this._bundled.add(plugin.id);
    /** @type {Set<string> | undefined} */
    let ownPerfKeys;
    /** @type {Map<string, PluginRegistry>} */
    const views = new Map();
    return (name) => {
      const known = views.get(name);
      if (known) return known;
      const registry = this.registry(name);
      if (INTERNAL_REGISTRY_NAMES.includes(name)) throw new RegistryError(`${plugin.id}: there is no registry ${name} for plugins`);
      const own = (ownPerfKeys ??= new Set(plugin.performance ?? []));
      const declared = declaredNames(plugin.contributes?.[name], name);
      const view = Object.freeze({
        register: (/** @type {string} */ short, /** @type {any} */ def) => {
          if (typeof short !== "string" || !SHORT_NAME_RE.test(short)) {
            throw new RegistryError(`${plugin.id}: ${JSON.stringify(short)} is not a short name for ${name}`);
          }
          if (!declared.has(short)) {
            throw new RegistryError(`${plugin.id}: ${short} is not declared in contributes.${name} of its manifest`);
          }
          if (name === "objectKinds" && !plugin.bundled) checkKindHooks(def, persistedId(plugin, name, short));
          const perfKey = def && typeof def === "object" ? def.perfKey : undefined;
          const stored = typeof perfKey === "string" && own.has(perfKey) ? { ...def, perfKey: persistedId(plugin, "performance", perfKey) } : def;
          return registry.register(persistedId(plugin, name, short), stored, plugin.id);
        },
        get: (/** @type {string} */ id) => registry.get(id),
        resolve: (/** @type {string | null | undefined} */ id) => registry.resolve(id),
        list: () => registry.list(),
        label: (/** @type {string} */ id, /** @type {string | undefined} */ fallback) => registry.label(id, fallback),
        on: (/** @type {"change"} */ event, /** @type {(change: RegistryChange) => void} */ handler) => registry.on(event, handler),
      });
      views.set(name, view);
      return view;
    };
  }

  /**
   * R-4: an animated def names a registered perf key.
   * @param {string} name
   * @param {any} def
   * @param {string} id
   */
  _checkAnimated(name, def, id) {
    if (!ALWAYS_ANIMATED.has(name) && def.animated !== true) return;
    if (typeof def.perfKey !== "string" || !def.perfKey) {
      throw new RegistryError(`${name}: ${id} is animated and names no perfKey`);
    }
    if (!this.performance.has(def.perfKey)) {
      throw new RegistryError(`${name}: ${id} names the perf key ${def.perfKey}, which is not registered`);
    }
  }
}

/**
 * A frozen object with one enumerable property per name, whose value `make(name)` makes the
 * first time it is read and keeps: a plugin's views of the registries (`forPlugin`, `ctx.registry`)
 * cost nothing for the registries it never uses. Each getter is the record's own and frozen, and
 * needs no `this`: a Proxy of the record or an object made from it (`Object.create`) reads the
 * same values.
 * @template T
 * @param {readonly string[]} names
 * @param {(name: string) => T} make
 * @returns {Readonly<Record<string, T>>}
 */
export function lazyRecord(names, make) {
  /** @type {Map<string, T>} */
  const made = new Map();
  /** @type {PropertyDescriptorMap} */
  const descriptors = Object.create(null);
  for (const name of names) {
    const get = () => {
      if (!made.has(name)) made.set(name, make(name));
      return /** @type {T} */ (made.get(name));
    };
    descriptors[name] = { enumerable: true, get: Object.freeze(get) };
  }
  return Object.freeze(Object.defineProperties({}, descriptors));
}

/**
 * The id a plugin's short name is stored under, in every registry and for every plugin (N1):
 * `<plugin>:<name>` (`ids.js`). Only the core registers bare ids, and it doesn't come here.
 * @param {PluginInfo} plugin
 * @param {string} _registry  kept for the callers' symmetry: every registry is the same
 * @param {string} short
 */
export function persistedId(plugin, _registry, short) {
  return entryId(plugin.id, short);
}

/**
 * The short names of one `contributes` entry: `[name]` or `{names?, data?}`, for object kinds a
 * map of name → KindSpec. Names of a content plugin's data file are registered by the loader.
 * @param {unknown} contribution
 * @param {string} [registry]
 * @returns {Set<string>}
 */
export function declaredNames(contribution, registry) {
  const strings = (/** @type {unknown[]} */ names) => new Set(names.filter((name) => typeof name === "string"));
  if (Array.isArray(contribution)) return strings(contribution);
  if (!contribution || typeof contribution !== "object") return new Set();
  if (registry === "objectKinds") return new Set(Object.keys(contribution));
  const names = /** @type {{names?: unknown}} */ (contribution).names;
  return Array.isArray(names) ? strings(names) : new Set();
}

/** The registries of this page. */
export const registries = new Registries();
