// @ts-check
import { CORE_OWNER, KIND_CORE_HOOKS, registries, RegistryError } from "../plugins/registry.js";

/**
 * The object kinds of the client (SPEC §7.7, the browser half): the `objectKinds` registry
 * (`plugins/registry.js`) maps a kind to its `KindDef`, and every kind-specific decision of the
 * core (which container, snapping, how a battlemap carries it, its size rules, the selection
 * frame and handles, a double click) asks the def instead of comparing kind names. The core
 * kinds are registered through the same registry a plugin uses (`objects/registry.js`).
 *
 * A def is read through a `Kind` (`kindDef(kind)`), which supplies the defaults; the def itself
 * is kept as registered, so a def may be a class instance with methods. Every object resolves
 * its `Kind` once, when it is made (`TableObject.kindDef`, P-7); a changed kind makes a new
 * object (`ObjectStore`). Plain object data (OfflineSync, battlemap carrying) looks the kind up
 * by name, never per pointer event: the Transformer passes the cached `Kind` on its hot paths.
 *
 * Fields marked "core" take the `Table` or core internals: the core's kinds and the bundled base
 * plugins' (bare ids, OD-22; the server's list says which plugins are bundled) may have them, a
 * plugin's kind is refused with one (`plugins/registry.js`) and a `Kind` ignores them (D21). A
 * bundled kind plugin reaches the table through `attach` (SPEC §7.7).
 *
 * This module only reads the registry; `objects/registry.js` registers the core kinds (it imports
 * every object class, which import this module through `TableObject` and `grid.js`). Code that
 * needs the core kinds registered imports `kindDef` from there.
 */

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("../types.js").Transform} Transform */
/** @typedef {import("./TableObject.js").TableObject} TableObject */
/** @typedef {new (data: ObjectData) => TableObject} ObjectClass */
/** @typedef {{x: number, y: number, width: number, height: number}} Box */

/**
 * How a battlemap carries objects of a kind along (`objects/grid.js`, the server's
 * `carry_tokens_on`), when `carriedByMaps` says more than `true` (carried like a token: by its
 * centre, sized to the new grid).
 * @typedef {Object} KindCarry
 * @property {boolean} [keepsSize]  carried like a measure: scaled by the grid's size, never
 *   rounded to cells; kept as it is when only the grid changes. Without it like a token.
 * @property {boolean} [wholeBox]  carried only when its whole box lies on the map (paths), not
 *   by its centre
 * @property {(data: Record<string, any>) => boolean} [upright]  keeps its size and rotation:
 *   carried like a locked object, without turning (a position marker)
 * @property {(box: Transform, data: Record<string, any>) => Transform} [clamp]  limits a carried box (an
 *   effect marker on a map scaled a lot)
 */

/**
 * Data that lives in the object's box and scales with it (a path's nodes): resized, carried
 * and dragged back together with the box.
 * @typedef {Object} KindBoxData
 * @property {string[]} keys  the `data` keys
 * @property {(data: Record<string, any>) => any} prepare  the keys' values made ready for
 *   `scale`, once per gesture (a path's nodes cleaned)
 * @property {(prepared: any, sx: number, sy: number) => Record<string, any>} scale  the keys'
 *   values for a box scaled by `sx`, `sy` (unrounded: a preview)
 * @property {(values: Record<string, any>) => Record<string, any>} round  as the server keeps them
 * @property {(box: Transform, data: Record<string, any>) => {box: Box, data: Record<string, any>}} [fit]
 *   the box and values after a gesture changed the values (the box re-fits a reshaped curve)
 */

