// @ts-check
import { LABEL_STYLE, NOTE_ALIGNS, NOTE_SIZES, noteFonts, noteInks, notePapers } from "./objects/noteStyles.js";
import { PATH_KIND, PATH_LIMITS } from "./objects/pathData.js";
import { loadIdsUpgrade, upgradeId } from "./idsUpgrade.js";
import { registries } from "./plugins/registry.js";

/** @typedef {"note" | "label" | "path"} LookKind */
/** @typedef {(value: unknown) => boolean} LookCheck */
/**
 * A table's record in storage: the looks, and `v` once its ids are N1's (`LOOKS_VERSION`).
 * @typedef {Partial<Record<LookKind, Record<string, unknown>>> & {v?: number}} StoredLooks
 */

/** The record's ids are `<plugin>:<name>` (N1). A record without it is converted once. */
const LOOKS_VERSION = 3;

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
 * The registry of each look key that holds an id, for the conversion of an old record.
 * @type {Record<LookKind, Record<string, string>>}
 */
const LOOK_REGISTRIES = {
  note: { style: "notePapers", font: "noteFonts" },
  label: { font: "noteFonts", ink: "noteInks" },
  path: { style: "pathStyles", start: "pathMarkers", end: "pathMarkers", motion: "pathMotions" },
};

/**
 * The look the user last gave a note, a text label or a path on this table, for the next one
 * they create: a parchment note makes the next note parchment too. Kept in this browser's localStorage per
 * table; without storage it lasts for the page. Values are checked when read, so a stale
 * entry (a style that no longer exists) is dropped instead of making the server refuse the
 * new object.
 */
export class RememberedLooks {
  /**
   * @param {() => string | number | undefined} tableId  the table's id once the state arrived
   * @param {{loadUpgrade?: () => Promise<import("./idsUpgrade.js").IdsUpgrade>}} [options]
   */
  constructor(tableId, { loadUpgrade = loadIdsUpgrade } = {}) {
    this.tableId = tableId;
    this._loadUpgrade = loadUpgrade;
    /**
     * Looks by table id, read from storage once per table.
     * @type {Map<string, StoredLooks>}
     */
    this._tables = new Map();
    /**
     * The conversion of an old record under way (tests wait for it), or null.
     * @type {Promise<void> | null}
     */
    this.upgrading = null;
  }

  /**
   * The looks of the current table, loaded from storage the first time. A record from before N1
   * is converted in the background: until then `get` drops the old ids it doesn't know.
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
    if (looks.v !== LOOKS_VERSION) {
      if (Object.keys(looks).some(isLookKind)) this._upgrade(id, looks);
      else looks.v = LOOKS_VERSION;
    }
    return looks;
  }

  /**
   * Convert an old record in place (a look remembered meanwhile already has new ids, which the
   * table leaves as they are) and store it. If the table doesn't load, the record stays as it is
   * for the next page.
   * @param {string} id
   * @param {StoredLooks} looks
   */
  _upgrade(id, looks) {
    this.upgrading = this._loadUpgrade().then(
      (table) => {
        for (const kind of /** @type {LookKind[]} */ (Object.keys(LOOK_REGISTRIES))) {
          const look = looks[kind];
          if (!look || typeof look !== "object") continue;
          for (const [key, registry] of Object.entries(LOOK_REGISTRIES[kind])) {
            if (Object.hasOwn(look, key)) look[key] = upgradeId(table, registry, look[key]);
          }
        }
        looks.v = LOOKS_VERSION;
        this._store(id, looks);
      },
      () => {},
    );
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

  /** Read the current table's record now, so an old one is converted before the next new object. */
  load() {
    void this.looks;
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
