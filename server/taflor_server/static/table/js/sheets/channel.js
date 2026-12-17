// @ts-check
import { ERROR } from "../errorCodes.js";
import { sameSource } from "../objectSource.js";
import { ContentQueue, readContent } from "./content.js";
import { SheetRefusal } from "./refusal.js";
import { closed, DOC_ID_RE, matchesQuery, Pace, refusal, SystemDocs, unknownDocument } from "./systemDocs.js";

export { contentPacks } from "./content.js";
export { SheetRefusal } from "./refusal.js";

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
 * - A system's sheet whose manifest has the permission `documents` gets the cap `docs`: the other
 *   documents of its system too, with `doc.list` and `doc.create` (`systemDocs.js`).
 * - `content.get` reads a file of a content pack of `hello.content` (`content.js`). Only the
 *   sheets of the game's system get packs; `hello.caps` names `content` where they do. A page
 *   downloads two files at a time, and its downloads end when it reloads or the frame closes.
 * - `refresh` (throttled), `token.changed` and `theme` go only to a page that listed them in
 *   `ready`. `close` goes to every ready page.
 * - A page that listed `refresh` hears of every change of its set's documents: the channel
 *   subscribes to them and compares their revisions with those the page has (`DocSet`), so the
 *   page's own writes bring none.
 */

/** @typedef {import("../types.js").SourceRef} SourceRef */

export const PROTO = "taflor-sheet";
export const VERSION = 1;
/** A page that doesn't answer `hello` in this time is shown without the protocol. */
export const READY_TIMEOUT_MS = 10_000;
/** At most one `refresh` and one `token.changed` per frame in this time; more are merged. */
export const EVENT_INTERVAL_MS = 250;
/**
 * The subscriptions behind `refresh` start this long after `ready`: the server takes 10 document
 * reads a second per socket, and the page's own first reads come first. What changes meanwhile
 * isn't missed, since the subscription's answer has each document's revision.
 */
export const FOLLOW_DELAY_MS = 1000;
/**
 * How long a sheet's roll waits for the server. The server answers every roll, with the dice or a
 * refusal, and a lost connection ends the wait early. So a late answer only means that something
 * is busy, such as this page with its first 3D dice, and the roll may have happened.
 * `taflor-sheet.js` waits a little longer than this.
 */
export const ROLL_TIMEOUT_MS = 120_000;
/** A failed subscription is tried again after this long, then after twice as long each time. */
const FOLLOW_RETRY_MS = 2000;
const FOLLOW_RETRY_MAX_MS = 60_000;
/**
 * A changed document waits this long before its `refresh`: the answer to the page's own write is
 * the page's by then, and changes that come together are one.
 */
