// @ts-check
import { Emitter } from "./Emitter.js";
import { MessageError } from "./plugins/messages.js";
import { t } from "./i18n.js";
import { CLOSE_PROTOCOL, PROTOCOL_VERSION } from "./protocolVersion.js";
import { serverClock } from "./ServerClock.js";

/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").ObjectKind} ObjectKind */
/** @typedef {import("./types.js").SyncEvents} SyncEvents */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").SyncConfig} SyncConfig */

/** Minimum time between two previews of the same object (~20 per second). */
const PREVIEW_INTERVAL_MS = 50;
const RECONNECT_MIN_MS = 500;
const RECONNECT_MAX_MS = 15000;
/** How long a paste waits for `object.duplicated`; a refused one only gets an `error`. */
const DUPLICATE_TIMEOUT_MS = 15000;
/** How long a new object waits for its `object.created`; a refused one only gets an `error`. */
const CREATE_TIMEOUT_MS = 15000;
/** How long `request` waits for the answer that echoes its tag. */
const REQUEST_TIMEOUT_MS = 15000;
/** The server's close code for a user who may not see the table (any more). */
const CLOSE_DENIED = 4403;
/**
 * Heartbeats (`presence.ping`): every 15 s while the tab is visible, every minute while it is
 * hidden (browsers throttle hidden timers anyway); the second one soon after the first, so the
 * latency shows quickly.
 */
const HEARTBEAT_MS = 15000;
const HEARTBEAT_HIDDEN_MS = 60000;
const HEARTBEAT_FIRST_MS = 6000;
/** The server drops a ping this soon after the last one it answered: no silence may count then. */
const HEARTBEAT_MIN_MS = 5000;
/**
 * How long the table waits for a sign of life after a ping, in steps. A line can die without a
 * close (a router that goes away, a broken radio link, a laptop that slept), and then only the
 * silence tells. Any message ends the wait. Each step starts when the one before has run, so a tab
 * whose timers are late only takes longer, and a laptop that slept since the ping has some seconds
 * to find its network. The last step lets a page that was busy read what waits for it: its timers
 * may run before its messages.
 */
const SILENCE_STEPS_MS = [10000, 10000, 2000];
/** Weight of a new round trip sample in the smoothed latency. */
const RTT_SMOOTHING = 0.3;

/**
 * Websocket connection to the table consumer. Reconnects with exponential backoff; the server
 * sends a full `state` after every (re)connect, which the store uses to re-sync. A close with
 * 4403 (no access) ends it for good: status `denied`, no reconnect. So does a server of another
 * protocol version (its first message `protocol` with another whole number, or a close with
 * 4426): status `outdated`, and a `protocol` event that `ProtocolReload` answers by reloading the
 * page. Nothing else does: a failed handshake, an error page or a server that is down during a
 * deploy ends in an ordinary close and the next reconnect. While the table is read-only
 * (`setReadOnly`, driven by the table's `Access`: a viewer, a locked table) it sends nothing new
 * but its heartbeats, and the host's providers post nothing (`readClientHost`'s `readOnly`); the
 * server would reject a viewer anyway. What was queued
 * for the connection before stays queued and is sent on reconnect.
 *
 * `connect({held: true})` opens the socket early, while the page's plugins still load (SPEC
 * §7.4): the handshake and the server's state come in meanwhile, but the client keeps whatever
 * the socket does (its open, messages and close) and acts on it only at `release()`, in order.
 * Until then it sends nothing and tells its listeners nothing, as if the socket weren't open yet.
 *
 * A connection that dies without a close is found by its heartbeats: when nothing at all comes
 * after one (`SILENCE_STEPS_MS`), it counts as closed, and the client connects again.
 *
 * @extends {Emitter<SyncEvents>}
 * @implements {Sync}
 */
