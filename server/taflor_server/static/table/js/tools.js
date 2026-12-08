// @ts-check
import { Emitter } from "./Emitter.js";
import { entryId } from "./plugins/ids.js";
import { whileWritable } from "./plugins/mounts.js";
import { CORE_OWNER, Registry, RegistryError, RESERVED_PLUGIN_IDS, SHORT_NAME_RE } from "./plugins/registry.js";

/** @typedef {import("./access.js").Access} Access */

/**
 * The slots of the tool chain, in chain order (SPEC §7.8): what owns input while it runs
 * (`modal`: a gesture under way, the pen while drawing, the table's controls, a read-only table),
 * the drawing tools (`draw`: the ruler, fitting the grid, a plugin's active tool), what acts on
 * objects (`object`: select, move, handles) and what is left for the empty table (`background`:
 * the marquee, the view keys).
 */
export const TOOL_SLOTS = Object.freeze(["modal", "draw", "object", "background"]);

/** The modifier sets a key binding may name; "any" ignores the modifiers. */
const MODS = new Set(["", "ctrl", "alt", "shift", "ctrl+alt", "ctrl+shift", "alt+shift", "ctrl+alt+shift", "any"]);

/**
 * A key binding of a tool. `key` is `KeyboardEvent.key` (a letter in either case). Without `mod`
 * the binding takes the key without Ctrl/⌘ and Alt, Shift or not; with one, exactly those
 * modifiers (Ctrl stands for ⌘ too); "any" takes the key with any modifiers. `run` returns false
 * when it leaves the key to the rest of the chain. A binding without `run` only reserves its key
 * (the core's keys that depend on what is under way: the pen, dice, panning).
 * @typedef {Object} KeyBinding
 * @property {string} key
 * @property {string} [mod]
 * @property {(event: KeyboardEvent) => boolean | void} [run]
 */

/**
 * One tool of the chain (SPEC §7.8).
 * @typedef {Object} ToolDef
 * @property {string} slot  one of `TOOL_SLOTS`
 * @property {string} [before]  core only: within its slot it comes right before this tool (a
 *   bundled kind's tool keeps its place among the core's, D21)
 * @property {string} [label]
 * @property {string} [icon]
 * @property {(access: Access) => boolean} [gate]  the tool takes part only while true
 * @property {() => void} [activate]  it became the active tool (one at a time)
 * @property {() => void} [deactivate]  it stopped being the active tool
 * @property {(event: PointerEvent, at: {x: number, y: number}) => boolean | void} [pointerDown]
 *   true: the press is handled, the chain stops
 * @property {(event: PointerEvent, at: {x: number, y: number}) => void} [pointerMove]  the active tool's
 * @property {(event: PointerEvent, at: {x: number, y: number}) => void} [pointerUp]  the active tool's
 * @property {KeyBinding[]} [keys]
 * @property {(event: KeyboardEvent) => boolean} [keyDown]  core only: keys that depend on state
 * @property {() => boolean | void} [escape]  true: Escape closed something of the tool, the chain stops
 * @property {() => boolean} [modal]  while true the table's keys stay off
 * @property {(event: ToolDoubleClick) => boolean | void} [doubleClick]  a double click or a
 *   finger's double tap on the table (not on its controls), before the object's kind has it:
 *   true when the tool took it, the chain stops
 * @property {() => boolean} [busy]  while true the tool is in the middle of something a paste of
 *   copied objects would get in the way of (the pen while drawing): the paste does nothing
 * @property {boolean} [readOnlyCancel]  cancelled (and deactivated) when the table turns read-only
 * @property {() => void} [cancel]  what `readOnlyCancel` runs; the core's tools end their gesture
 */

/**
 * A double click or double tap as the tools see it: where, and what is under the pointer.
 * @typedef {{clientX: number, clientY: number, target: EventTarget | null}} ToolDoubleClick
 */

