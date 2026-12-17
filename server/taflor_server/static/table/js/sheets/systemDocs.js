// @ts-check
import { ERROR } from "../errorCodes.js";
import { SheetRefusal } from "./refusal.js";

/**
 * The documents of a system's sheet beyond its own (SPEC §7.14, the cap `docs`): it may list,
 * read, change and create documents of its system, when the system's manifest has the permission
 * `documents`.
 *
 * The sheet is untrusted code in a sandbox, and everything here goes over the socket of whoever
 * has it open. The server checks each message like that person's own, so a sheet can do what they
 * can do and no more. This module takes something away from that:
 *
 * - only documents of the sheet's system. The table puts the system into each query and each new
 *   document itself, and it looks at a document's system before it changes one;
 * - no deleting and no access rights: there is no request for either, and one with a field the
 *   table doesn't know is refused;
 * - a document that doesn't exist, one the person can't read and one of another system or game
 *   have the same answer, word for word;
 * - a pace, so that a sheet leaves the socket to the table (`Pace`).
 */

/**
 * Reads and writes a second; what comes faster waits. The further pages of an answer the server cut
 * are no reads of their own: they come one after the other, and each cursor counts once.
 */
export const READS_PER_SECOND = 5;
export const WRITES_PER_SECOND = 5;
/** New documents a minute, and requests that wait for their turn; beyond them `rate.limited`. */
export const CREATES_PER_MINUTE = 60;
export const WAITING_MAX = 20;
/** Queries a page follows: a socket holds 20 subscriptions, and the table needs some itself. */
export const FOLLOWED_MAX = 4;
/** Lists a page has begun and not read to their end; the oldest is dropped. */
const OPEN_LISTS_MAX = 2;

export const DOC_ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
/** A type or subtype, as `common/v1.json` has short names. */
const SHORT_NAME_RE = /^[a-z0-9][a-z0-9-]{0,31}$/;
const NAME_MAX = 200;
const SUBTYPES_MAX = 10;
const IDS_MAX = 200;
const FIELDS_MAX = 20;
const FIELD_LENGTH_MAX = 200;
/** A type with rules of its own: the sheet reads its plugin's state with `doc.get`. */
const PLUGIN_STATE = "plugin-state";

/**
 * @typedef {import("./channel.js").SheetSync} SheetSync
 * @typedef {{type: string, subtype: string, title: string}} CreatableDoc
 * @typedef {Record<string, unknown>} DocQuery  a query of the socket's `doc.subscribe`
 * @typedef {{key: string, queries: DocQuery[], index: number, request: string | null, cursor: string | null, follow: boolean}} OpenList
 */

/**
 * The one answer for a document the sheet can't have, whatever the reason.
 */
export function unknownDocument() {
  return new SheetRefusal(ERROR.objectUnknown, "unknown document");
}

/** @param {string} what */
function invalid(what) {
  return new SheetRefusal(ERROR.payloadInvalid, `invalid ${what}`);
}

function tooMany() {
  return new SheetRefusal(ERROR.rateLimited, "too many requests of this sheet, slow down");
}

/** The refusal for a page that reloaded or closed meanwhile; nobody reads it. */
export function closed() {
  return new SheetRefusal(ERROR.internalError, "the page is gone");
}

/**
 * @param {unknown} value
 * @returns {value is Record<string, unknown>}
 */
