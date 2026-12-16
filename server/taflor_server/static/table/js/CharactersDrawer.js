// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { sourceRef } from "./objectSource.js";
import { button, message } from "./ui.js";

/** @typedef {import("./types.js").CreatableType} CreatableType */
/** @typedef {import("./types.js").SourceRef} SourceRef */

/** The document type of a character (SPEC §8.4: the `docs` provider's sources). */
const ACTOR = "actor";
/** Pages of a cut `doc.subscribed` the drawer reads at most (500 documents each). */
const PAGES = 4;
/** A reader's level that owns the document (`access` of a document's shape, §5.5). */
const OWNER = 3;

/**
 * @typedef {Object} DocsSync  the table's socket, as the sheets get it
 * @property {(message: Record<string, any>, options?: {request?: string}) => Promise<Record<string, any>>} request
 * @property {(message: Record<string, any>) => void} send
 * @property {(event: string, handler: (message: any) => void) => () => void} on
 */

/**
 * @typedef {Object} CharactersOptions
 * @property {DocsSync} sync
 * @property {string} system  the game's system: only its actors are listed
 * @property {() => CreatableType[]} creatable  the subtypes the user may create; the actors give
 *   the "New …" buttons
 * @property {(item: CreatableType) => string} title  what a subtype is called
 * @property {() => boolean} isGm
 * @property {() => boolean} mayCreate  whether the "New …" buttons work (online, writable)
 * @property {(item: CreatableType) => void} onCreate  create one and open its sheet
 * @property {(ref: SourceRef, name: string) => void} onOpen  open a document's sheet
 * @property {((ref: SourceRef) => void) | null} onPlace  the GM's: put a token of it on the table
 */

/**
 * The table's "Characters" drawer (`host.docs.characters`): the actors of the game's system that
 * the user may read, through `doc.subscribe`, so the document store decides who sees what. A player
 * sees their own and the ones shared with them, the GM all of them. A row opens the sheet, the GM
 * places a token of it, and "New …" creates one of each actor subtype the user may create. The
 * list follows the socket's `doc.upserted` and `doc.deleted` while the drawer is open.
 */
export class CharactersDrawer {
  /** @param {CharactersOptions} options */
  constructor(options) {
    this.options = options;
    /** @type {Map<string, Record<string, any>>} */
    this.docs = new Map();
    /** @type {"loading" | "ready" | "failed"} */
    this.status = "loading";
    /** @type {HTMLElement | null} */
    this.body = null;
  }

  /**
   * Fill `body` and start listening; returns the teardown, which ends the subscription.
   * @param {HTMLElement} body
   * @returns {() => void}
   */
  mount(body) {
    this.body = body;
    body.classList.add("table-characters");
    const off = this.options.sync.on("message", (message) => this._message(message));
    let disposed = false;
    /** @type {string | null} */
    let request = null;
    this.render();
    void this._load().then((tag) => {
      request = tag;
      if (disposed && tag) this.options.sync.send({ type: "doc.unsubscribe", request: tag });
    });
    return () => {
      disposed = true;
      off();
      if (request) this.options.sync.send({ type: "doc.unsubscribe", request });
      this.body = null;
    };
  }

  /**
   * Subscribe to the system's actors and read the pages of the answer. Returns the subscription's
   * request, null when there is none.
   * @returns {Promise<string | null>}
   */
  async _load() {
    const query = { system: this.options.system, type: ACTOR };
    let reply;
    try {
      reply = await this.options.sync.request({ type: "doc.subscribe", query });
    } catch {
      reply = null;
    }
    const request = typeof reply?.request === "string" ? reply.request : null;
    if (reply?.type !== "doc.subscribed" || !request) {
      this.status = "failed";
      this.render();
      return null;
    }
    for (let page = 1; ; page += 1) {
      for (const doc of Array.isArray(reply.docs) ? reply.docs : []) this._learn(doc);
      if (!reply.cursor || page >= PAGES) break;
      try {
        reply = await this.options.sync.request({ type: "doc.subscribe", query, cursor: reply.cursor }, { request });
      } catch {
        break;
      }
      if (reply?.type !== "doc.subscribed") break;
    }
    this.status = "ready";
    this.render();
    return request;
  }