/**
 * The binding's key as compared: letters in lower case.
 * @param {string} key
 */
const normalKey = (key) => (key.length === 1 ? key.toLowerCase() : key);

/** @param {string | undefined} mod */
const normalMod = (mod) => {
  const value = (mod ?? "").toLowerCase().split("+").filter(Boolean).sort().join("+");
  return value === "alt+ctrl" ? "ctrl+alt" : value === "alt+ctrl+shift" ? "ctrl+alt+shift" : value;
};

/**
 * Whether a key event is the binding's.
 * @param {KeyBinding} binding
 * @param {KeyboardEvent} event
 */
export function keyMatches(binding, event) {
  if (normalKey(event.key) !== normalKey(binding.key)) return false;
  const mod = normalMod(binding.mod);
  if (mod === "any") return true;
  const want = new Set(mod ? mod.split("+") : []);
  if ((event.ctrlKey || event.metaKey) !== want.has("ctrl") || event.altKey !== want.has("alt")) return false;
  return !want.size || event.shiftKey === want.has("shift");
}

/**
 * Whether two bindings can take the same key press.
 * @param {KeyBinding} a
 * @param {KeyBinding} b
 */
export function keysOverlap(a, b) {
  if (normalKey(a.key) !== normalKey(b.key)) return false;
  const [ma, mb] = [normalMod(a.mod), normalMod(b.mod)];
  if (ma === "any" || mb === "any" || ma === mb) return true;
  // Without modifiers a binding takes Shift too.
  return (ma === "" && mb === "shift") || (ma === "shift" && mb === "");
}

/** A binding as people read it: "Ctrl+K", "M". @param {KeyBinding} binding */
export function keyName(binding) {
  const mod = normalMod(binding.mod);
  const key = binding.key.length === 1 ? binding.key.toUpperCase() : binding.key;
  if (!mod || mod === "any") return key;
  return [...mod.split("+").map((one) => one[0].toUpperCase() + one.slice(1)), key].join("+");
}

/**
 * A key conflict (D12): a plugin's binding takes a key another owner's binding takes too. The
 * plugin's binding stays off until the GM resolves it (§11); the core keeps its keys, and of two
 * plugins neither gets the key, whatever their load order.
 * @typedef {{tool: string, owner: string, key: string, with: string, withOwner: string}} KeyConflict
 */

/**
 * The tool chain of the table (SPEC §7.8): one ordered list of tools, by slot and then by
 * registration, in place of the fixed pointer, key and Escape chains. The core registers its tools
 * through it (owner "core"), plugins through `ctx.tools.register` (`forPlugin`). A press goes to
 * the tools in order until one handles it; a key goes to their bindings and state keys; Escape
 * closes one thing, the first tool's that answers. One tool at a time is active: activating one
 * deactivates the other.
 * @extends {Emitter<{active: string | null, conflict: KeyConflict}>}
 */
export class Tools extends Emitter {
  constructor() {
    super();
    /** @type {Registry<ToolDef>} */
    // A plugin's tool is `<plugin>:<name>`, whichever way it comes in: a bare id is the core's.
    this.registry = new Registry("tools", {
      ownedIds: true,
      check: (def) => {
        if (!TOOL_SLOTS.includes(def?.slot)) throw new TypeError(`a tool needs a slot: ${TOOL_SLOTS.join(", ")}`);
      },
    });
    /** The active tool's id. @type {string | null} */
    this.active = null;
    /** The access the gates last saw. @type {Access | null} */
    this.access = null;
    /** The chain, in order; rebuilt when a tool comes or goes. @type {{id: string, owner: string, def: ToolDef}[] | null} */
    this._order = null;
    /** The bindings that stay off: `toolId` → its conflicting bindings. @type {Map<string, Set<KeyBinding>>} */
    this._blocked = new Map();
    /** @type {KeyConflict[]} */
    this.conflicts = [];
    this.registry.on("change", ({ type, id }) => {
      this._order = null;
      if (type === "removed" && this.active === id) {
        this.active = null;
        this.emit("active", null);
      }
      this._findConflicts();
    });
  }