function isPlainObject(value) {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

/**
 * An object with no other keys than these.
 * @param {unknown} value
 * @param {string[]} keys
 * @returns {value is Record<string, unknown>}
 */
function hasOnly(value, keys) {
  return isPlainObject(value) && Object.keys(value).every((key) => keys.includes(key));
}

/** @param {unknown} value @returns {value is string} */
function isDocId(value) {
  return typeof value === "string" && DOC_ID_RE.test(value);
}

/** @param {unknown} value @returns {value is string} */
function isType(value) {
  return typeof value === "string" && SHORT_NAME_RE.test(value) && value !== PLUGIN_STATE;
}

/**
 * Whether the document is one of the query's.
 * @param {DocQuery} query
 * @param {Record<string, unknown>} doc
 */
export function matchesQuery(query, doc) {
  return Object.entries(query).every(([key, value]) => key === "ids" ? /** @type {unknown[]} */ (value).includes(doc.id) : doc[key] === value);
}

/** The requests of one frame in time: each waits for its turn, and too many are refused. */
export class Pace {
  /** @param {{window: Pick<Window, "setTimeout" | "clearTimeout">, now: () => number}} options */
  constructor({ window, now }) {
    this._window = window;
    this._now = now;
    /** When the last requests of each kind had their turn, or will have it. @type {Record<"read" | "write", number[]>} */
    this._turns = { read: [], write: [] };
    /** @type {number[]} */
    this._creates = [];
    /** @type {Set<{timer: number, reject: (error: Error) => void}>} */
    this._waiting = new Set();
  }

  /**
   * @param {"read" | "write"} kind
   * @returns {Promise<void>}
   */
  async turn(kind) {
    const now = this._now();
    const turns = this._turns[kind];
    const limit = kind === "read" ? READS_PER_SECOND : WRITES_PER_SECOND;
    const at = turns.length < limit ? now : Math.max(now, turns[turns.length - limit] + 1000);
    if (at > now && this._waiting.size >= WAITING_MAX) throw tooMany();
    turns.push(at);
    if (turns.length > limit) turns.shift();
    if (at <= now) return;
    await new Promise((resolve, reject) => {
      const waiting = { timer: 0, reject };
      waiting.timer = this._window.setTimeout(() => {
        this._waiting.delete(waiting);
        resolve(undefined);
      }, at - now);
      this._waiting.add(waiting);
    });
  }

  /** One more new document, or a refusal: a minute is too long to wait. */
  create() {
    const now = this._now();
    while (this._creates.length && now - this._creates[0] >= 60_000) this._creates.shift();
    if (this._creates.length >= CREATES_PER_MINUTE) throw tooMany();
    this._creates.push(now);
  }

  /** The page is gone: what waits has no turn any more. What it used up still counts. */
  clear() {
    for (const { timer, reject } of this._waiting) {
      this._window.clearTimeout(timer);
      reject(closed());
    }
    this._waiting.clear();
  }
}

/** The documents of `system` for one frame. */
export class SystemDocs {
  /**
   * @param {{system: string, sync: SheetSync, docs: import("./channel.js").DocSet, pace: Pace}} options
   *   `docs`: the frame's set, which knows its own documents and follows the lists
   */
  constructor({ system, sync, docs, pace }) {
    this.system = system;
    this.sync = sync;
    this.docs = docs;
    this.pace = pace;
    /** Documents known to be the system's: a document never changes its system. @type {Set<string>} */
    this._own = new Set();
    /** Lists with more to read, by the cursor the page has. @type {Map<string, OpenList>} */
    this._open = new Map();
    this._cursors = 0;
    /** Counts the pages of the frame: what an old one asked for is let go. */
    this._page = 0;
    /** The last list's end: one at a time, so the subscriptions stay few. @type {Promise<unknown>} */
    this._line = Promise.resolve();
  }

  /**
   * `doc.list`: one page of the documents that match, as the person may read them. An answer is
   * one `doc.subscribe`, so a list of several subtypes has at least as many pages.
   * @param {Record<string, any>} data
   * @param {boolean} mayFollow  whether the page takes `refresh`
   */
  async list(data, mayFollow) {
    const { cursor, follow = false } = data;
    if (typeof follow !== "boolean" || (follow && !mayFollow)) throw invalid("follow");
    const queries = this._queries(data.query);
    const tree = data.fields === undefined ? null : fieldTree(data.fields);
    const key = JSON.stringify([queries, data.fields ?? null, follow]);
    if (cursor !== undefined && typeof cursor !== "string") throw invalid("cursor");
    const page = this._page;
    if (cursor === undefined || !this._open.get(cursor)?.cursor) await this.pace.turn("read");
    const answer = this._line.then(() => {
      if (page !== this._page) throw closed();
      /** @type {OpenList | undefined} */
      const list = cursor === undefined ? { key, queries, index: 0, request: null, cursor: null, follow } : this._open.get(cursor);
      if (list?.key !== key) throw invalid("cursor");
      if (follow && this.docs.followedWith(queries) > FOLLOWED_MAX) {
        throw new SheetRefusal(ERROR.payloadInvalid, `a sheet follows at most ${FOLLOWED_MAX} lists`);
      }
      return this._read(list, cursor, tree);
    });
    this._line = answer.catch(() => {});
    return answer;
  }

  /**
   * The next page of `list`.
   * @param {OpenList} list
   * @param {string | undefined} cursor  the one it was asked for with
   * @param {FieldTree | null} tree  the parts of `data` the page wants, or all
   */
  async _read(list, cursor, tree) {
    const page = this._page;
    const { follow } = list;
    const query = list.queries[list.index];
    const again = list.request ?? (follow ? this.docs.subscription(query) : null);
    const reply = await this._ask({ type: "doc.subscribe", query, ...(list.cursor ? { cursor: list.cursor } : {}) }, again ?? undefined);
    if (reply.type !== "doc.subscribed" || typeof reply.request !== "string") throw refusal(reply);
    const request = reply.request;
    if (page !== this._page) {
      this.sync.send({ type: "doc.unsubscribe", request });
      throw closed();
    }
    if (follow) this.docs.followQuery(query, request);
    const more = typeof reply.cursor === "string" && reply.cursor ? reply.cursor : null;
    if (!more && !follow) this.sync.send({ type: "doc.unsubscribe", request });
    if (cursor !== undefined) this._open.delete(cursor);
    const next = more ? { ...list, request, cursor: more } : { ...list, index: list.index + 1, request: null, cursor: null };
    const docs = [];
    for (const doc of Array.isArray(reply.docs) ? reply.docs : []) {
      if (!isPlainObject(doc) || !matchesQuery(query, doc)) continue;
      this._own.add(String(doc.id));
      if (follow) this.docs.listed(doc, { whole: !tree });
      docs.push(tree ? { ...doc, data: pick(doc.data, tree) } : doc);
    }
    return { docs, cursor: next.index < next.queries.length ? this._keep(next) : null };
  }

  /**
   * The socket's queries for a list's `query`: one per subtype, each with the system.
   * @param {unknown} query
   * @returns {DocQuery[]}
   */
  _queries(query) {
    if (!hasOnly(query, ["type", "subtypes", "ids", "parent"]) || !isType(query.type)) throw invalid("query");
    const { type, subtypes, ids, parent } = query;
    if (subtypes !== undefined && !isList(subtypes, SUBTYPES_MAX, isType)) throw invalid("query");
    if (ids !== undefined && !isList(ids, IDS_MAX, isDocId)) throw invalid("query");
    if (parent !== undefined && !isDocId(parent)) throw invalid("query");
    const common = { system: this.system, type, ...(ids !== undefined ? { ids } : {}), ...(parent !== undefined ? { parent } : {}) };
    return subtypes === undefined ? [common] : /** @type {string[]} */ (subtypes).map((subtype) => ({ ...common, subtype }));
  }

  /**
   * Keep a list that has more, for the cursor the page gets.
   * @param {OpenList} list
   */
  _keep(list) {
    const cursor = `c${(this._cursors += 1)}`;
    this._open.set(cursor, list);
    for (const [old, { request, follow }] of this._open) {
      if (this._open.size <= OPEN_LISTS_MAX) break;
      this._open.delete(old);
      if (request && !follow) this.sync.send({ type: "doc.unsubscribe", request });
    }
    return cursor;
  }

  /**
   * `doc.get` of a document outside the frame's set.
   * @param {string} id
   */
  async get(id) {
    await this.pace.turn("read");
    const reply = await this._ask({ type: "doc.get", id });
    if (reply.type !== "doc.got") throw refusal(reply);
    // The person may read it, but it isn't this sheet's.
    if (reply.doc?.system !== this.system) throw unknownDocument();
    this._own.add(id);
    return reply.doc;
  }

  /**
   * `doc.update` of a document outside the frame's set: its system is known before anything changes.
   * @param {string} id
   * @param {number} base
   * @param {Record<string, unknown>[]} patch
   */
  async update(id, base, patch) {
    const page = this._page;
    await this._require(id);
    await this._writeTurn(page);
    const reply = await this._ask({ type: "doc.update", id, base, patch });
    if (reply.type !== "doc.upserted") throw refusal(reply);
    return reply.doc;
  }

  /**
   * `doc.create`: without `data` it has the subtype's starting data.
   * @param {unknown} doc
   */
  async create(doc) {
    if (!hasOnly(doc, ["type", "subtype", "name", "data", "parent"])) throw invalid("doc");
    const { type, subtype, name, data = {}, parent } = doc;
    const page = this._page;
    if (!isType(type) || !isType(subtype)) throw invalid("doc");
    if (typeof name !== "string" || !name || name.length > NAME_MAX || !isPlainObject(data)) throw invalid("doc");
    if (parent !== undefined) {
      if (!isDocId(parent)) throw invalid("doc");
      await this._require(parent);
      if (page !== this._page) throw closed();
    }
    this.pace.create();
    await this._writeTurn(page);
    const reply = await this._ask({ type: "doc.create", doc: { system: this.system, type, subtype, name, data, ...(parent !== undefined ? { parent } : {}) } });
    if (reply.type !== "doc.upserted") throw refusal(reply);
    this._own.add(String(reply.doc?.id));
    return reply.doc;
  }

  /**
   * Wait for a write's turn, or refuse it when the page that asked for it is gone.
   * @param {number} page
   */
  async _writeTurn(page) {
    if (page === this._page) await this.pace.turn("write");
    if (page !== this._page) throw closed();
  }

  /**
   * Refuse a document that isn't the system's, or that the person can't read.
   * @param {string} id
   */
  async _require(id) {
    if (!this._own.has(id) && !this.docs.owns(id)) await this.get(id);
  }

  /**
   * @param {Record<string, any>} message
   * @param {string} [request]
   */
  async _ask(message, request) {
    try {
      return await this.sync.request(message, request ? { request } : undefined);
    } catch {
      throw new SheetRefusal(ERROR.internalError, "the table got no answer");
    }
  }

  /** The frame loads another page, or it is gone: nothing of the old one goes on. */
  clear() {
    this._page += 1;
    this.pace.clear();
    for (const { request, follow } of this._open.values()) {
      if (request && !follow) this.sync.send({ type: "doc.unsubscribe", request });
    }
    this._open.clear();
    this.docs.unfollow();
  }
}

/**
 * The server's refusal of a request about documents. `object.unknown` has the table's own words,
 * so it can't be told from the table's refusal.
 * @param {Record<string, any>} reply
 */
export function refusal(reply) {
  if (reply.type !== "error" || typeof reply.code !== "string") return new SheetRefusal(ERROR.internalError, "unexpected answer");
  return reply.code === ERROR.objectUnknown ? unknownDocument() : new SheetRefusal(reply.code, String(reply.message ?? ""));
}

/**
 * @param {unknown} value
 * @param {number} max
 * @param {(item: unknown) => boolean} check
 */
function isList(value, max, check) {
  return Array.isArray(value) && value.length > 0 && value.length <= max && value.every(check) && new Set(value).size === value.length;
}

/** The keys of `data` to keep: `true` is everything below. @typedef {Map<string, FieldTree | true>} FieldTree */

/**
 * `fields` (JSON Pointers below `/data`) as a tree.
 * @param {unknown} fields
 * @returns {FieldTree}
 */
function fieldTree(fields) {
  /** @type {FieldTree} */
  const tree = new Map();
  const fits = (/** @type {unknown} */ path) => typeof path === "string" && path.length <= FIELD_LENGTH_MAX && /^\/data(\/([^~/]|~[01])+)+$/.test(path);
  if (!isList(fields, FIELDS_MAX, fits)) throw invalid("fields");
  for (const path of /** @type {string[]} */ (fields)) {
    const keys = path.split("/").slice(2).map((key) => key.replaceAll("~1", "/").replaceAll("~0", "~"));
    let node = tree;
    for (const [index, key] of keys.entries()) {
      const below = node.get(key);
      if (below === true) break;
      if (index === keys.length - 1) node.set(key, true);
      else if (below) node = below;
      else {
        /** @type {FieldTree} */
        const made = new Map();
        node.set(key, made);
        node = made;
      }
    }
  }
  return tree;
}

/**
 * The parts of `value` the tree names; what isn't there is left out. A list is taken whole or not
 * at all.
 * @param {unknown} value
 * @param {FieldTree} tree
 * @returns {Record<string, unknown>}
 */
function pick(value, tree) {
  /** @type {[string, unknown][]} */
  const kept = [];
  if (isPlainObject(value)) {
    for (const [key, below] of tree) {
      if (!Object.hasOwn(value, key)) continue;
      if (below === true) kept.push([key, value[key]]);
      else if (isPlainObject(value[key])) kept.push([key, pick(value[key], below)]);
    }
  }
  return Object.fromEntries(kept);
}