export class SyncClient extends Emitter {
  /** @param {SyncConfig} config */
  constructor(config) {
    super();
    this.config = config;
    /** @type {WebSocket | null} */
    this.socket = null;
    this._attempt = 0;
    this._reconnectTimer = 0;
    /** Pending preview patches per object id, and the time each object was last sent. */
    /** @type {Map<string, ObjectPatch>} */
    this._pendingPreviews = new Map();
    /** @type {Map<string, number>} */
    this._lastPreview = new Map();
    this._previewTimer = 0;
    /**
     * Changes made while the socket is down: the last patch per object (merged), deletions and
     * creations. They are sent after the next `state` resync.
     * @type {Map<string, ObjectPatch>}
     */
    this._queuedUpdates = new Map();
    /** @type {Set<string>} */
    this._queuedDeletes = new Set();
    /** @type {Record<string, any>[]} */
    this._queuedCreates = [];
    /** Pastes waiting for their `object.duplicated`, by request. */
    /** @type {Map<string, (ids: string[]) => void>} */
    this._duplicates = new Map();
    /** Conversions waiting for their `object.converted`, by request. */
    /** @type {Map<string, (ids: string[]) => void>} */
    this._converts = new Map();
    /** New objects waiting for their `object.created`, by request. */
    /** @type {Map<string, (id: string | null) => void>} */
    this._creates = new Map();
    /** Requests waiting for the message that echoes their tag (`request`), by tag. */
    /** @type {Map<string, {resolve: (message: any) => void, reject: (error: Error) => void}>} */
    this._answers = new Map();
    this._requestCounter = 0;
    /** Smoothed round trip time of the heartbeats in ms (null until measured), and their timer. */
    /** @type {number | null} */
    this.rtt = null;
    this._heartbeatTimer = 0;
    this._heartbeatAt = 0;
    /** When the last answer to a heartbeat came. */
    this._pongAt = -Infinity;
    /** The wait for a sign of life after a ping (`_expectLife`), 0 when nothing is due. */
    this._silenceTimer = 0;
    document.addEventListener("visibilitychange", () => {
      // Back in view after a long pause: measure again now instead of up to a minute later.
      if (document.visibilityState === "visible" && performance.now() - this._heartbeatAt > HEARTBEAT_MS) this._heartbeat();
    });
    /** Read-only: every new outgoing message is dropped, nothing is queued or posted (`setReadOnly`). */
    this.readOnly = false;
    /** The server refused the user (close code 4403): the connection stays closed. */
    this.denied = false;
    /** The server speaks another protocol version: the connection stays closed, the page reloads. */
    this.outdated = false;
    /**
     * While held (`connect({held: true})` until `release()`): what the socket did, in order.
     * @type {(() => void)[] | null}
     */
    this._held = null;
  }

  /**
   * Open the socket. `held`: keep what it does until `release()`.
   * @param {{held?: boolean}} [options]
   */
  connect({ held = false } = {}) {
    window.clearTimeout(this._reconnectTimer);
    if (this.denied || this.outdated) return;
    if (held) this._held ??= [];
    this._receive(() => this.emit("status", "connecting"));
    const socket = new WebSocket(this._socketUrl());
    this.socket = socket;
    socket.addEventListener("open", () => this._receive(() => {
      this._attempt = 0;
      this.emit("status", "open");
    }));
    socket.addEventListener("message", (event) => {
      // The arrival, not the release, is when the server's clock was read.
      const receivedAt = Date.now();
      this._receive(() => this._onMessage(event.data, receivedAt));
    });
    socket.addEventListener("close", (event) => this._receive(() => this._onClose(socket, event)));
  }

  /** Whether the socket's events are kept (`connect({held: true})`) until `release()`. */
  get held() {
    return this._held !== null;
  }

  /**
   * Act on what the socket did while held, in order, and from now on at once. Without a held
   * connection it does nothing.
   */
  release() {
    const held = this._held;
    if (!held) return;
    // What one of them starts (a reconnect, a heartbeat) is no longer held.
    this._held = null;
    for (const act of held) {
      // Each was its own event: one that fails doesn't keep the others from the table.
      try {
        act();
      } catch (error) {
        (globalThis.reportError ?? console.error)(error);
      }
    }
  }