  /**
   * @param {string} id
   * @param {ToolDef} def
   * @param {string} [owner]
   */
  register(id, def, owner = CORE_OWNER) {
    const off = this.registry.register(id, def, owner);
    // An active tool that goes is deactivated first.
    return () => {
      if (this.active === id && this.registry.get(id) === def) this.deactivate(id);
      off();
    };
  }

  /** The tools in chain order. */
  list() {
    if (!this._order) {
      const entries = this.registry.list();
      this._order = TOOL_SLOTS.flatMap((slot) => {
        const inSlot = entries.filter((entry) => entry.def.slot === slot);
        const placed = (/** @type {{id: string, def: ToolDef}} */ entry) => !!entry.def.before && entry.def.before !== entry.id && inSlot.some((other) => other.id === entry.def.before);
        const order = inSlot.filter((entry) => !placed(entry));
        for (const entry of inSlot.filter(placed)) order.splice(order.findIndex((other) => other.id === entry.def.before), 0, entry);
        return order;
      });
    }
    return this._order;
  }

  /**
   * Whether the tool takes part now (its gate, with the last access).
   * @param {ToolDef} def
   */
  _allowed(def) {
    return !def.gate || !this.access || def.gate(this.access) === true;
  }

  /**
   * A press on the table: to the tools in order until one handles it.
   * @param {PointerEvent} event
   * @param {{x: number, y: number}} at  the world point
   * @returns {boolean} whether a tool handled it
   */
  pointerDown(event, at) {
    for (const { def } of this.list()) {
      if (def.pointerDown && this._allowed(def) && def.pointerDown(event, at) === true) return true;
    }
    return false;
  }

  /**
   * A move or a release: to the active tool, if it listens (the core's own gestures follow the
   * pointer themselves). `at` is asked only then.
   * @param {"pointerMove" | "pointerUp"} what
   * @param {PointerEvent} event
   * @param {() => {x: number, y: number}} at
   */
  pointer(what, event, at) {
    const handler = this.active ? this.registry.get(this.active)?.[what] : undefined;
    if (handler) handler(event, at());
  }

  /**
   * A double click or double tap on the table: to the tools in order until one takes it.
   * @param {ToolDoubleClick} event
   * @returns {boolean} whether a tool took it
   */
  doubleClick(event) {
    for (const { def } of this.list()) {
      if (def.doubleClick && this._allowed(def) && def.doubleClick(event) === true) return true;
    }
    return false;
  }

  /** Whether a tool is busy now: a paste of copied objects does nothing. */
  busy() {
    for (const { def } of this.list()) if (def.busy?.() === true) return true;
    return false;
  }

  /** Whether a tool is modal now: the table's keys stay off. */
  modalOpen() {
    for (const { def } of this.list()) if (def.modal?.() === true) return true;
    return false;
  }

  /**
   * A key on the table (not in a text field, no modal open): the tools' state keys and bindings
   * in order, then Escape's chain.
   * @param {KeyboardEvent} event
   * @returns {boolean} whether something took it
   */
  keyDown(event) {
    for (const { id, def } of this.list()) {
      if (!def.keyDown && !def.keys) continue;
      if (!this._allowed(def)) continue;
      if (def.keyDown?.(event) === true) return true;
      const blocked = this._blocked.get(id);
      for (const binding of def.keys ?? []) {
        if (!binding.run || blocked?.has(binding) || !keyMatches(binding, event)) continue;
        if (binding.run(event) !== false) return true;
      }
    }
    if (event.key === "Escape") return this.escape(event);
    return false;
  }

