// @ts-check
import { LABEL_STYLE, NOTE_ALIGNS, NOTE_SIZES, noteFonts, noteInks, notePapers } from "./objects/noteStyles.js";
import { PATH_KIND, PATH_LIMITS } from "./objects/pathData.js";
import { registries } from "./plugins/registry.js";

/** @typedef {"note" | "label" | "path"} LookKind */
/** @typedef {(value: unknown) => boolean} LookCheck */
/**
 * A table's record in storage: the looks by kind. A record from before N1 may hold a `v` and old
 * bare ids. Readers keep no aliases (SPEC §7.11): `get` drops an id that names nothing now.
 * @typedef {Partial<Record<LookKind, Record<string, unknown>>>} StoredLooks
 */

/** A path's look is kept as `path`, its kind's short name (the records predate the kind id). */
const LOOK_OF_KIND = /** @type {Record<string, LookKind>} */ ({ [PATH_KIND]: "path" });

const COLOR = /^#[0-9a-f]{6}$/i;

/**
 * @param {Record<string, unknown>} registry
 * @returns {(value: unknown) => boolean}
 */
const oneOf = (registry) => (value) => typeof value === "string" && Object.hasOwn(registry, value);
/**
 * One of a registry's ids, asked when the look is read (a plugin may register later).
 * @param {() => {has: (id: string) => boolean}} registry
 * @returns {LookCheck}
 */
const registered = (registry) => (value) => typeof value === "string" && registry().has(value);
const paper = registered(notePapers);
/**
 * @param {number} min
 * @param {number} max
 * @returns {(value: unknown) => boolean}
 */
const between = (min, max) => (value) => typeof value === "number" && Number.isFinite(value) && value >= min && value <= max;
/** @param {unknown} value */
const color = (value) => typeof value === "string" && COLOR.test(value);

/**
 * The style keys of each kind's `data` that are remembered, each with its check. Text, name,
 * nodes and geometry never are. Text labels (notes of the style `label`) keep a look of their
 * own: a paper's never names that style, a label's has no paper and no paper colour.
 * @type {Record<LookKind, Record<string, LookCheck>>}
 */
const LOOK_KEYS = {
  note: {
    style: (value) => value !== LABEL_STYLE && paper(value),
    font: registered(noteFonts),
    size: oneOf(NOTE_SIZES),
    align: oneOf(NOTE_ALIGNS),
    color,
  },
  label: {
    font: registered(noteFonts),
    size: oneOf(NOTE_SIZES),
    align: oneOf(NOTE_ALIGNS),
    ink: registered(noteInks),
  },
  path: {
    style: registered(() => registries.registry("pathStyles")),
    color,
    width: between(PATH_LIMITS.minWidth, PATH_LIMITS.maxWidth),
    spacing: between(PATH_LIMITS.minSpacing, PATH_LIMITS.maxSpacing),
    opacity: between(PATH_LIMITS.minOpacity, PATH_LIMITS.maxOpacity),
    start: registered(() => registries.registry("pathMarkers")),
    end: registered(() => registries.registry("pathMarkers")),
    label_side: (value) => value === "above" || value === "below",
    motion: registered(() => registries.registry("pathMotions")),
    motion_speed: between(PATH_LIMITS.minMotionSpeed, PATH_LIMITS.maxMotionSpeed),
  },
};

/**
 * The look the user last gave a note, a text label or a path on this table, for the next one
 * they create: a parchment note makes the next note parchment too. Kept in this browser's localStorage per
 * table; without storage it lasts for the page. Values are checked when read, so a stale
 * entry (a style that no longer exists) is dropped instead of making the server refuse the
 * new object.
 */
export class RememberedLooks {
  /** @param {() => string | number | undefined} tableId  the table's id once the state arrived */
  constructor(tableId) {
    this.tableId = tableId;
    /**
     * Looks by table id, read from storage once per table.
     * @type {Map<string, StoredLooks>}
     */
    this._tables = new Map();
  }

  /**
   * The looks of the current table, loaded from storage the first time.
   * @returns {StoredLooks}
   */
  get looks() {
    const id = String(this.tableId() ?? "");
    const known = this._tables.get(id);
    if (known) return known;
    /** @type {StoredLooks} */
    let looks = {};
    try {
      const stored = JSON.parse(localStorage.getItem(this._key(id)) || "{}");
      if (stored && typeof stored === "object") looks = stored;
    } catch {
      // unreadable or unavailable: start without remembered looks
    }
    this._tables.set(id, looks);
    return looks;
  }

  /**
   * @param {string} id
   * @param {StoredLooks} looks
   */
  _store(id, looks) {
    try {
      localStorage.setItem(this._key(id), JSON.stringify(looks));
    } catch {
      // storage unavailable: the look lasts for this page only
    }
  }

  /** @param {string} id */
  _key(id) {
    return `table.looks.${id}`;
  }

  /**
   * Remember the style keys of a change the user made to an object of `kind`.
   * @param {string} kind  a look (`note`, `label`) or the object's kind; other kinds are ignored
   * @param {Record<string, unknown> | undefined} data  the change's `data`
   */
  remember(kind, data) {
    kind = LOOK_OF_KIND[kind] ?? kind;
    if (!isLookKind(kind) || !data) return;
    const changed = Object.entries(data).filter(([key]) => Object.hasOwn(LOOK_KEYS[kind], key));
    if (!changed.length) return;
    const looks = this.looks;
    looks[kind] = { ...looks[kind], ...Object.fromEntries(changed) };
    this._store(String(this.tableId() ?? ""), looks);
  }

  /**
   * The remembered, still valid look for a new object of `kind`.
   * @param {LookKind | typeof PATH_KIND} kind  a look, or the path kind for `path`
   * @returns {Record<string, unknown>}
   */
  get(kind) {
    kind = LOOK_OF_KIND[kind] ?? kind;
    if (!isLookKind(kind)) return {};
    const look = this.looks[kind];
    if (!look || typeof look !== "object") return {};
    const checks = LOOK_KEYS[kind];
    return Object.fromEntries(
      Object.entries(look)
        .filter(([key, value]) => Object.hasOwn(checks, key) && checks[key](value)),
    );
  }
}

/**
 * @param {string} kind
 * @returns {kind is LookKind}
 */
function isLookKind(kind) {
  return Object.hasOwn(LOOK_KEYS, kind);
}