  /**
   * What the socket did: now, or at `release()` while held.
   * @param {() => void} act
   */
  _receive(act) {
    if (this._held) this._held.push(act);
    else act();
  }

  /**
   * A message from the server.
   * @param {string} data
   * @param {number} receivedAt  `Date.now()` when it came
   */
  _onMessage(data, receivedAt) {
    this._endSilence();
    let message;
    try {
      message = JSON.parse(data);
    } catch {
      console.warn("[table] invalid message", data);
      return;
    }
    // The server's first message: its version. Another version ends this connection for
    // good; a message that names no whole number says nothing about versions and is ignored.
    if (message && message.type === "protocol") {
      if (message.version === PROTOCOL_VERSION) this.emit("protocol", { matches: true, lost: false });
      else if (Number.isInteger(message.version)) this._outdate();
      else console.warn("[table] invalid protocol message", message);
      return;
    }
    // Nothing of a server that speaks another version is applied.
    if (this.outdated) return;
    // The clock offset must be current before the store (and the media) see the new state.
    if (message && message.type === "state") {
      serverClock.update(message.server_time, receivedAt);
      this.rtt = null;
      this._heartbeat();
    }
    if (message && message.type === "presence.pong") this._pong(message.t);
    if (message && message.type === "object.duplicated") this._duplicates.get(message.request)?.(message.ids);
    if (message && message.type === "object.created") this._creates.get(message.request)?.(message.id);
    if (message && message.type === "object.converted") this._converts.get(message.request)?.(message.ids);
    const answer = message && typeof message.request === "string" ? this._answers.get(message.request) : undefined;
    answer?.resolve(message);
    // A refusal of a request() is its caller's to show (a sheet, the access dialog), not the table's.
    if (answer && message.type === "error") return;
    this.emit("message", message);
    if (message && message.type === "state") this._flushQueue();
  }

  /**
   * The socket closed.
   * @param {WebSocket} socket
   * @param {{code: number}} event
   */
  _onClose(socket, event) {
    if (this.socket !== socket) return;
    this.socket = null;
    window.clearTimeout(this._heartbeatTimer);
    this._pongAt = -Infinity;
    this._endSilence();
    // The answers of pending pastes are lost with the connection.
    for (const resolve of [...this._duplicates.values()]) resolve([]);
    for (const resolve of [...this._converts.values()]) resolve([]);
    for (const resolve of [...this._creates.values()]) resolve(null);
    for (const { reject } of [...this._answers.values()]) reject(new Error("the connection closed"));
    if (event.code === CLOSE_DENIED) {
      this.denied = true;
      this.emit("status", "denied");
      return;
    }
    if (event.code === CLOSE_PROTOCOL) this._outdate();
    if (this.outdated) return;
    this.emit("status", "closed");
    this._scheduleReconnect();
  }

  /**
   * The table is read-only for the user, or no longer (the table follows its `Access`). Only
   * what is made from now on is dropped. What was made before was allowed: previews waiting for
   * their tick go out now (a drag the lock cancelled shows everyone the object back in place),
   * and changes queued while offline stay queued for the reconnect.
   * @param {boolean} readOnly
   */
  setReadOnly(readOnly) {
    if (readOnly === this.readOnly) return;
    if (readOnly) {
      window.clearTimeout(this._previewTimer);
      this._previewTimer = 0;
      for (const [id, patch] of this._pendingPreviews) this._transmit({ type: "object.preview", id, patch });
      this._pendingPreviews.clear();
    }
    this.readOnly = readOnly;
  }

  /**
   * @param {string} id
   * @param {ObjectPatch} patch
   * @param {import("./types.js").Fling} [fling]  a toss: it flies there (and rolls, a die with
   *   `roll`). Queued while offline it becomes a plain move: the patch is kept, the hint and the
   *   roll are not replayed
   */
  update(id, patch, fling) {
    this._pendingPreviews.delete(id);
    if (this._send(fling ? { type: "object.update", id, patch, fling } : { type: "object.update", id, patch })) return;
    const queued = this._queuedUpdates.get(id);
    this._queuedUpdates.set(id, mergePatch(queued, patch));
    this._emitQueued();
  }