export const SETTLE_MS = 50;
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
/** Pages of a cut `doc.subscribed` the set reads at most (500 documents or 256 KiB each). */
const SET_PAGES = 160;
/** A `refresh` names the changed documents, up to this many. */
const REFRESH_DOCS_MAX = 200;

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
 * @property {(message: Record<string, any>, options?: {request?: string, timeout?: number}) => Promise<Record<string, any>>} request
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
 * @property {import("./content.js").ContentPack[] | null} [content]  the packs of `hello.content`;
 *   null or absent: the frame gets none and `content.get` is refused
 * @property {{gm: boolean, creatable: import("./systemDocs.js").CreatableDoc[]} | null} [documents]
 *   for a sheet that may use the other documents of its system (`plugin`): whether the user is a
 *   game master, who reads all of them, and the subtypes they may create; null or absent: the frame has its own documents only
 * @property {typeof fetch} [fetch]  how `content.get` reads a file (the page's `fetch`)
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
    /** The loaded page's `content.get` requests. */
    this._files = new ContentQueue();
    this.docs = new DocSet({
      ref: options.ref,
      plugin: options.plugin,
      sync: options.sync,
      onChange: () => this._docsChanged(),
      onReconnect: () => this._follow({ again: true }),
    });
    /** The other documents of the system, for a sheet that may use them. */
    this.system = options.documents && options.plugin && options.sync
      ? new SystemDocs({
          system: options.plugin,
          sync: options.sync,
          docs: this.docs,
          pace: new Pace({ window: win, now: options.now ?? (() => performance.now()) }),
        })
      : null;
    this._followTimer = 0;
    this._settleTimer = 0;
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
    this.docs.forget();
    this.system?.clear();
    this._files.close();
    this._files = new ContentQueue();
    this._window.clearTimeout(this._followTimer);
    this._window.clearTimeout(this._timer);
    this._timer = this._window.setTimeout(() => {
      if (this.state === "waiting") this.state = "none";
    }, READY_TIMEOUT_MS);
    const { lang, theme } = this.options.context();
    const { content, documents } = this.options;
    const docs = this._offersDocs;
    this._post(sheetMessage("hello", {
      versions: [VERSION],
      origin: this._window.location.origin,
      lang,
      theme,
      ref: this.ref,
      ...(this.token ? { token: this.token } : {}),
      ...(content || docs ? { caps: [...(content ? ["content"] : []), ...(docs ? ["docs"] : [])] } : {}),
      ...(content ? { content: content.map(({ id, version, title }) => ({ id, version, title })) } : {}),
      ...(docs && documents ? { docs: { gm: documents.gm, creatable: documents.creatable.map(({ type, subtype, title }) => ({ type, subtype, title })) } } : {}),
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
      case "doc.list":
        void this._answer(data, () => this._docList(data));
        break;
      case "doc.create":
        void this._answer(data, () => this._docCreate(data));
        break;
      case "content.get":
        void this._answer(data, () => this._contentGet(data));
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
    if (this._follows) this._followTimer = this._window.setTimeout(() => void this._follow(), FOLLOW_DELAY_MS);
  }

  /** Whether the page gets at the other documents of its system (the cap `docs`). */
  get _offersDocs() {
    return !!this.system && this.options.capabilities().has("docs");
  }

  /** Whether the page hears of its documents' changes. */
  get _follows() {
    return this.isReady && this.caps.has("refresh") && this.options.capabilities().has("docs") && !!this.options.sync && !this.docs.isEmpty;
  }

  /**
   * Subscribe to the documents of the frame's set, and try again later what fails (too many
   * reads, no connection). `again`: the connection was lost, and with it the subscriptions and
   * whatever changed meanwhile, so the page reads once more when they are back.
   * @param {{again?: boolean, wait?: number}} [options]
   */
  async _follow({ again = false, wait = FOLLOW_RETRY_MS } = {}) {
    this._window.clearTimeout(this._followTimer);
    if (!this._follows) return;
    const generation = this.generation;
    const complete = await this.docs.follow();
    if (this.generation !== generation || !this._follows) return;
    if (complete) {
      if (again) this.refresh("reconnect");
      return;
    }
    this._window.clearTimeout(this._followTimer);
    this._followTimer = this._window.setTimeout(() => void this._follow({ again, wait: Math.min(wait * 2, FOLLOW_RETRY_MAX_MS) }), wait);
  }

  /** A document of the set changed: `refresh` in a moment, unless the page has it by then. */
  _docsChanged() {
    if (this._settleTimer || !this._follows) return;
    this._settleTimer = this._window.setTimeout(() => {
      this._settleTimer = 0;
      if (this._follows) this._flush("refresh");
    }, SETTLE_MS);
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
    if (this.generation !== generation || this.state !== "ready") return;
    // What the page has now needs no `refresh`.
    this.docs.given(/** @type {Record<string, any>} */ (answer).doc);
    const file = /** @type {Record<string, any>} */ (answer).data;
    this._post(answer, file instanceof ArrayBuffer ? [file] : []);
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
    }, { timeout: ROLL_TIMEOUT_MS });
    if (reply.type !== "dice.rolled") throw unexpected(reply);
    return { roll: reply };
  }

  /** @param {Record<string, any>} data */
  async _docGet(data) {
    const { id, system } = await this._docId(data);
    if (system) return { doc: await system.get(id) };
    const reply = await ask(this._sync("docs"), { type: "doc.get", id });
    if (reply.type !== "doc.got") throw refusal(reply);
    this.docs.learn(reply.doc);
    return { doc: reply.doc };
  }

  /** @param {Record<string, any>} data */
  async _docUpdate(data) {
    const { base, patch } = data;
    if (!Number.isInteger(base) || base < 0) throw invalid("base");
    if (!Array.isArray(patch) || !patch.length || patch.length > PATCH_MAX || !patch.every(isPlainObject)) throw invalid("patch");
    const { id, system } = await this._docId(data);
    if (system) return { doc: await system.update(id, base, patch) };
    const reply = await ask(this._sync("docs"), { type: "doc.update", id, base, patch });
    if (reply.type !== "doc.upserted") throw refusal(reply);
    this.docs.learn(reply.doc);
    return { doc: reply.doc };
  }

  /** @param {Record<string, any>} data */
  _docList(data) {
    return this._system().list(data, this.caps.has("refresh"));
  }

  /** @param {Record<string, any>} data */
  async _docCreate(data) {
    const doc = await this._system().create(data.doc);
    this.docs.learn(doc);
    return { doc };
  }

  /** The other documents of the system, for a frame that was offered them. */
  _system() {
    if (!this.system || !this._offersDocs) throw new SheetRefusal(ERROR.capabilityMissing, "the table has no documents of the system for this sheet");
    return this.system;
  }

  /**
   * A file of one of the packs of `hello.content`, as its bytes.
   * @param {Record<string, any>} data
   */
  async _contentGet(data) {
    const { plugin, path } = data;
    const packs = this.options.content;
    if (!packs) throw new SheetRefusal(ERROR.capabilityMissing, "the table has no content packs for this sheet");
    const win = this._window;
    const bytes = await this._files.run((signal) => readContent(packs, { plugin, path }, {
      page: win.location.href,
      fetch: this.options.fetch ?? ((url, init) => win.fetch(url, init)),
      signal,
    }));
    return { plugin, path, data: bytes };
  }

  /**
   * The document a request names: in the frame's set, or with `system` one it may ask the
   * system's documents for. Else refused as unknown, without a word to the server about it.
   * @param {Record<string, any>} data
   * @returns {Promise<{id: string, system: SystemDocs | null}>}
   */
  async _docId(data) {
    const id = data.doc;
    if (typeof id !== "string" || !DOC_ID_RE.test(id)) throw invalid("doc");
    this._sync("docs");
    const generation = this.generation;
    if (await this.docs.allows(id)) return { id, system: null };
    if (!this._offersDocs) throw unknownDocument();
    // The page went while its own documents were loading: nothing it asked of the others goes out.
    if (this.generation !== generation || this.state !== "ready") throw closed();
    return { id, system: this.system };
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
    if (kind === "refresh" && events.refresh === null && !this.docs.hasChanges()) return;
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
    if (kind === "refresh") {
      const docs = this.docs.announced();
      // Which documents changed, when that is all there is to say.
      const named = events.refresh === null && docs.length <= REFRESH_DOCS_MAX;
      this._post(sheetMessage("refresh", { reason: events.refresh ?? "document", ...(named ? { docs } : {}) }));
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

  /** The frame is gone: nothing more is sent or taken, its documents are let go, its downloads end. */
  dispose() {
    if (this.state === "closed") return;
    this.state = "closed";
    this._window.clearTimeout(this._timer);
    this._window.clearTimeout(this._followTimer);
    this._window.clearTimeout(this._settleTimer);
    this._window.clearTimeout(this._events.timer.refresh);
    this._window.clearTimeout(this._events.timer.patch);
    this._window.removeEventListener("message", this._listener);
    this.system?.clear();
    this.docs.dispose();
    this._files.close();
  }

  /**
   * To the page: to its origin, a sandboxed one's with `"*"` (its origin is opaque).
   * @param {Record<string, unknown>} message
   * @param {Transferable[]} [transfer]  moved to the page instead of copied
   */
  _post(message, transfer = []) {
    this.frame.contentWindow?.postMessage(message, this.options.sandboxed ? "*" : this.origin, transfer);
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
 * @param {{timeout?: number}} [options]
 */
async function ask(sync, message, options) {
  try {
    return await sync.request(message, options);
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
 *
 * For a page that wants `refresh` the set also follows its documents (`follow`): with a
 * subscription to the document itself, since the server sends changes only to subscribers. It
 * keeps the revision of each document the page has (`given`, or a `refresh` told it of), and a
 * newer one is a change the page doesn't know. Any message with a document counts, because the
 * server doesn't repeat a revision it has sent to this socket already, whoever asked for it.
 *
 * Lists of other documents that the page follows (`systemDocs.js`) are watched the same way
 * (`followQuery`). Their documents aren't the frame's own.
 */
export class DocSet {
  /**
   * @param {{ref: SourceRef, plugin: string | null, sync: SheetSync | null,
   *   onChange?: () => void, onReconnect?: () => void}} options
   */
  constructor({ ref, plugin, sync, onChange, onReconnect }) {
    /** The document the frame shows, or null for a frame of another provider. */
    this.root = ref.provider === "docs" && DOC_ID_RE.test(String(ref.id)) ? String(ref.id) : null;
    this.plugin = plugin;
    this.sync = sync;
    this._onChange = onChange;
    this._onReconnect = onReconnect;
    /** @type {Set<string>} documents embedded in the root, at any depth */
    this.embedded = new Set();
    /** @type {Set<string>} the plugin's `plugin-state` documents */
    this.state = new Set();
    /** Whether the page wants to hear of changes (`follow`). */
    this._following = false;
    /** @type {Map<string, number>} the revision of each document that the page needs no news of */
    this._known = new Map();
    /** @type {Map<string, number>} what changed since, by document: its revision, `Infinity` once it is gone */
    this._changed = new Map();
    /** @type {Map<string, Record<string, unknown>>} the queries the page follows, by their JSON */
    this._lists = new Map();
    /** @type {Set<string>} the documents of those lists */
    this._listed = new Set();
    /** @type {Promise<void> | null} */
    this._loading = null;
    /** @type {Map<string, string>} the subscriptions, by query (as JSON): their requests, for `doc.unsubscribe` */
    this._subscriptions = new Map();
    this._disposed = false;
    this._off = sync?.on("message", (message) => this._message(message)) ?? (() => {});
  }

  /** Whether the frame has no documents at all (a host's sheet of its own source). */
  get isEmpty() {
    return !this.root && !this.plugin;
  }

  /**
   * Whether the frame may ask for this document.
   * @param {string} id
   */
  async allows(id) {
    if (this.owns(id)) return true;
    await this.load();
    return this.owns(id);
  }

  /** Whether the document is known to be one of the frame's own. @param {string} id */
  owns(id) {
    return id === this.root || this.embedded.has(id) || this.state.has(id);
  }

  /** @param {string} id */
  isEmbedded(id) {
    return this.embedded.has(id);
  }

  /**
   * Subscribe to the set's documents, the one the frame shows included.
   * @returns {Promise<boolean>} whether every subscription stands
   */
  async follow() {
    this._following = true;
    // A load under way may have started without the document itself.
    if (this._loading) await this._loading;
    await this.load();
    return !this._missing().length;
  }

  /**
   * How many queries the page would follow with these too.
   * @param {Record<string, unknown>[]} queries
   */
  followedWith(queries) {
    return new Set([...this._lists.keys(), ...queries.map((query) => JSON.stringify(query))]).size;
  }

  /**
   * The subscription to a query that stands already.
   * @param {Record<string, unknown>} query
   */
  subscription(query) {
    return this._subscriptions.get(JSON.stringify(query)) ?? null;
  }

  /**
   * The page follows a list's query from now on, whose subscription is `request`.
   * @param {Record<string, unknown>} query
   * @param {string} request
   */
  followQuery(query, request) {
    const key = JSON.stringify(query);
    this._following = true;
    this._lists.set(key, query);
    this._subscriptions.set(key, request);
  }

  /**
   * The page got this document in a list it follows.
   * @param {Record<string, unknown>} doc
   * @param {{whole: boolean}} options  whether with all of its data: else a change of it that is
   *   no news for the list may be news for what the page read before
   */
  listed(doc, { whole }) {
    const id = String(doc.id);
    this._listed.add(id);
    if (whole || !this._known.has(id)) this.given(doc);
  }

  /** The page follows no list any more. */
  unfollow() {
    for (const key of this._lists.keys()) {
      const request = this._subscriptions.get(key);
      if (request) this.sync?.send({ type: "doc.unsubscribe", request });
      this._subscriptions.delete(key);
    }
    this._lists.clear();
    this._listed.clear();
  }

  /** The queries of the set's subscriptions, the followed lists' among them. */
  _queries() {
    /** @type {Record<string, unknown>[]} */
    const queries = [];
    if (this.root && this._following) queries.push({ ids: [this.root] });
    if (this.root) queries.push({ parent: this.root });
    if (this.plugin) queries.push({ system: this.plugin, type: "plugin-state" });
    return [...queries, ...this._lists.values()];
  }

  /** Those that don't stand yet. */
  _missing() {
    return this._queries().filter((query) => !this._subscriptions.has(JSON.stringify(query)));
  }

  /** Make the subscriptions that are missing. One that failed is tried again at the next call. */
  load() {
    if (this._loading) return this._loading;
    const missing = this._missing();
    if (!missing.length) return Promise.resolve();
    const loading = Promise.all(missing.map((query) => this._subscribe(query))).then(() => {
      if (this._loading === loading) this._loading = null;
    });
    this._loading = loading;
    return loading;
  }

  /** @param {Record<string, unknown>} query */
  async _subscribe(query) {
    const sync = this.sync;
    if (!sync) return;
    let reply;
    try {
      reply = await sync.request({ type: "doc.subscribe", query });
    } catch {
      return;
    }
    const request = typeof reply.request === "string" ? reply.request : null;
    if (reply.type !== "doc.subscribed" || !request) return;
    const key = JSON.stringify(query);
    // The frame is gone, or it follows the list no more, or the list was read again meanwhile.
    if (this._disposed || this._subscriptions.has(key) || !this._queries().some((wanted) => JSON.stringify(wanted) === key)) {
      sync.send({ type: "doc.unsubscribe", request });
      return;
    }
    this._subscriptions.set(key, request);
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
  }

  /**
   * A document the socket brought: in the set if its parent is, or if it is the plugin's state.
   * @param {unknown} doc
   * @param {{changed?: boolean}} [options]  `changed`: the message says the document changed, so
   *   one the page never heard of is news too
   */
  learn(doc, { changed = false } = {}) {
    if (!isPlainObject(doc) || typeof doc.id !== "string") return;
    if (this.plugin && doc.system === this.plugin && doc.type === "plugin-state") this.state.add(doc.id);
    const parent = doc.parent;
    if (typeof parent === "string" && (parent === this.root || this.embedded.has(parent)) && doc.id !== this.root) this.embedded.add(doc.id);
    if (!this._listed.has(doc.id) && [...this._lists.values()].some((query) => matchesQuery(query, doc))) this._listed.add(doc.id);
    if (!this._following || typeof doc.revision !== "number" || !this._hears(doc.id)) return;
    const known = this._known.get(doc.id);
    if (known === undefined && !changed) this._known.set(doc.id, doc.revision);
    else if (known === undefined || doc.revision > known) this._change(doc.id, doc.revision);
  }

  /**
   * @param {string} id
   * @param {number} revision
   */
  _change(id, revision) {
    this._changed.set(id, revision);
    this._onChange?.();
  }

  /**
   * The page got this document as the answer to its own request.
   * @param {unknown} doc
   */
  given(doc) {
    if (!isPlainObject(doc) || typeof doc.id !== "string" || typeof doc.revision !== "number") return;
    this._known.set(doc.id, Math.max(doc.revision, this._known.get(doc.id) ?? 0));
  }

  /** Whether a document changed that the page doesn't have as it is now. */
  hasChanges() {
    for (const [id, revision] of this._changed) {
      if (revision <= (this._known.get(id) ?? -1)) this._changed.delete(id);
    }
    return this._changed.size > 0;
  }

  /** Whether the page hears of this document's changes. @param {string} id */
  _hears(id) {
    return this.owns(id) || this._listed.has(id);
  }

  /**
   * The page was told to read again: what changed so far is no news any more.
   * @returns {string[]} the documents that changed
   */
  announced() {
    const changed = [...this._changed.keys()];
    for (const [id, revision] of this._changed) {
      // A document that is gone may come back (its reader's access), and that is news.
      if (revision === Infinity) this._known.delete(id);
      else this._known.set(id, Math.max(revision, this._known.get(id) ?? 0));
    }
    this._changed.clear();
    return changed;
  }

  /** The frame loads another page, which has read nothing yet. The subscriptions stay. */
  forget() {
    this._known.clear();
    this._changed.clear();
  }

  /** @param {Record<string, any>} message */
  _message(message) {
    switch (message?.type) {
      case "doc.upserted":
        this.learn(message.doc, { changed: true });
        break;
      case "doc.got":
        this.learn(message.doc);
        break;
      case "doc.subscribed":
        for (const doc of Array.isArray(message.docs) ? message.docs : []) this.learn(doc);
        break;
      case "doc.deleted":
        if (typeof message.id !== "string" || !this._hears(message.id)) break;
        this.embedded.delete(message.id);
        this._listed.delete(message.id);
        this.state.delete(message.id);
        if (this._following) this._change(message.id, Infinity);
        break;
      case "state":
        // A new connection: the server knows none of the old one's subscriptions.
        this._subscriptions.clear();
        this._onReconnect?.();
        break;
      default:
        break;
    }
  }

  dispose() {
    this._disposed = true;
    this._off();
    for (const request of this._subscriptions.values()) this.sync?.send({ type: "doc.unsubscribe", request });
    this._subscriptions.clear();
  }
}