/**
 * A kind's definition (SPEC §7.7): the manifest half (`layer`, `snap`, `carriedByMaps`,
 * `minSize`, `maxSize`, `fixedSize`, `playerFields`), which the loader merges in for a plugin
 * kind and which the server enforces, and the browser half. A plugin's manifest half is plain
 * values; the core kinds may compute a rule from the object (a marker's group) until their base
 * plugins move out (S4-E8).
 * @typedef {Object} KindDef
 * @property {ObjectClass | null} Class  extends `TableObject` (null: the fallback object)
 * @property {string} [label]  i18n key of the kind's name
 * @property {"map" | "objects" | "tokens"} [layer]  the layer it is made on; default "objects"
 * @property {"cell" | "none" | ((data: Record<string, any>) => "cell" | "none")} [snap]  whether
 *   a battlemap snaps it into its cells when moved; default "cell"
 * @property {boolean | KindCarry} [carriedByMaps]  a battlemap carries it along; default false
 * @property {number | ((object: TableObject) => number)} [minSize]  default 16
 * @property {number | ((object: TableObject) => number)} [maxSize]  default none
 * @property {boolean | ((object: TableObject) => boolean)} [fixedSize]  keeps its size and
 *   rotation: a frame without handles
 * @property {"all" | "toggle"} [handles]  resize and rotation handles of a single selected,
 *   editable object: shown ("all", default), or behind the frame's toggle ("toggle", a token's)
 * @property {{create?: boolean, update?: string[]}} [playerFields]  what players may create and
 *   change (§5.3); the core kinds' are still `permissions.js` (S4-B8)
 * @property {{id: string, label: string, when?: (objects: TableObject[], access: any) => boolean,
 *   mount: (element: HTMLElement, objects: TableObject[], update: (patch: Record<string, any>, final?: boolean) => void) => any}[] | false} [inspector]
 *   the kind's inspector fieldsets, shown like `ui.inspector.fieldset(kind, def)` (SPEC §7.9);
 *   false: it is edited elsewhere (GM info in its card), the inspector hides for it
 * @property {(object: TableObject, selection: TableObject[], at: {x: number, y: number}, access: import("../access.js").Access) => import("../ContextMenu.js").MenuItem[]} [menu]
 *   the kind's context menu entries, a group of their own before the credits; a plugin's goes
 *   through its guard with every item's action, and like every menu it opens on no read-only table
 * @property {boolean} [ownMenu]  core: who manages the table gets only the kind's own context
 *   menu (`ui.contextMenu` contributions where the kind's id), for the selected objects of the kind
 * @property {KindOffline} [offline]  how `OfflineSync` emulates the server's rules for the kind
 * @property {string} [container]  core: a table container of its own instead of its layer's,
 *   by the name its kind's `attach` gave it (`Table.containers`; GM info lies above the tokens)
 * @property {(table: any) => (() => void) | void} [attach]  core: called by the core once per
 *   `Table` while the kind is registered, with the table itself; what it returns is called when
 *   the kind goes. A bundled kind plugin builds its table parts here (D21)
 * @property {boolean} [gmOnly]  only the GM ever sees it (GM info): always hidden, never fogged,
 *   no visibility or layer entries, sealed in the preview; the server enforces it
 * @property {boolean} [readOnlyClick]  on a read-only table a click on it stays its own (a GM
 *   info pin opens its card to read) instead of panning
 * @property {KindBoxData} [boxData]  see `KindBoxData`
 * @property {boolean} [square]  resized as a square (a die is drawn in its smaller side)
 * @property {boolean} [freeResize]  width and height resize on their own, and Shift changes
 *   nothing (a note); without it a resize keeps the aspect ratio unless Shift is held. Since
 *   Taflor 1.7
 * @property {(data: Record<string, any>) => boolean} [widthOnly]  only the width is resized,
 *   the height follows the content (a text label)
 * @property {(object: TableObject) => ObjectPatch | null | undefined} [afterResize]  a patch
 *   after a resize changed its width or height (a label fitted to its rewrapped text, a paper
 *   note grown to its text)
 * @property {boolean | ((object: TableObject) => boolean)} [frame]  the Transformer draws a
 *   selection frame; default true. Measures and paths being edited draw their own handles, GM
 *   info's pin shows its selection itself
 * @property {boolean} [guides]  other objects align with it in a free drag; default true
 * @property {boolean} [layerFixed]  it always lies on its `layer`: no layer choice in the
 *   inspector or the context menu (a measure, which the server keeps on the objects layer)
 * @property {(object: TableObject, role: string) => ((at: {x: number, y: number}) => Transform) | null} [dragHandle]
 *   a drag of one of the kind's own handles (an element with `data-handle="<role>"` in the
 *   object): for the role, a function from the pointer's world point to the object's box, or
 *   null when the role is not the kind's (a measure's end handle)
 * @property {boolean} [sizedByGrid]  core: moved onto another battlemap, it takes that grid's
 *   cell size (a token)
 * @property {boolean} [portrait]  core: shows its character's portrait button (a token)
 * @property {boolean} [rollsWhenTossed]  a toss rolls it (a die)
 * @property {(table: any, object: TableObject, at: {target: EventTarget | null, clientX: number, clientY: number}) => boolean} [doubleClick]
 *   core: handles a double click on it; true: handled
 * @property {(table: any, object: TableObject) => void} [accessChanged]  core: after the
 *   table set what the local user may do with it
 */