  /**
   * Throttled per object: patches arriving within the interval are merged and sent together.
   * @param {string} id
   * @param {ObjectPatch} patch
   */
  preview(id, patch) {
    this._pendingPreviews.set(id, { ...this._pendingPreviews.get(id), ...patch });
    this._flushPreviews();
  }

  /**
   * Create an object. Live, the server answers the sender with the new id after broadcasting
   * the object; a refused request (the `error` carries no request), a lost connection or a
   * create queued while offline resolves with null.
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   * @returns {Promise<string | null>}
   */
  create(kind, props) {
    const message = { ...props, type: "object.create", kind };
    this._requestCounter += 1;
    const request = `c${this._requestCounter}`;
    if (!this._send({ ...message, request })) {
      this._queuedCreates.push(message);
      this._emitQueued();
      return Promise.resolve(null);
    }
    return new Promise((resolve) => {
      const timer = window.setTimeout(() => done(null), CREATE_TIMEOUT_MS);
      /** @param {string | null} id */
      const done = (id) => {
        window.clearTimeout(timer);
        this._creates.delete(request);
        resolve(id === null || id === undefined ? null : String(id));
      };
      this._creates.set(request, done);
    });
  }

  /**
   * Send a message live, tagged with a `request`, and resolve with the first message that echoes
   * the tag: its answer (`dice.rolled`, `doc.got`, `doc.upserted`, `doc.subscribed`) or its
   * `error`. Rejects when it can't be sent (offline, read-only), the connection closes first, or
   * nothing answers in time. Not queued: the answer would come to nobody. One that waits longer
   * than usual asks for a sign of life after the usual time, so a dead connection doesn't hold it
   * up to its end.
   * @param {Record<string, any>} message
   * @param {{request?: string, timeout?: number, readOnly?: boolean}} [options]  `request`: the
   *   tag, for a message that continues an earlier one (a cut `doc.subscribed`); a new one
   *   otherwise. `readOnly`: sent while the table is read-only too, for a message the server
   *   checks by role (a viewer's namespaced message)
   * @returns {Promise<Record<string, any>>}
   */
  request(message, { request, timeout = REQUEST_TIMEOUT_MS, readOnly = false } = {}) {
    // Only this client knows a tag it made up: the caller couldn't end such a subscription.
    const ownSubscription = request === undefined && message.type === "doc.subscribe";
    if (request === undefined) {
      this._requestCounter += 1;
      request = `q${this._requestCounter}`;
    }
    const tag = request;
    if ((this.readOnly && !readOnly) || this._answers.has(tag) || !this._transmit({ ...message, request: tag })) {
      return Promise.reject(new Error("not sent"));
    }
    return new Promise((resolve, reject) => {
      // In a hidden tab the next heartbeat may be a minute away.
      const ask = timeout > REQUEST_TIMEOUT_MS ? window.setTimeout(() => this._heartbeat(), REQUEST_TIMEOUT_MS) : 0;
      const timer = window.setTimeout(() => {
        // The server may have got it all the same, and a socket holds only so many.
        if (ownSubscription) this._transmit({ type: "doc.unsubscribe", request: tag });
        done(null, new Error("no answer"));
      }, timeout);
      /**
       * @param {Record<string, any> | null} answer
       * @param {Error} [error]
       */
      const done = (answer, error) => {
        window.clearTimeout(timer);
        window.clearTimeout(ask);
        this._answers.delete(tag);
        if (answer) resolve(answer);
        else reject(error);
      };
      this._answers.set(tag, { resolve: (answer) => done(answer), reject: (error) => done(null, error) });
    });
  }