  /**
   * Keep a document the socket brought when it is a top-level actor of the system.
   * @param {unknown} doc
   * @returns {boolean} whether the list changed
   */
  _learn(doc) {
    if (!doc || typeof doc !== "object") return false;
    const shape = /** @type {Record<string, any>} */ (doc);
    if (typeof shape.id !== "string") return false;
    if (shape.type !== ACTOR || shape.system !== this.options.system || shape.parent) {
      return this.docs.delete(shape.id);
    }
    const known = this.docs.get(shape.id);
    if (known && typeof known.revision === "number" && known.revision >= shape.revision) return false;
    this.docs.set(shape.id, shape);
    return true;
  }

  /** @param {Record<string, any>} message */
  _message(message) {
    let changed = false;
    if (message?.type === "doc.upserted" || message?.type === "doc.got") changed = this._learn(message.doc);
    // Another subscription's answer may bring a newer revision, which the server then doesn't send again.
    else if (message?.type === "doc.subscribed" && Array.isArray(message.docs)) changed = message.docs.map((doc) => this._learn(doc)).some(Boolean);
    else if (message?.type === "doc.deleted" && typeof message.id === "string") changed = this.docs.delete(message.id);
    if (changed && this.status === "ready") this.render();
  }

  /** The actor subtypes the user may create. */
  _creatable() {
    return this.options.creatable().filter((item) => item.type === ACTOR && item.system === this.options.system);
  }

  /** @param {string} subtype */
  _subtypeTitle(subtype) {
    const item = this.options.creatable().find((entry) => entry.type === ACTOR && entry.subtype === subtype);
    return item ? this.options.title(item) : "";
  }

  render() {
    const body = this.body;
    if (!body) return;
    body.replaceChildren();
    const creatable = this._creatable();
    if (creatable.length) {
      const actions = document.createElement("div");
      actions.className = "table-characters__new";
      for (const item of creatable) {
        const create = button(t("docs.new", { name: this.options.title(item) }), () => {
          if (this.options.mayCreate()) this.options.onCreate(item);
        }, "table-panel__button table-characters__create");
        create.disabled = !this.options.mayCreate();
        actions.append(create);
      }
      body.append(actions);
    }
    if (this.status !== "ready") {
      body.append(message(this.status === "loading" ? t("characters.loading") : t("characters.failed")));
      return;
    }
    const docs = [...this.docs.values()].sort((a, b) => String(a.name).localeCompare(String(b.name)) || String(a.id).localeCompare(String(b.id)));
    if (!docs.length) {
      body.append(message(creatable.length ? t("characters.emptyCreate") : t("characters.empty")));
      return;
    }
    const list = document.createElement("ul");
    list.className = "table-token-picker__list table-characters__list";
    for (const doc of docs) list.append(this._row(doc));
    body.append(list);
    if (!this.options.isGm()) body.append(message(t("characters.placeHint")));
  }

  /** @param {Record<string, any>} doc */
  _row(doc) {
    const ref = sourceRef("docs", ACTOR, doc.id);
    const name = String(doc.name || "") || t("characters.unnamed");
    const row = document.createElement("li");
    row.className = "table-token-picker__row table-characters__row";
    const item = document.createElement("button");
    item.type = "button";
    item.className = "table-token-picker__item";
    item.dataset.docId = doc.id;
    const portrait = document.createElement("span");
    portrait.className = "table-token-picker__portrait";
    if (typeof doc.image_url === "string" && doc.image_url) {
      const img = document.createElement("img");
      img.src = doc.image_url;
      img.alt = "";
      img.loading = "lazy";
      portrait.append(img);
    } else {
      portrait.textContent = name.trim().charAt(0).toUpperCase() || "?";
    }
    const text = document.createElement("span");
    text.className = "table-token-picker__text";
    const label = document.createElement("span");
    label.className = "table-token-picker__name";
    label.textContent = name;
    text.append(label);
    const about = [this._subtypeTitle(String(doc.subtype || ""))];
    if (!this.options.isGm() && doc.access === OWNER) about.push(t("characters.yours"));
    const line = about.filter(Boolean).join(" · ");
    if (line) {
      const detail = document.createElement("span");
      detail.className = "table-token-picker__about";
      detail.textContent = line;
      text.append(detail);
    }
    item.append(portrait, text);
    item.title = t("characters.open", { name });
    item.addEventListener("click", () => this.options.onOpen(ref, name));
    row.append(item);
    const onPlace = this.options.onPlace;
    if (onPlace && this.options.isGm()) {
      const place = button("", () => onPlace(ref), "table-token-picker__icon-button table-characters__place", t("characters.place", { name }));
      place.append(icon("pawn"));
      row.append(place);
    }
    return row;
  }
}