/**
 * How `OfflineSync` (dev harness, sandbox, demo) emulates the server's rules for a kind, where
 * they differ from the general ones. Each gets plain object data.
 * @typedef {Object} KindOffline
 * @property {(props: Record<string, any>, me: {is_gm: boolean, user_id: number | null, dice_skin: string}) => Record<string, any> | {refused: import("../errorCodes.js").Refusal}} [create]
 *   the props to go on with (all of them: the general rules check and complete them), or why
 *   it is refused; first thing in `object.create`. `me` is what the server knows of the creator:
 *   their role and their dice skin (a new die's, `dice.die_skin`)
 * @property {(object: ObjectData, patch: ObjectPatch) => string | null} [refuse]  why an update
 *   is refused (`payload.invalid`), after the general field checks; null: it is not
 * @property {(object: ObjectData, patch: ObjectPatch) => void} [update]  after a patch was
 *   applied to `object`: what the server's cleaner changes too
 * @property {{max: number, refusal: (object: ObjectData, to: string) => import("../errorCodes.js").Refusal | null,
 *   converted: (object: ObjectData, to: string) => ObjectData}} [convert]  `object.convert` to
 *   or from this kind, as the server converts
 * @property {boolean} [html]  the server sends the object with its rendered `html`
 * @property {{width: number, height: number, data: Record<string, any>}} [upload]  what an
 *   uploaded file of this kind makes (`operations.create_file_object`): its size and data
 */

/**
 * The manifest half of a kind (§7.7, `contributes.objectKinds.<name>`) that the client reads; the
 * rest (`unit`, `defaults`, `dataSchema`) is the server's. The core kinds are all `px`.
 */
export const MANIFEST_KIND_FIELDS = Object.freeze(["layer", "snap", "carriedByMaps", "minSize", "maxSize", "fixedSize", "playerFields"]);

/**
 * A plugin kind's def with its manifest half merged in (§7.7): a copy that keeps the def's
 * prototype and getters. A def that repeats a manifest field with another value is refused.
 * `carriedByMaps` is the manifest's as far as the manifest can say it (`true` like a token,
 * `{keepsSize: true}` like a measure); the def may add the client's own carry rules to that
 * (`wholeBox`, `upright`, `clamp`), and keeps them.
 * @param {KindDef} def
 * @param {Record<string, any> | undefined} spec  `contributes.objectKinds.<name>`
 * @param {string} id
 * @returns {KindDef}
 */
export function withKindSpec(def, spec, id) {
  const copy = Object.create(Object.getPrototypeOf(def), Object.getOwnPropertyDescriptors(def));
  for (const field of MANIFEST_KIND_FIELDS) {
    const value = spec?.[field];
    if (value === undefined) continue;
    const own = /** @type {Record<string, unknown>} */ (def)[field];
    const carry = field === "carriedByMaps";
    if (own !== undefined && !(carry ? sameValue(manifestCarry(own), manifestCarry(value)) : sameValue(own, value))) {
      throw new RegistryError(`object kind ${id}: its ${field} is not its manifest's`);
    }
    if (carry && own !== undefined) continue;
    Object.defineProperty(copy, field, { value, enumerable: true, configurable: true, writable: true });
  }
  return copy;
}

/**
 * What the manifest can say of a kind's `carriedByMaps`: not carried, like a token (`true`) or
 * like a measure (`{keepsSize: true}`).
 * @param {unknown} carry
 */
function manifestCarry(carry) {
  if (!carry) return false;
  if (typeof carry !== "object") return carry === true;
  return /** @type {KindCarry} */ (carry).keepsSize ? { keepsSize: true } : true;
}

/**
 * Whether two manifest values are the same (JSON data: keys in any order).
 * @param {unknown} a
 * @param {unknown} b
 * @returns {boolean}
 */