  /**
   * A namespaced message `x.<id>.<name>` (SPEC §6.6), live: resolves with a command's reply
   * (undefined for a relay) once the server answers `message.done`, rejects with its refusal
   * (`MessageError` with the error's `code`) or when it can't be sent (`code` null). Its declared roles say who may send it, so a
   * read-only table (a viewer) sends it too.
   * @param {string} type
   * @param {unknown} payload
   * @returns {Promise<unknown>}
   */
  async sendMessage(type, payload) {
    let answer;
    try {
      answer = await this.request({ type, payload }, { readOnly: true });
    } catch (error) {
      // Not sent, or no answer: no refusal of the server, so no code.
      throw new MessageError(error instanceof Error ? error.message : String(error), null);
    }
    if (answer.type === "error") throw new MessageError(answer.message, answer.code);
    return answer.reply;
  }

  /**
   * Replace what a plugin keeps on the table (`table.ext`, GM only), live: resolves once the
   * `table.updated` that answers it is here (the store applies it before the caller goes on),
   * rejects like `sendMessage`.
   * @param {string} plugin
   * @param {Record<string, any> | null} value  null removes it
   * @returns {Promise<void>}
   */
  async setTableExt(plugin, value) {
    await this._ask({ type: "table.ext", plugin, value });
  }

  /**
   * `create` for a caller who wants to know how it went (a plugin): live only, resolves with the
   * new id once the store has the object, rejects like `sendMessage`.
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   * @returns {Promise<string>}
   */
  async createObject(kind, props) {
    const answer = await this._ask({ ...props, type: "object.create", kind });
    return String(answer.id);
  }

  /**
   * `update`, likewise: resolves once the store has the object as it is now.
   * @param {string} id
   * @param {ObjectPatch} patch
   * @returns {Promise<void>}
   */
  async updateObject(id, patch) {
    await this._ask({ type: "object.update", id, patch });
  }

  /**
   * `delete`, likewise: resolves once the object is gone from the store.
   * @param {string} id
   * @returns {Promise<void>}
   */
  async deleteObject(id) {
    await this._ask({ type: "object.delete", id });
  }

  /**
   * A `request()` whose refusal rejects with the error's `code`, and with null when nothing
   * answered: then it wasn't sent, or nobody knows whether the server did it.
   * @param {Record<string, any>} message
   * @returns {Promise<Record<string, any>>}
   */
  async _ask(message) {
    let answer;
    try {
      answer = await this.request(message);
    } catch (error) {
      throw new MessageError(error instanceof Error ? error.message : String(error), null);
    }
    if (answer.type === "error") throw new MessageError(answer.message, answer.code);
    return answer;
  }

  /**
   * Send a message live that needs no answer (`doc.unsubscribe`); dropped while offline or
   * read-only.
   * @param {Record<string, any>} message
   * @returns {boolean} whether it went out
   */
  send(message) {
    return !this.readOnly && this._transmit(message);
  }

  /**
   * Show a token source's image or an image object (`{object: id}`) to everyone, or hide it. Not
   * queued while offline: a late showcase would surprise everyone.
   * @param {import("./types.js").ShowcaseTarget | null} target
   */
  showcase(target) {
    if (!target) this._send({ type: "showcase.hide" });
    else if ("object" in target) this._send({ type: "showcase.show", id: target.object });
    else this._send({ type: "showcase.show", source: target });
  }

  /**
   * Live only, like a showcase: the server answers with a fresh `combat` snapshot.
   * @param {import("./types.js").CombatRequest} request
   */
  combat(request) {
    this._send(request);
  }

  /** Send one live, server-authorized gather request at a world point (GM only).
   * @param {{x: number, y: number}} point
   * @returns {boolean} whether it was sent
   */
  gatherTokens(point) {
    return !this.readOnly && this._send({ type: "tokens.gather", x: point.x, y: point.y });
  }

  /**
   * Reset a battlemap's fog of war (GM only); live only, like a showcase.
   * @param {string} id
   */
  fogReset(id) {
    this._send({ type: "fog.reset", id });
  }

  /**
   * Make a battlemap a plain image again (GM only); live only, like a showcase.
   * @param {string} id
   */
  removeBattlemap(id) {
    this._send({ type: "battlemap.remove", id });
  }

