// @ts-check
import { ERROR } from "../errorCodes.js";
import { sameSource } from "../objectSource.js";

/**
 * The table's side of the sheet and panel protocol v1 (SPEC §7.14) for one frame: the handshake,
 * the checks on every message, the page's requests and the table's events. The character panel
 * loads this module the first time it opens a frame that speaks the protocol (a plugin's sheet,
 * or a host's sheet with `host.sheets.v1`), so a table that never does loads none of it.
 *
 * - Only messages from the frame's own window count, from its origin: `"null"` for a sandboxed
 *   frame, else the origin of its URL, which has to be the table's or in the allowed list. They
 *   need the envelope `{proto: "taflor-sheet", v: 1, type}`. Anything else is ignored.
 * - `hello` goes out at each load of the frame (a sandboxed frame's with `targetOrigin "*"`: it
 *   carries nothing secret). Until the page answers `ready` only `ready` counts. Without it in
 *   10 s the frame is shown without the protocol, and a late `ready` changes nothing. `auth` is
 *   never sent: no provider of this table hands out sheet tokens, and a sandboxed frame never
 *   gets one.
 * - `roll.request` becomes the socket's `roll` for the frame's own actor (and token), answered
 *   with the `dice.rolled` the table gets. `doc.get` and `doc.update` go over the socket only
 *   for the frame's set (`DocSet`): the document it shows, the documents embedded in it and the
 *   `plugin-state` documents of its plugin. Any other id is refused here, and the server never
 *   hears of it.
 * - `refresh` (throttled), `token.changed` and `theme` go only to a page that listed them in
 *   `ready`. `close` goes to every ready page.
 */

/** @typedef {import("../types.js").SourceRef} SourceRef */

export const PROTO = "taflor-sheet";
export const VERSION = 1;
/** A page that doesn't answer `hello` in this time is shown without the protocol. */
export const READY_TIMEOUT_MS = 10_000;
/** At most one `refresh` and one `token.changed` per frame in this time; more are merged. */
export const EVENT_INTERVAL_MS = 250;
/** The table → page events a page may list in `ready`. */
const CAPS = new Set(["refresh", "token.changed", "theme"]);
/** The sandbox of a plugin's frame: never `allow-same-origin` (§7.14, §10.8). */
export const FRAME_SANDBOX = "allow-scripts allow-forms allow-popups";

const ID_MAX = 64;
const NOTICE_MAX = 300;
const NAME_MAX = 200;
const SPEC_MAX = 200;
const LABEL_MAX = 200;
const DESCRIPTION_MAX = 2000;
const PATCH_MAX = 100;
/** Pages of a cut `doc.subscribed` the set reads at most (500 documents each). */
const SET_PAGES = 10;
const DOC_ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/**
 * A message of the protocol to the page.
 * @param {string} type
 * @param {Record<string, unknown>} [payload]
 */
export function sheetMessage(type, payload = {}) {
  return { ...payload, proto: PROTO, v: VERSION, type };
}

/**
 * Whether `data` has the protocol's envelope.
 * @param {unknown} data
 * @returns {data is {proto: string, v: number, type: string, id?: string} & Record<string, any>}
 */
export function isEnvelope(data) {
  if (!data || typeof data !== "object" || Array.isArray(data)) return false;
  const message = /** @type {Record<string, unknown>} */ (data);
  if (message.proto !== PROTO || message.v !== VERSION || typeof message.type !== "string") return false;
  return message.id === undefined || (typeof message.id === "string" && message.id.length > 0 && message.id.length <= ID_MAX);
}

/**
 * A source reference as the socket takes it (`{provider, kind, id}`, ids as text), or null.
 * @param {unknown} value
 * @returns {SourceRef | null}
 */
function readRef(value) {
  if (!value || typeof value !== "object") return null;
  const { provider, kind, id } = /** @type {Record<string, unknown>} */ (value);
  if (typeof provider !== "string" || !provider || typeof kind !== "string" || !kind) return null;
  if ((typeof id !== "string" || !id) && !Number.isInteger(id)) return null;
  return { provider, kind, id: String(id) };
}

/**
 * An absolute http(s) URL, or null (§7.14 `portrait`).
 * @param {unknown} value
 * @returns {string | null}
 */