function sameValue(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const one = /** @type {Record<string, unknown>} */ (a);
  const other = /** @type {Record<string, unknown>} */ (b);
  const keys = Object.keys(one);
  return keys.length === Object.keys(other).length && keys.every((key) => Object.hasOwn(other, key) && sameValue(one[key], other[key]));
}

/** @param {any} value @param {unknown} arg @param {any} self */
const read = (value, arg, self) => (typeof value === "function" ? value.call(self, arg) : value);

/** The fields that take the `Table` or core internals (marked "core" in `KindDef`). */
const CORE_HOOKS = /** @type {readonly (keyof KindDef)[]} */ (KIND_CORE_HOOKS);

/** A kind's def with its defaults; one per def. */
export class Kind {
  /**
   * @param {string} id
   * @param {KindDef} def
   * @param {string} [owner]  who registered it
   * @param {boolean} [trusted]  whether its core-only hooks count: the core's kinds and the
   *   bundled plugins' (`Registries.trusts`)
   */
  constructor(id, def, owner = CORE_OWNER, trusted = owner === CORE_OWNER) {
    this.id = id;
    this.def = def;
    this.Class = def.Class;
    this.label = def.label ?? null;
    this.layer = def.layer ?? "objects";
    // The core-only hooks get the Table itself (§7.5 keeps it from plugins): honoured for the
    // core's kinds and the bundled plugins' (D21), ignored for any other plugin's.
    const hooks = CORE_HOOKS.filter((hook) => def[hook] !== undefined);
    if (!trusted && hooks.length) console.warn(`[table] object kind ${id}: core-only ${hooks.join(", ")} ignored`);
    /** @type {KindDef["container"] | null} */
    this.container = (trusted && def.container) || null;
    /** @type {KindDef["doubleClick"] | null} */
    this._doubleClick = (trusted && def.doubleClick) || null;
    /** @type {KindDef["accessChanged"] | null} */
    this._accessChanged = (trusted && def.accessChanged) || null;
    /** @type {KindDef["attach"] | null} */
    this.attach = (trusted && typeof def.attach === "function" && def.attach) || null;
    /** Only the GM ever sees it (GM info). */
    this.gmOnly = def.gmOnly === true;
    /** A click on it stays its own on a read-only table. */
    this.readOnlyClick = def.readOnlyClick === true;
    /** @type {KindOffline | null} */
    this.offline = def.offline ?? null;
    const carry = def.carriedByMaps;
    /** @type {KindCarry | null} */
    this.carried = carry === true ? {} : carry || null;
    this.boxData = def.boxData ?? null;
    this.square = def.square === true;
    this.freeResize = def.freeResize === true;
    this.guides = def.guides !== false;
    this.layerFixed = def.layerFixed === true;
    this.toggleHandles = def.handles === "toggle";
    this.sizedByGrid = def.sizedByGrid === true;
    this.portrait = def.portrait === true;
    this.rollsWhenTossed = def.rollsWhenTossed === true;
    /** Who manages the table gets only the kind's own context menu (core). */
    this.ownMenu = trusted && def.ownMenu === true;
    /** The kind's context menu entries (`TableMenu.kindItems`). @type {KindDef["menu"] | null} */
    this.menu = typeof def.menu === "function" ? def.menu : null;
    /** The kind's inspector fieldsets (`Inspector._mountKindFieldsets`). @type {KindDef["inspector"] | null} */
    this.inspector = Array.isArray(def.inspector) ? def.inspector : null;
    /** Edited elsewhere: the inspector hides while one of the kind is selected. */
    this.noInspector = def.inspector === false;
  }

  /** @param {Record<string, any>} data  the object's `data` */
  snaps(data) {
    return (read(this.def.snap, data, this.def) ?? "cell") === "cell";
  }

  /** @param {TableObject} object */
  minSize(object) {
    return read(this.def.minSize, object, this.def) ?? 16;
  }

  /** @param {TableObject} object */
  maxSize(object) {
    return read(this.def.maxSize, object, this.def) ?? Infinity;
  }

  /** @param {TableObject} object */
  fixedSize(object) {
    return read(this.def.fixedSize, object, this.def) === true;
  }