  /**
   * Escape closes one thing: the first tool whose `escape` answers true. Menus, pickers and
   * dialogs take their Escape before (`defaultPrevented`).
   * @param {KeyboardEvent} event
   */
  escape(event) {
    if (event.defaultPrevented) return false;
    for (const { def } of this.list()) {
      if (def.escape && this._allowed(def) && def.escape() === true) {
        event.preventDefault();
        return true;
      }
    }
    return false;
  }

  /**
   * Make `id` the active tool; the active one is deactivated first.
   * @param {string} id
   * @returns {boolean} whether it is active now
   */
  activate(id) {
    const def = this.registry.get(id);
    if (!def || !this._allowed(def)) return false;
    if (this.active === id) return true;
    this.deactivate();
    this.active = id;
    def.activate?.();
    this.emit("active", id);
    return true;
  }

  /**
   * Deactivate the tool `id` (the active one when omitted), if it is the active one.
   * @param {string | null} [id]
   */
  deactivate(id = this.active) {
    if (!id || this.active !== id) return;
    this.active = null;
    this.registry.get(id)?.deactivate?.();
    this.emit("active", null);
  }

  /** @param {string} id */
  toggle(id) {
    if (this.active === id) this.deactivate(id);
    else this.activate(id);
  }

  /** @param {string} id */
  isActive(id) {
    return this.active === id;
  }

  /**
   * What the user may do changed: on a read-only table the tools with `readOnlyCancel` end what
   * is under way, in chain order; the active tool goes when its gate turns false.
   * @param {Access} access
   */
  applyAccess(access) {
    this.access = access;
    if (access.readOnly) {
      for (const { id, def } of this.list()) {
        if (!def.readOnlyCancel) continue;
        if (def.cancel) def.cancel();
        if (this.active === id) this.deactivate(id);
      }
    }
    const active = this.active ? this.registry.get(this.active) : undefined;
    if (active && !this._allowed(active)) this.deactivate();
  }

  /**
   * Find the key conflicts (D12) and block the plugins' bindings in them. Each new conflict is
   * announced (`conflict`) once.
   */
  _findConflicts() {
    const bindings = this.registry.list().flatMap(({ id, owner, def }) => (def.keys ?? []).map((binding) => ({ id, owner, binding })));
    /** @type {Map<string, Set<KeyBinding>>} */
    const blocked = new Map();
    /** @type {KeyConflict[]} */
    const conflicts = [];
    for (const one of bindings) {
      if (one.owner === CORE_OWNER) continue;
      for (const other of bindings) {
        if (other === one || other.owner === one.owner || !keysOverlap(one.binding, other.binding)) continue;
        if (!blocked.has(one.id)) blocked.set(one.id, new Set());
        blocked.get(one.id)?.add(one.binding);
        conflicts.push({ tool: one.id, owner: one.owner, key: keyName(one.binding), with: other.id, withOwner: other.owner });
      }
    }
    const known = new Set(this.conflicts.map((conflict) => JSON.stringify(conflict)));
    this._blocked = blocked;
    this.conflicts = conflicts;
    for (const conflict of conflicts) if (!known.has(JSON.stringify(conflict))) this.emit("conflict", conflict);
  }