  /**
   * Set or roll a die; live only, like a showcase: a roll replayed after an outage would surprise
   * everyone. The server answers everyone who sees it with its upsert and the action.
   * @param {string} id
   * @param {"set" | "roll"} action
   * @param {number} [value]  for a set
   * @returns {boolean} whether it was sent
   */
  die(id, action, value) {
    if (this.readOnly) return false;
    return this._send(action === "set" ? { type: "die.set", id, value } : { type: "die.roll", id });
  }

  /**
   * Change the table's settings (GM only); live only, like a showcase.
   * @param {import("./types.js").TablePatch} patch
   */
  updateTable(patch) {
    this._send({ type: "table.update", patch });
  }

  /**
   * Replace this user's own saved views (live only); all their sockets at the table get
   * `saved_views.updated`.
   * @param {import("./types.js").SavedView[]} views
   */
  setSavedViews(views) {
    this._send({ type: "saved_views.set", saved_views: views });
  }

  /**
   * Copy objects of this table, centred on x/y. Live only: the server answers the sender with
   * the new ids (in the order of `ids`) after broadcasting the copies; a refused request
   * resolves with none after a while (the `error` carries no request).
   * @param {string[]} ids
   * @param {number} x
   * @param {number} y
   * @returns {Promise<string[]>}
   */
  duplicate(ids, x, y) {
    this._requestCounter += 1;
    const request = `d${this._requestCounter}`;
    if (!this._send({ type: "object.duplicate", ids, x, y, request })) {
      return Promise.reject(new Error(t("paste.offline")));
    }
    return new Promise((resolve) => {
      const timer = window.setTimeout(() => done([]), DUPLICATE_TIMEOUT_MS);
      /** @param {string[]} copies */
      const done = (copies) => {
        window.clearTimeout(timer);
        this._duplicates.delete(request);
        resolve(Array.isArray(copies) ? copies.map(String) : []);
      };
      this._duplicates.set(request, done);
    });
  }

  /**
   * Turn notes into GM info or GM info into notes (GM, live only, like a paste): each keeps its
   * id and comes back with its new kind. Resolves with the converted ids after their upserts
   * (none when refused or unanswered); rejects when not connected.
   * @param {string[]} ids
   * @param {"gminfo:gminfo" | "note"} to
   * @returns {Promise<string[]>}
   */
  convert(ids, to) {
    this._requestCounter += 1;
    const request = `v${this._requestCounter}`;
    if (!this._send({ type: "object.convert", ids, to, request })) {
      return Promise.reject(new Error(t("convert.offline")));
    }
    return new Promise((resolve) => {
      const timer = window.setTimeout(() => done([]), DUPLICATE_TIMEOUT_MS);
      /** @param {string[]} converted */
      const done = (converted) => {
        window.clearTimeout(timer);
        this._converts.delete(request);
        resolve(Array.isArray(converted) ? converted.map(String) : []);
      };
      this._converts.set(request, done);
    });
  }

  /** @param {string} id */
  delete(id) {
    this._pendingPreviews.delete(id);
    if (this._send({ type: "object.delete", id })) return;
    this._queuedUpdates.delete(id);
    this._queuedDeletes.add(id);
    this._emitQueued();
  }

  /**
   * Live only: a ping or pull made while offline is dropped, not queued.
   * @param {number} x
   * @param {number} y
   */
  ping(x, y) {
    this._send({ type: "ping", x, y });
  }

  /**
   * Live only, like pings: a measurement in progress for everyone else.
   * @param {{x: number, y: number}} from
   * @param {{x: number, y: number}} to
   */
  ruler(from, to) {
    this._send({ type: "ruler", from, to });
  }

  /** The measurement ended; others drop its line. */
  rulerClear() {
    this._send({ type: "ruler", clear: true });
  }

  /**
   * Live only, like pings: the user's pointer as a ghost cursor for everyone else.
   * @param {number} x
   * @param {number} y
   */
  cursor(x, y) {
    this._send({ type: "cursor", x, y });
  }

  /** The pointer left the table; others drop its ghost cursor. */
  cursorLeave() {
    this._send({ type: "cursor.leave" });
  }