  /** @param {TableObject} object */
  frame(object) {
    return read(this.def.frame, object, this.def) !== false;
  }

  /** @param {Record<string, any>} data */
  widthOnly(data) {
    return this.def.widthOnly?.call(this.def, data) === true;
  }

  /** @param {TableObject} object */
  afterResize(object) {
    return this.def.afterResize?.call(this.def, object) ?? null;
  }

  /**
   * @param {any} table
   * @param {TableObject} object
   * @param {{target: EventTarget | null, clientX: number, clientY: number}} at
   */
  doubleClick(table, object, at) {
    return this._doubleClick?.call(this.def, table, object, at) === true;
  }

  /**
   * @param {any} table
   * @param {TableObject} object
   */
  accessChanged(table, object) {
    this._accessChanged?.call(this.def, table, object);
  }

  /**
   * A drag of the kind's own handle `role` on `object` (`KindDef.dragHandle`), or null.
   * @param {TableObject} object
   * @param {string} role
   * @returns {((at: {x: number, y: number}) => Transform) | null}
   */
  dragHandle(object, role) {
    return this.def.dragHandle?.call(this.def, object, role) ?? null;
  }

  /**
   * The box-local data scaled with the box, or null when there is none or the size stays.
   * @param {Record<string, any>} data
   * @param {number} sx
   * @param {number} sy
   * @returns {Record<string, any> | null}
   */
  scaledData(data, sx, sy) {
    const boxData = this.boxData;
    if (!boxData || (sx === 1 && sy === 1)) return null;
    return boxData.round(boxData.scale(boxData.prepare(data), sx, sy));
  }

  /**
   * The box-local data as it is (to restore or compare after a drag), or null.
   * @param {Record<string, any>} data
   * @returns {Record<string, any> | null}
   */
  boxDataOf(data) {
    if (!this.boxData) return null;
    return Object.fromEntries(this.boxData.keys.map((key) => [key, data[key]]));
  }
}

/**
 * An unknown kind (§7.7): never snapped, the fallback object shows its name and kind
 * (`createObject`; its class isn't imported here, so `TableObject` can resolve kinds).
 */
const FALLBACK = new Kind("", { Class: null, snap: "none" });

/** @type {WeakMap<KindDef, Kind>} */
const kinds = new WeakMap();

/**
 * The kind an object is shown as: its own, or the fallback for an object the server marks
 * `unfit` (its plugin kind refused its data after a version change, §7.7). Its plugin's class,
 * menu, inspector and hooks never see such an object.
 * @param {{kind: string, unfit?: boolean}} data
 * @param {import("../plugins/registry.js").Registries} [from]
 * @returns {Kind}
 */
export function objectKindDef(data, from = registries) {
  return data.unfit ? FALLBACK : kindDef(data.kind, from);
}

/**
 * The kind whose plugin parts (menu entries, inspector fieldsets) `object` takes: its own, none
 * ("") while the server marks it `unfit` (§7.7).
 * @param {{kind: string, data?: {unfit?: boolean}}} object
 * @returns {string}
 */
export function shownKind(object) {
  return object.data?.unfit ? "" : object.kind;
}

/** Whether `objects/registry.js` registered the core kinds. */
let coreRegistered = false;

/** Called by `objects/registry.js` once the core kinds are registered. */
export function coreKindsRegistered() {
  coreRegistered = true;
}

/**
 * The kind of that name, its defaults filled in; unknown kinds get the fallback object. Throws
 * while the core kinds aren't registered: every kind would be unknown, so nothing would snap or
 * be carried along, without a word.
 * @param {string} kind
 * @param {import("../plugins/registry.js").Registries} [from]  where the kinds are registered;
 *   default the page's registries (a test's own, testkit `fakeStore`)
 * @returns {Kind}
 */
export function kindDef(kind, from = registries) {
  if (!coreRegistered) throw new Error("object kinds asked before objects/registry.js registered the core kinds");
  const entry = from.registry("objectKinds").resolve(kind);
  if (!entry) return FALLBACK;
  let found = kinds.get(entry.def);
  if (!found) {
    found = new Kind(entry.id, entry.def, entry.owner, from.trusts(entry.owner));
    kinds.set(entry.def, found);
  }
  return found;
}