  /**
   * The chain as a plugin sees it (`ctx.tools`): its tools are namespaced like its mount points'
   * entries, every callback goes through its guard ("tool"), a tool without `gate` takes part
   * while the table is not read-only, and one with `activate` gets presses, double clicks, moves,
   * releases and Escape only while it is the active tool (a tool in the modal slot must have one). Core-only
   * fields (`keyDown`, `cancel`) are dropped.
   * @param {{id: string}} plugin
   * @param {{guard?: <F extends Function>(where: string, fn: F) => F, t?: (key: string) => string}} [options]
   */
  forPlugin(plugin, { guard = (_where, fn) => fn, t = (key) => key } = {}) {
    if (RESERVED_PLUGIN_IDS.has(plugin.id)) throw new RegistryError(`the plugin id ${plugin.id} is reserved for the core`);
    /** @param {unknown} name */
    const idOf = (name) => {
      if (typeof name !== "string" || !SHORT_NAME_RE.test(name)) throw new RegistryError(`${plugin.id}: ${JSON.stringify(name)} is not a short name for tools`);
      return entryId(plugin.id, name);
    };
    // A plugin's callbacks are checked to be functions, not their signatures (`any`).
    /** @type {(fn: unknown) => any} */
    const guarded = (fn) => (typeof fn === "function" ? guard("tool", fn) : undefined);
    return Object.freeze({
      /**
       * @param {{id: string} & ToolDef} def
       * @returns {() => void} what removes the tool
       */
      register: (def) => {
        const id = idOf(def?.id);
        if (!TOOL_SLOTS.includes(def.slot)) throw new TypeError(`${plugin.id}: tool ${def.id} needs a slot: ${TOOL_SLOTS.join(", ")}`);
        // The modal slot comes before the core's tools: a plugin's tool there takes presses and
        // Escape only while it is the active one, so one that takes them needs `activate`.
        if (def.slot === "modal" && typeof def.activate !== "function" && (def.pointerDown || def.escape)) {
          throw new TypeError(`${plugin.id}: tool ${def.id} in the modal slot needs activate (it takes presses and Escape only while active)`);
        }
        const keys = (Array.isArray(def.keys) ? def.keys : []).map((binding) => {
          if (typeof binding?.key !== "string" || !binding.key || typeof binding.run !== "function") {
            throw new TypeError(`${plugin.id}: tool ${def.id} has a key binding without key or run`);
          }
          if (!MODS.has(normalMod(binding.mod))) throw new TypeError(`${plugin.id}: tool ${def.id}: unknown modifiers ${JSON.stringify(binding.mod)}`);
          const run = guarded(binding.run);
          return {
            key: binding.key,
            mod: binding.mod,
            /** @param {KeyboardEvent} event */
            run: (event) => {
              const result = run?.(event);
              if (result === false) return false;
              event.preventDefault();
              return true;
            },
          };
        });
        const activates = typeof def.activate === "function";
        // A tool that is activated owns the pointer only while it is the active one.
        /** @type {(fn: Function | undefined) => any} */
        const whileActive = (fn) => {
          if (!fn) return undefined;
          return activates ? (/** @type {any[]} */ ...args) => (this.active === id ? fn(...args) : undefined) : fn;
        };
        const pointerDown = whileActive(guarded(def.pointerDown));
        const doubleClick = whileActive(guarded(def.doubleClick));
        const escape = whileActive(guarded(def.escape));
        const modal = guarded(def.modal);
        const busy = guarded(def.busy);
        /** @type {ToolDef} */
        const tool = {
          slot: def.slot,
          label: typeof def.label === "string" && def.label ? String(t(def.label)) : undefined,
          icon: typeof def.icon === "string" ? def.icon : undefined,
          gate: guarded(def.gate) ?? whileWritable,
          activate: guarded(def.activate),
          deactivate: guarded(def.deactivate),
          pointerDown: pointerDown && ((event, at) => pointerDown(event, at) === true),
          doubleClick: doubleClick && ((event) => doubleClick(event) === true),
          pointerMove: whileActive(guarded(def.pointerMove)),
          pointerUp: whileActive(guarded(def.pointerUp)),
          keys,
          escape: escape && (() => escape() === true),
          modal: modal && (() => modal() === true),
          busy: busy && (() => busy() === true),
          readOnlyCancel: def.readOnlyCancel === true,
        };
        return this.register(id, tool, plugin.id);
      },
      /** Make one of the plugin's tools the active one. @param {string} name */
      activate: (name) => this.activate(idOf(name)),
      /** @param {string} name */
      deactivate: (name) => this.deactivate(idOf(name)),
      /** @param {string} name */
      isActive: (name) => this.active === idOf(name),
    });
  }
}