function httpUrl(value) {
  if (typeof value !== "string" || !/^https?:\/\//i.test(value)) return null;
  try {
    const { protocol } = new URL(value);
    return protocol === "http:" || protocol === "https:" ? value : null;
  } catch {
    return null;
  }
}

/**
 * @param {unknown} value
 * @returns {value is Record<string, unknown>}
 */
function isPlainObject(value) {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

/**
 * The transport the channel asks: `SyncClient.request` and `send`, and its messages.
 * @typedef {Object} SheetSync
 * @property {(message: Record<string, any>, options?: {request?: string}) => Promise<Record<string, any>>} request
 * @property {(message: Record<string, any>) => boolean} send
 * @property {(event: "message", handler: (message: any) => void) => () => void} on
 */

/**
 * @typedef {Object} SheetChannelOptions
 * @property {HTMLIFrameElement} frame
 * @property {SourceRef} ref  what the frame shows (`hello.ref`)
 * @property {string | null} token  the token it was opened for (`hello.token`)
 * @property {boolean} sandboxed  a plugin's frame: an opaque origin
 * @property {string} url  the page it loads, whose origin a frame that isn't sandboxed has
 * @property {string[]} origins  where an unsandboxed frame's page may come from besides the table's origin
 * @property {string | null} plugin  whose `plugin-state` documents the frame may read
 * @property {SheetSync | null} sync  null: no socket (rolls and documents are refused)
 * @property {() => Set<string>} capabilities  the table's (`state.capabilities`)
 * @property {() => {lang: string, theme: {skin: string, tokens: Record<string, string>}}} context
 * @property {(message: string) => void} [onNotice]
 * @property {() => void} [onKey]  Escape, pressed in the page
 * @property {(portrait: {name: string, image_url: string | null}) => void} [onPortrait]
 * @property {(ref: SourceRef) => void} [onOpen]  open the sheet of an embedded document
 * @property {Window} [window]  where messages arrive (the page's window)
 * @property {() => number} [now]  the clock of the throttle (`performance.now`)
 */

/** One frame's protocol. */
export class SheetChannel {
  /** @param {SheetChannelOptions} options */
  constructor(options) {
    this.options = options;
    this.frame = options.frame;
    this.ref = options.ref;
    this.token = options.token;
    const win = options.window ?? window;
    this._window = win;
    /** The origin the frame's messages come from, `"null"` for a sandboxed one. */
    this.origin = options.sandboxed ? "null" : originOf(options.url, win.location.href);
    /** Whether an unsandboxed frame's origin may talk to the table at all. */
    this._allowed = options.sandboxed || (!!this.origin && (this.origin === win.location.origin || options.origins.includes(this.origin)));
    /** "waiting" for `ready`, "ready", "none" (no answer in time), "closed". @type {"waiting" | "ready" | "none" | "closed"} */
    this.state = "waiting";
    /** Counts the pages the frame loaded: an answer goes only to the page that asked. */
    this.generation = 0;
    /** The events the page handles (`ready.caps`). @type {Set<string>} */
    this.caps = new Set();
    this._timer = 0;
    /** A refresh and a token change waiting for the end of the interval, and when the last went out. */
    this._events = { refresh: /** @type {string | null} */ (null), patch: /** @type {Record<string, unknown> | null} */ (null), last: { refresh: -Infinity, patch: -Infinity }, timer: { refresh: 0, patch: 0 } };
    this.docs = new DocSet({ ref: options.ref, plugin: options.plugin, sync: options.sync });
    this._listener = (/** @type {MessageEvent} */ event) => {
      this.receive(event);
    };
    win.addEventListener("message", this._listener);
  }

  /** Whether the page answered `hello` and speaks the protocol. */
  get isReady() {
    return this.state === "ready";
  }

  /**
   * The frame loaded a page: greet it, and wait for `ready` again. A page that reloads (or a
   * sandboxed frame's next page) starts over: what the old one asked is answered to nobody.
   */
  hello() {
    if (this.state === "closed" || !this._allowed) return;
    this.generation += 1;
    this.state = "waiting";
    this.caps = new Set();
    this._window.clearTimeout(this._timer);
    this._timer = this._window.setTimeout(() => {
      if (this.state === "waiting") this.state = "none";
    }, READY_TIMEOUT_MS);
    const { lang, theme } = this.options.context();
    this._post(sheetMessage("hello", {
      versions: [VERSION],
      origin: this._window.location.origin,
      lang,
      theme,
      ref: this.ref,
      ...(this.token ? { token: this.token } : {}),
    }));
  }

  /**
   * A message of the page's window. Whether it was this frame's.
   * @param {MessageEvent} event
   */
  receive(event) {
    if (this.state === "closed" || !this.frame.contentWindow || event.source !== this.frame.contentWindow) return false;
    if (!this._allowed || event.origin !== this.origin) return false;
    const data = event.data;
    if (!isEnvelope(data)) return false;
    if (this.state === "waiting") {
      if (data.type === "ready") this._ready(data);
      return true;
    }
    if (this.state !== "ready") return true;
    switch (data.type) {
      case "key":
        if (data.key === "Escape") this.options.onKey?.();
        break;
      case "notice":
        if (typeof data.message === "string" && data.message) this.options.onNotice?.(data.message.slice(0, NOTICE_MAX));
        break;
      case "portrait":
        this._portrait(data);
        break;
      case "resize":
        // The panel's frame fills the panel: a page's height changes nothing here.
        break;
      case "open":
        this._open(data);
        break;
      case "roll.request":
        void this._answer(data, () => this._roll(data));
        break;
      case "doc.get":
        void this._answer(data, () => this._docGet(data));
        break;
      case "doc.update":
        void this._answer(data, () => this._docUpdate(data));
        break;
      default:
        break;
    }
    return true;
  }

  /** @param {Record<string, any>} data */
  _ready(data) {
    this._window.clearTimeout(this._timer);
    this.state = "ready";
    this.caps = new Set((Array.isArray(data.caps) ? data.caps : []).filter((cap) => CAPS.has(cap)));
  }

  /** @param {Record<string, any>} data */
  _portrait(data) {
    // Only the frame's own actor, and only a picture on the web.
    const actor = readRef(data.actorRef);
    if (!actor || !sameSource(actor, this.ref)) return;
    this.options.onPortrait?.({ name: typeof data.name === "string" ? data.name.slice(0, NAME_MAX) : "", image_url: httpUrl(data.imageUrl) });
  }

  /** @param {Record<string, any>} data */
  _open(data) {
    const ref = readRef(data.ref);
    if (!ref || ref.provider !== "docs" || ref.kind === "plugin-state" || !this.docs.isEmbedded(ref.id)) return;
    this.options.onOpen?.(ref);
  }

  /**
   * Answer a request with `<type>.result` or `error`; one without an id can't be answered.
   * @param {Record<string, any>} data
   * @param {() => Promise<Record<string, unknown>>} run
   */
  async _answer(data, run) {
    if (typeof data.id !== "string") return;
    const generation = this.generation;
    let answer;
    try {
      answer = sheetMessage(`${data.type}.result`, { ...(await run()), re: data.id });
    } catch (error) {
      const refusal = error instanceof SheetRefusal ? error : new SheetRefusal(ERROR.internalError, "the table could not answer");
      answer = sheetMessage("error", { re: data.id, code: refusal.code, message: refusal.message });
    }
    // A page that reloaded meanwhile asked nothing.
    if (this.generation === generation && this.state === "ready") this._post(answer);
  }

  /**
   * `roll.request` as the socket's `roll`: the frame's own actor and token only.
   * @param {Record<string, any>} data
   */
  async _roll(data) {
    const { spec, label = "", description, context, token } = data;
    if (typeof spec !== "string" || !spec || spec.length > SPEC_MAX) throw invalid("spec");
    if (typeof label !== "string" || label.length > LABEL_MAX) throw invalid("label");
    if (description !== undefined && (typeof description !== "string" || description.length > DESCRIPTION_MAX)) throw invalid("description");
    if (context !== undefined && !isPlainObject(context)) throw invalid("context");
    const actor = readRef(data.actorRef);
    if (!actor || !sameSource(actor, this.ref)) throw new SheetRefusal(ERROR.roleDenied, "a sheet rolls only for its own actor");
    if (token !== undefined && (!this.token || token !== this.token)) throw new SheetRefusal(ERROR.roleDenied, "a sheet rolls only on its own token");
    const sync = this._sync("dice");
    const reply = await ask(sync, {
      type: "roll",
      expression: spec,
      label,
      actor: { provider: this.ref.provider, kind: this.ref.kind, id: String(this.ref.id) },
      ...(token !== undefined ? { token } : {}),
      ...(description ? { description } : {}),
      ...(context !== undefined ? { context } : {}),
    });
    if (reply.type !== "dice.rolled") throw unexpected(reply);
    return { roll: reply };
  }

  /** @param {Record<string, any>} data */
  async _docGet(data) {
    const id = await this._docId(data);
    const reply = await ask(this._sync("docs"), { type: "doc.get", id });
    if (reply.type !== "doc.got") throw unexpected(reply);
    this.docs.learn(reply.doc);
    return { doc: reply.doc };
  }

  /** @param {Record<string, any>} data */
  async _docUpdate(data) {
    const { base, patch } = data;
    if (!Number.isInteger(base) || base < 0) throw invalid("base");
    if (!Array.isArray(patch) || !patch.length || patch.length > PATCH_MAX || !patch.every(isPlainObject)) throw invalid("patch");
    const id = await this._docId(data);
    const reply = await ask(this._sync("docs"), { type: "doc.update", id, base, patch });
    if (reply.type !== "doc.upserted") throw unexpected(reply);
    this.docs.learn(reply.doc);
    return { doc: reply.doc };
  }

  /**
   * The document a request names, if it is in the frame's set: else refused as unknown, without
   * a word to the server about it.
   * @param {Record<string, any>} data
   */
  async _docId(data) {
    const id = data.doc;
    if (typeof id !== "string" || !DOC_ID_RE.test(id)) throw invalid("doc");
    this._sync("docs");
    if (!(await this.docs.allows(id))) throw new SheetRefusal(ERROR.objectUnknown, "unknown document");
    return id;
  }

  /**
   * The socket, when the table has the capability.
   * @param {string} capability
   */
  _sync(capability) {
    const sync = this.options.sync;
    if (!this.options.capabilities().has(capability)) throw new SheetRefusal(ERROR.capabilityMissing, `the table has no ${capability}`);
    if (!sync) throw new SheetRefusal(ERROR.internalError, "the table is not connected");
    return sync;
  }

  /**
   * Something the page shows changed: `refresh`, at most one per interval, the last reason wins.
   * @param {string} reason
   */
  refresh(reason) {
    if (!this.isReady || !this.caps.has("refresh")) return;
    this._events.refresh = reason;
    this._flush("refresh");
  }

  /**
   * The frame's token changed: `token.changed` with its changed fields, merged per interval.
   * @param {Record<string, unknown>} patch
   */
  tokenChanged(patch) {
    if (!this.isReady || !this.caps.has("token.changed") || !this.token) return;
    this._events.patch = { ...this._events.patch, ...patch };
    this._flush("patch");
  }

  /**
   * @param {"refresh" | "patch"} kind
   */
  _flush(kind) {
    const events = this._events;
    if (events.timer[kind]) return;
    const now = (this.options.now ?? (() => performance.now()))();
    const wait = events.last[kind] + EVENT_INTERVAL_MS - now;
    if (wait > 0) {
      events.timer[kind] = this._window.setTimeout(() => {
        events.timer[kind] = 0;
        this._flush(kind);
      }, wait);
      return;
    }
    events.last[kind] = now;
    if (kind === "refresh" && events.refresh !== null) {
      this._post(sheetMessage("refresh", { reason: events.refresh }));
      events.refresh = null;
    } else if (kind === "patch" && events.patch) {
      this._post(sheetMessage("token.changed", { id: this.token, patch: events.patch }));
      events.patch = null;
    }
  }

  /**
   * The table's skin changed.
   * @param {{skin: string, tokens: Record<string, string>}} theme
   */
  theme(theme) {
    if (this.isReady && this.caps.has("theme")) this._post(sheetMessage("theme", theme));
  }

  /** The table closed the sheet (the panel slid out, another sheet took its place). */
  close() {
    if (this.isReady) this._post(sheetMessage("close"));
  }

  /** The frame is gone: nothing more is sent or taken, its documents are let go. */
  dispose() {
    if (this.state === "closed") return;
    this.state = "closed";
    this._window.clearTimeout(this._timer);
    this._window.clearTimeout(this._events.timer.refresh);
    this._window.clearTimeout(this._events.timer.patch);
    this._window.removeEventListener("message", this._listener);
    this.docs.dispose();
  }

  /**
   * To the page: to its origin, a sandboxed one's with `"*"` (its origin is opaque).
   * @param {Record<string, unknown>} message
   */
  _post(message) {
    this.frame.contentWindow?.postMessage(message, this.options.sandboxed ? "*" : this.origin);
  }
}

/** A refusal the table answers a page's request with (`error {re, code, message}`). */
export class SheetRefusal extends Error {
  /**
   * @param {string} code
   * @param {string} message
   */
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

/** @param {string} field */
function invalid(field) {
  return new SheetRefusal(ERROR.payloadInvalid, `invalid ${field}`);
}

/**
 * The server's refusal as the page's, or a reply of the wrong type.
 * @param {Record<string, any>} reply
 */
function unexpected(reply) {
  if (reply.type === "error") return new SheetRefusal(String(reply.code || ERROR.internalError), String(reply.message || ""));
  return new SheetRefusal(ERROR.internalError, "unexpected answer");
}

/**
 * A socket request; a lost or missing answer is the table's error.
 * @param {SheetSync} sync
 * @param {Record<string, any>} message
 */
async function ask(sync, message) {
  try {
    return await sync.request(message);
  } catch {
    throw new SheetRefusal(ERROR.internalError, "the table got no answer");
  }
}

/**
 * The origin of a frame's URL, or "" for one that has none.
 * @param {string} url
 * @param {string} base
 */
function originOf(url, base) {
  try {
    const origin = new URL(url, base).origin;
    return origin === "null" ? "" : origin;
  } catch {
    return "";
  }
}

/**
 * The documents a frame may read and change through the table (§7.14): the document it shows
 * (a `docs` reference), the documents embedded in it, and the `plugin-state` documents of the
 * sheet's own plugin. Which documents those are the table learns from one subscription each,
 * made at the first request for any other document and kept while the frame lives; changes
 * the socket brings (`doc.upserted`, `doc.deleted`) keep the set current.
 */
export class DocSet {
  /**
   * @param {{ref: SourceRef, plugin: string | null, sync: SheetSync | null}} options
   */
  constructor({ ref, plugin, sync }) {
    /** The document the frame shows, or null for a frame of another provider. */
    this.root = ref.provider === "docs" && DOC_ID_RE.test(String(ref.id)) ? String(ref.id) : null;
    this.plugin = plugin;
    this.sync = sync;
    /** @type {Set<string>} documents embedded in the root, at any depth */
    this.embedded = new Set();
    /** @type {Set<string>} the plugin's `plugin-state` documents */
    this.state = new Set();
    /** @type {Promise<void> | null} */
    this._loading = null;
    /** @type {string[]} the requests of the subscriptions, for `doc.unsubscribe` */
    this._subscriptions = [];
    this._disposed = false;
    this._off = sync?.on("message", (message) => this._message(message)) ?? (() => {});
  }

  /**
   * Whether the frame may ask for this document.
   * @param {string} id
   */
  async allows(id) {
    if (id === this.root) return true;
    if (this.embedded.has(id) || this.state.has(id)) return true;
    await this.load();
    return this.embedded.has(id) || this.state.has(id);
  }

  /** @param {string} id */
  isEmbedded(id) {
    return this.embedded.has(id);
  }

  /** Subscribe once to the documents the set is made of. */
  load() {
    this._loading ??= this._subscribe();
    return this._loading;
  }

  async _subscribe() {
    const sync = this.sync;
    if (!sync) return;
    /** @type {Record<string, string>[]} */
    const queries = [];
    if (this.root) queries.push({ parent: this.root });
    if (this.plugin) queries.push({ system: this.plugin, type: "plugin-state" });
    await Promise.all(queries.map(async (query) => {
      let reply;
      try {
        reply = await sync.request({ type: "doc.subscribe", query });
      } catch {
        return;
      }
      const request = typeof reply.request === "string" ? reply.request : null;
      if (reply.type !== "doc.subscribed" || !request) return;
      if (this._disposed) {
        sync.send({ type: "doc.unsubscribe", request });
        return;
      }
      this._subscriptions.push(request);
      for (let page = 1; ; page += 1) {
        for (const doc of Array.isArray(reply.docs) ? reply.docs : []) this.learn(doc);
        if (!reply.cursor || page >= SET_PAGES) break;
        try {
          reply = await sync.request({ type: "doc.subscribe", query, cursor: reply.cursor }, { request });
        } catch {
          break;
        }
        if (reply.type !== "doc.subscribed") break;
      }
    }));
  }

  /**
   * A document the socket brought: in the set if its parent is, or if it is the plugin's state.
   * @param {unknown} doc
   */
  learn(doc) {
    if (!isPlainObject(doc) || typeof doc.id !== "string") return;
    if (this.plugin && doc.system === this.plugin && doc.type === "plugin-state") this.state.add(doc.id);
    const parent = doc.parent;
    if (typeof parent === "string" && (parent === this.root || this.embedded.has(parent)) && doc.id !== this.root) this.embedded.add(doc.id);
  }

  /** @param {Record<string, any>} message */
  _message(message) {
    if (message?.type === "doc.upserted" || message?.type === "doc.got") this.learn(message.doc);
    else if (message?.type === "doc.deleted" && typeof message.id === "string") {
      this.embedded.delete(message.id);
      this.state.delete(message.id);
    }
  }

  dispose() {
    this._disposed = true;
    this._off();
    for (const request of this._subscriptions.splice(0)) this.sync?.send({ type: "doc.unsubscribe", request });
  }
}