  /**
   * @param {import("./types.js").Rect} rect
   * @param {{x: number, y: number}} center  the players' new view centre
   * @returns {boolean} whether it went out
   */
  pullView(rect, center) {
    return this._send({ type: "view.pull", rect, x: center.x, y: center.y });
  }

  /** Number of changes waiting for the connection. */
  get queuedCount() {
    return this._queuedUpdates.size + this._queuedDeletes.size + this._queuedCreates.length;
  }

  /** The socket's URL; `?v=` names the protocol version of this JavaScript. */
  _socketUrl() {
    const path = this.config.ws_url;
    const url = `${path}${path.includes("?") ? "&" : "?"}v=${PROTOCOL_VERSION}`;
    if (/^wss?:\/\//.test(url)) return url;
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${window.location.host}${url}`;
  }

  /**
   * The server speaks another protocol version: no reconnect, nothing more is sent or applied,
   * and whoever listens to `protocol` (`ProtocolReload`) reloads the page. Told once. `lost`:
   * changes were waiting for the connection; that server takes none of them.
   */
  _outdate() {
    if (this.outdated) return;
    this.outdated = true;
    window.clearTimeout(this._reconnectTimer);
    window.clearTimeout(this._heartbeatTimer);
    this._endSilence();
    this.socket?.close();
    const lost = this.queuedCount > 0;
    this._queuedUpdates.clear();
    this._queuedDeletes.clear();
    this._queuedCreates.length = 0;
    this._pendingPreviews.clear();
    this.emit("status", "outdated");
    this.emit("protocol", { matches: false, lost });
  }

  /**
   * Send a heartbeat with the latency measured so far, and schedule the next one. Viewers send
   * it too: it is the only thing they send. One that the server would drop waits until it doesn't.
   */
  _heartbeat() {
    window.clearTimeout(this._heartbeatTimer);
    const early = this._pongAt + HEARTBEAT_MIN_MS - performance.now();
    if (early > 0) {
      this._heartbeatTimer = window.setTimeout(() => this._heartbeat(), early);
      return;
    }
    const first = this._heartbeatAt === 0 || this.rtt === null;
    if (!this._ping()) return;
    const delay = document.visibilityState === "hidden" ? HEARTBEAT_HIDDEN_MS : first ? HEARTBEAT_FIRST_MS : HEARTBEAT_MS;
    this._heartbeatTimer = window.setTimeout(() => this._heartbeat(), delay);
  }

  /**
   * Ping the server, and expect a sign of life from now on.
   * @returns {boolean} false when the socket is not open
   */
  _ping() {
    const at = performance.now();
    if (!this._transmit({ type: "presence.ping", t: at, rtt: this.rtt })) return false;
    this._heartbeatAt = at;
    if (!this._silenceTimer) this._expectLife(0);
    return true;
  }

  /**
   * Wait for any message from the server, one of `SILENCE_STEPS_MS` after the other. After the
   * last one the connection is dead.
   * @param {number} step
   */
  _expectLife(step) {
    this._silenceTimer = window.setTimeout(() => {
      if (step + 1 === SILENCE_STEPS_MS.length) {
        this._loseConnection();
        return;
      }
      this._expectLife(step + 1);
    }, SILENCE_STEPS_MS[step]);
  }

  /** A sign of life, or no connection left to expect one from. */
  _endSilence() {
    window.clearTimeout(this._silenceTimer);
    this._silenceTimer = 0;
  }

  /**
   * The connection is dead, though nobody closed it. On a dead line the browser tells of the close
   * only much later, so the client acts as if it had come, and its real one is ignored.
   */
  _loseConnection() {
    const socket = this.socket;
    if (!socket) return;
    socket.close();
    this._onClose(socket, { code: 1006 });
  }

  /**
   * The answer to a heartbeat: one more round trip sample for the smoothed latency.
   * @param {unknown} sent  the heartbeat's `t`
   */
  _pong(sent) {
    this._pongAt = performance.now();
    if (typeof sent !== "number") return;
    const sample = performance.now() - sent;
    if (!(sample >= 0 && sample < 60000)) return;
    this.rtt = Math.round(this.rtt === null ? sample : this.rtt + (sample - this.rtt) * RTT_SMOOTHING);
  }

  /**
   * Send a message the user's action made now.
   * @param {Record<string, any>} message
   * @returns {boolean} false when it could not be sent (the caller may queue it)
   */
  _send(message) {
    // Dropped, not queued: a change to a read-only table would never be accepted.
    if (this.readOnly) return true;
    return this._transmit(message);
  }

  /**
   * An error a plugin's guard caught (`plugin.error`, SPEC §6.6), from the loader's
   * `ErrorReporter`. Every role may send it, so a read-only table does too.
   * @param {Record<string, any>} report
   * @returns {boolean}  sent (false while the socket is not open)
   */
  reportPluginError(report) {
    return this._transmit({ ...report, type: "plugin.error" });
  }

  /**
   * Put a message on the socket, read-only or not: for what was made before the table became
   * read-only (the queue, pending previews).
   * @param {Record<string, any>} message
   */
  _transmit(message) {
    const socket = this._openSocket();
    if (!socket) return false;
    socket.send(JSON.stringify(message));
    return true;
  }

  /**
   * The socket, when it is open for this client: not while held, which knows of no open socket
   * before `release()`.
   * @returns {WebSocket | null}
   */
  _openSocket() {
    const socket = this.socket;
    return socket && socket.readyState === WebSocket.OPEN && !this._held ? socket : null;
  }

  _emitQueued() {
    this.emit("queued", this.queuedCount);
  }

  /** Send what was queued while offline; called right after the store applied `state`. */
  _flushQueue() {
    const creates = this._queuedCreates.splice(0);
    const deletes = [...this._queuedDeletes];
    const updates = [...this._queuedUpdates];
    this._queuedDeletes.clear();
    this._queuedUpdates.clear();
    for (const message of creates) this._transmit(message);
    for (const id of deletes) this._transmit({ type: "object.delete", id });
    for (const [id, patch] of updates) {
      // A queued playback change takes effect now: re-base it, or every client would jump
      // ahead by the length of the outage.
      const playback = patch.data && patch.data.playback;
      if (playback && typeof playback === "object") {
        patch.data = { ...patch.data, playback: { ...playback, updated_at: serverClock.now() } };
      }
      this._transmit({ type: "object.update", id, patch });
    }
  }

  _flushPreviews() {
    if (this._previewTimer) return;
    const now = performance.now();
    let wait = Infinity;
    for (const [id, patch] of this._pendingPreviews) {
      const due = (this._lastPreview.get(id) || 0) + PREVIEW_INTERVAL_MS;
      if (due <= now) {
        this._pendingPreviews.delete(id);
        this._lastPreview.set(id, now);
        this._send({ type: "object.preview", id, patch });
      } else {
        wait = Math.min(wait, due - now);
      }
    }
    this._lastPreview.forEach((time, id) => {
      if (now - time > PREVIEW_INTERVAL_MS && !this._pendingPreviews.has(id)) this._lastPreview.delete(id);
    });
    if (wait !== Infinity) {
      this._previewTimer = window.setTimeout(() => {
        this._previewTimer = 0;
        this._flushPreviews();
      }, wait);
    }
  }

  _scheduleReconnect() {
    const base = Math.min(RECONNECT_MAX_MS, RECONNECT_MIN_MS * 2 ** this._attempt);
    this._attempt += 1;
    const delay = base * (0.75 + Math.random() * 0.5);
    this._reconnectTimer = window.setTimeout(() => this.connect(), delay);
  }
}

/**
 * Merge two patches like the server does: top-level keys replace, `data` merges shallowly.
 * @param {ObjectPatch | undefined} base
 * @param {ObjectPatch} patch
 * @returns {ObjectPatch}
 */
function mergePatch(base, patch) {
  if (!base) return { ...patch };
  const merged = { ...base, ...patch };
  if (base.data && patch.data) merged.data = { ...base.data, ...patch.data };
  return merged;
}
