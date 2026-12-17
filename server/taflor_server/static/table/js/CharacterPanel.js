// @ts-check
import { SHEET_ALIAS } from "./clientHost.js";
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { CHARACTER_KINDS, FOE_KINDS, getHostId, SOURCE_KINDS, sameSource, sourceOf, sourceRef } from "./objectSource.js";
import { registries } from "./plugins/registry.js";

/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./types.js").SourceRef} SourceRef */
/** @typedef {import("./types.js").SheetsProvider} SheetsProvider */
/** @typedef {import("./sheets/channel.js").SheetChannel} SheetChannel */
/** @typedef {"character" | "foe" | "pet" | "vehicle"} AliasKey */
/** @typedef {"character.frame" | "foe.frame" | "pet.frame" | "vehicle.frame" | "sheet.frame"} FrameLabel */

/**
 * Where a source's sheet opens (SPEC §7.14), as `sheetTarget` finds it.
 * @typedef {Object} SheetTarget
 * @property {string} key  the panel's page: a key of the alias ("character:5", "foe:<token>") or
 *   "sheet:..." for the others
 * @property {string} url
 * @property {SourceRef} ref  what the frame shows
 * @property {string | null} token  the token it was opened for, null for a sheet of the source
 * @property {AliasKey | null} alias  which of the host's four keys opens it, if one does
 * @property {boolean} sandboxed  a plugin's frame (§10.8)
 * @property {boolean} v1  the frame speaks the protocol: every plugin's, the host's with `v1`
 * @property {string[]} origins  where an unsandboxed frame's page may come from
 * @property {string | null} plugin  the plugin of a plugin's sheet
 */

/**
 * The sheet that opens for a source (SPEC §7.14), looked up by its provider and kind: the
 * host's sheets by provider and kind first (`host.sheets.kinds`), then the plugins' in the
 * `sheetKinds` registry (a system's sheets for documents, provider `docs`), then the host's four
 * keys (`SHEET_ALIAS`) for the host's own sources of any other provider. A sheet of the source
 * is opened without a token; the four keys open foes, companions and vehicles by the token, and
 * a plugin's sheet opened from a token knows its token (where its rolls land). Null when no
 * sheet opens it, or when it needs a token and has none.
 * @param {SourceRef | null} source
 * @param {string | null} tokenId  the token it is opened from
 * @param {SheetsProvider | null | undefined} sheets  the host's
 * @returns {SheetTarget | null}
 */
export function sheetTarget(source, tokenId, sheets) {
  if (!source || typeof source.kind !== "string") return null;
  // A source without a provider is the host's own, as the core has always read it.
  const ref = sourceRef(typeof source.provider === "string" ? source.provider : "", source.kind, source.id);
  const own = sheets?.kinds?.find((entry) => entry.provider === ref.provider && entry.kind === ref.kind);
  if (own) {
    const token = own.by === "token" ? tokenId : null;
    if (own.by === "token" && !token) return null;
    const id = token ?? ref.id;
    return {
      key: token ? `sheet:${ref.provider}/${ref.kind}@${token}` : `sheet:${ref.provider}/${ref.kind}/${ref.id}`,
      url: own.url.replace("{id}", encodeURIComponent(id)),
      ref, token, alias: null, sandboxed: false, v1: sheets?.v1 === true, origins: sheets?.origins ?? [], plugin: null,
    };
  }
  for (const { def } of registries.registry("sheetKinds").list()) {
    const sheet = /** @type {Record<string, any>} */ (def);
    if ((sheet.provider ?? "docs") !== ref.provider || sheet.kind !== ref.kind) continue;
    const url = typeof sheet.url === "function" ? sheet.url(ref) : typeof sheet.url === "string" ? sheet.url.replace("{ref}", encodeURIComponent(JSON.stringify(ref))) : null;
    if (typeof url !== "string" || !url) continue;
    return {
      key: tokenId ? `sheet:${ref.provider}/${ref.kind}@${tokenId}` : `sheet:${ref.provider}/${ref.kind}/${ref.id}`,
      url, ref, token: tokenId, alias: null,
      sandboxed: sheet.sandboxed !== false, v1: true,
      origins: Array.isArray(sheet.origins) ? sheet.origins : [],
      plugin: typeof sheet.plugin === "string" ? sheet.plugin : null,
    };
  }
  if (!sheets || ref.provider === "docs") return null;
  for (const alias of /** @type {AliasKey[]} */ (Object.keys(SHEET_ALIAS))) {
    const { kinds, by } = SHEET_ALIAS[alias];
    if (!kinds.includes(ref.kind) || !sheets.has(alias)) continue;
    if (by === "token" && !tokenId) return null;
    const id = by === "token" ? /** @type {string} */ (tokenId) : ref.id;
    const url = sheets.page(alias, id);
    if (!url) return null;
    return {
      key: `${alias}:${id}`, url, ref, token: by === "token" ? tokenId : null, alias,
      sandboxed: false, v1: sheets.v1 === true, origins: sheets.origins, plugin: null,
    };
  }
  return null;
}

/** The sheet module (`sheets/channel.js`), loaded with the first frame that speaks the protocol. */
/** @type {Promise<typeof import("./sheets/channel.js")> | null} */
let sheetModule = null;
export function loadSheetModule() {
  sheetModule ??= import("./sheets/channel.js");
  return sheetModule;
}

/** The panel steps aside for its own rolls when it covers more than this share of the table. */
const COVERS_TABLE = 0.6;
/** Message type the embedded panel pages post for keys meant for the table (panel_embed.js). */
const KEY_MESSAGE = "table-panel-key";
const NOTICE_MESSAGE = "table-panel-notice";
const PORTRAIT_MESSAGE = "table-panel-portrait";
/** Message type the table posts into a panel page to reload its health card. */
const REFRESH_MESSAGE = "table-panel-refresh";

/**
 * `value` if it is an http(s) URL, absolute or relative to this page (the panel sends sorl's URL,
 * absolute where MEDIA_URL is), else null: no `javascript:` or `data:` into an image.
 * @param {unknown} value
 * @returns {string | null}
 */
export function webImageUrl(value) {
  if (typeof value !== "string" || !value) return null;
  try {
    const { protocol } = new URL(value, window.location.href);
    return protocol === "http:" || protocol === "https:" ? value : null;
  } catch {
    return null;
  }
}
/**
 * The panel page that shows the health of the token `object`, named as the panel names its
 * pages: a foe's or a pet's by the token ("foe:3", "pet:4"), a character's by its source
 * ("character:5", every token of the character shows the same health). Null for other objects.
 * @param {{id: string, kind: string, data: any}} object
 * @returns {string | null}
 */
export function vitalsPage(object) {
  const source = object.kind === "token" ? sourceOf(object.data) : null;
  if (!source) return null;
  if (FOE_KINDS.has(source.kind)) return `foe:${object.id}`;
  if (source.kind === SOURCE_KINDS.pet) return `pet:${object.id}`;
  if (CHARACTER_KINDS.has(source.kind)) return `character:${source.id}`;
  return null;
}

/** A page that loads faster than this shows no loading hint at all. */
const HINT_DELAY_MS = 300;
/** Longest wait for the page's fonts after its load event before it is shown anyway. */
const FONTS_TIMEOUT_MS = 1500;

/**
 * The character fly-in: a panel sliding in from the right that embeds the compact character
 * sheet (`table:character_panel`), a companion (`table:pet_panel`), or the GM's foe panel
 * (`table:foe_panel`) in an iframe. Rolls
 * and edits inside it go through the pages' own requests and the campaign socket. Who may open
 * what is decided by the table; the server checks again when the iframe loads.
 *
 * A new page loads in a hidden iframe of its own and is shown once it has loaded with its fonts,
 * so the panel never shows a half-built page: on the first open the panel stays empty (with a
 * quiet hint after `HINT_DELAY_MS`), when switching it keeps the previous page until the new
 * one is ready.
 */
export class CharacterPanel {
  /**
   * @param {{root: HTMLElement, sheets?: SheetsProvider | null,
   *   onClose?: () => void,
   *   onPortrait?: (characterId: string | number, portrait?: {name: string, image_url: string | null}, ref?: SourceRef) => void,
   *   onNotice?: (message: string) => void,
   *   protocol?: PanelProtocol}} options  `sheets`: the host's sheet pages, a character's by its
   *   id, a foe's, pet's and vehicle's by the token's id; `protocol`: what frames that speak the
   *   sheet protocol need (none: such frames open without it)
   */
  constructor({ root, sheets = null, onClose, onPortrait, onNotice, protocol }) {
    this.root = root;
    this.sheets = sheets;
    this.onClose = onClose;
    this.onPortrait = onPortrait;
    this.onNotice = onNotice;
    this.protocol = protocol ?? null;
    /** What the open panel shows, by provider and kind (`sheetTarget`); null while closed. */
    /** @type {SheetTarget | null} */
    this.target = null;
    /**
     * The protocol of each frame that speaks it (shown and loading), once its module is in, and
     * the token data each frame's token had when it was last looked at.
     * @type {Map<HTMLIFrameElement, {spec: SheetTarget, channel: SheetChannel | null, seen: string | null, shape: Record<string, unknown> | null}>}
     */
    this._frames = new Map();
    /** The character shown in the open panel (its source id), or null while it is closed or shows a foe/pet. */
    /** @type {string | null} */
    this.characterId = null;
    /** The companion shown in the open panel (its source id), or null for a character or foe. */
    /** @type {string | null} */
    this.petId = null;
    /** The page shown in the open panel ("character:5", "foe:3", "pet:4"), or "" while closed. */
    this._openKey = "";
    /** The page the shown iframe holds; it stays loaded while the panel is closed. */
    this._loadedKey = "";
    /** The page loading in the hidden iframe (`_pending`), or "" when none loads. */
    this._pendingKey = "";
    /** @type {HTMLIFrameElement | null} */
    this._pending = null;
    /** The title shown with the pending page once it is ready. */
    this._pendingTitle = { name: "", frameLabel: /** @type {FrameLabel} */ ("character.frame") };
    /**
     * The shown document as the socket last had it, for `_followDocument`. It stays while the panel
     * is closed, like the page: a page opened again doesn't read its document again.
     * @type {{id: string, name: string, revision: number} | null}
     */
    this._document = null;
    this._hintTimer = 0;
    /** Rolls of the shown character, foe or pet the panel currently steps aside for. */
    this._asideFor = 0;

    this.element = document.createElement("aside");
    this.element.className = "table-character-panel";
    this.element.setAttribute("aria-hidden", "true");
    this.element.inert = true;

    const header = document.createElement("div");
    header.className = "table-character-panel__header";
    this.title = document.createElement("span");
    this.title.className = "table-character-panel__title";
    this.portraitButton = document.createElement("button");
    this.portraitButton.type = "button";
    this.portraitButton.className = "table-character-panel__portrait-action";
    this.portraitButton.hidden = true;
    this.portraitButton.append(icon("image"));
    this.portraitButton.addEventListener("click", () => {
      if (this.characterId != null) this.onPortrait?.(this.characterId);
    });
    /** The GM's access dialog of a document's sheet (on tables with docs only). */
    this.accessButton = document.createElement("button");
    this.accessButton.type = "button";
    this.accessButton.className = "table-character-panel__access";
    this.accessButton.hidden = true;
    this.accessButton.textContent = t("docAccess.open");
    this.accessButton.addEventListener("click", () => {
      const ref = this.target?.ref;
      if (ref?.provider === "docs") this.protocol?.onAccess?.(ref, this.title.textContent || "");
    });
    const close = document.createElement("button");
    close.type = "button";
    close.className = "table-character-panel__close";
    close.textContent = "×";
    close.title = t("character.close");
    close.setAttribute("aria-label", t("character.close"));
    close.addEventListener("click", () => this.close());
    header.append(this.title, this.portraitButton, this.accessButton, close);

    /** The shown page; empty (no src) until the first one is ready. */
    this.frame = frameElement();
    /** A thin line under the header while a slow page loads. */
    this.hint = document.createElement("div");
    this.hint.className = "table-character-panel__loading";
    this.hint.setAttribute("aria-hidden", "true");
    /** Holds the shown iframe and, on top of it, the one that is loading. */
    this.body = document.createElement("div");
    this.body.className = "table-character-panel__body";
    this.body.append(this.frame, this.hint);
    /** While the panel steps aside, the strip left on screen brings it back early. */
    this.handle = document.createElement("button");
    this.handle.type = "button";
    this.handle.className = "table-character-panel__handle";
    this.handle.textContent = "‹";
    this.handle.title = t("character.open");
    this.handle.setAttribute("aria-label", t("character.open"));
    this.handle.addEventListener("click", () => this._comeBack());
    this.element.append(header, this.body, this.handle);
    root.append(this.element);

    // Keys pressed inside the panel page never reach this window: the page forwards Escape
    // (panel_embed.js), and it is replayed here, so the topmost layer (the showcase, in the
    // capture phase) still closes first.
    window.addEventListener("message", (event) => {
      if (event.origin !== window.location.origin || event.source !== this.frame.contentWindow) return;
      const data = event.data;
      if (data?.type === NOTICE_MESSAGE && typeof data.message === "string") {
        this.onNotice?.(data.message.slice(0, 300));
        return;
      }
      // The panel's portrait button (panel_embed.js): the page was served to this user, so its
      // portrait is theirs to see.
      if (data?.type === PORTRAIT_MESSAGE && Number.isInteger(data.characterId)) {
        this.onPortrait?.(data.characterId, { name: String(data.name || "").slice(0, 200), image_url: webImageUrl(data.imageUrl) });
        return;
      }
      if (!data || data.type !== KEY_MESSAGE || data.key !== "Escape") return;
      // Dispatched on the iframe element, like a real key: window listeners then run capture
      // first (dispatched on window itself, they would run in registration order).
      this.frame.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true, cancelable: true }));
    });

    // Escape closes only the topmost layer: the showcase above the panel handles it first
    // (capture phase) and marks it handled. Pressed in the panel (its page, replayed on the
    // iframe, or its header) it closes the panel and nothing behind it; pressed on the table, the
    // table's Escape order closes the panel in its turn (`Table._onEscape`).
    window.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !this.isOpen || event.defaultPrevented) return;
      if (!(event.target instanceof Node && this.element.contains(event.target))) return;
      event.preventDefault();
      this.close();
    });

    this.protocol?.sync?.on("message", (message) => {
      for (const doc of Array.isArray(message?.docs) ? message.docs : [message?.doc]) this._followDocument(doc);
    });
  }

  get isOpen() {
    return this._openKey !== "";
  }

  /**
   * Show a character; the same character stays loaded, so its scroll position survives.
   * @param {string | number} characterId  the character's source id
   * @param {string} name
   * @param {SourceRef} [ref]  the character's source (its token's); the host's own provider's by default
   */
  open(characterId, name, ref) {
    const target = this._aliasTarget("character", String(characterId), ref ?? sourceRef(getHostId(), SOURCE_KINDS.character, characterId), null);
    if (!target) return;
    this._show(target.key, target.url, name, "character.frame", target);
    this.characterId = String(characterId);
    this.petId = null;
    this.portraitButton.hidden = !this.onPortrait;
    this.portraitButton.title = t("character.viewPortrait", { name });
    this.portraitButton.setAttribute("aria-label", this.portraitButton.title);
  }

  /** Whether foes can be shown (the host has the GM's foe panel). */
  get hasFoes() {
    return !!this.sheets?.has("foe");
  }

  /** Whether the host has a companion panel. */
  get hasPets() {
    return !!this.sheets?.has("pet");
  }

  /** Show the panel of this companion token, including its actions and health.
   * @param {string} tokenId
   * @param {string | number} petId  the pet's source id
   * @param {string} name
   * @param {SourceRef} [ref]  the pet's source
   */
  openPet(tokenId, petId, name, ref) {
    const target = this._aliasTarget("pet", tokenId, ref ?? sourceRef(getHostId(), SOURCE_KINDS.pet, petId), tokenId);
    if (!target) return;
    this._show(target.key, target.url, name, "pet.frame", target);
    this.characterId = null;
    this.petId = String(petId);
    this.portraitButton.hidden = true;
  }

  /** Whether the host has a vehicle panel. */
  get hasVehicles() {
    return !!this.sheets?.has("vehicle");
  }

  /** Show the panel of a vehicle token (VT1a: its values, read only).
   * @param {string} tokenId
   * @param {string} name
   * @param {SourceRef} [ref]  the vehicle's source
   */
  openVehicle(tokenId, name, ref) {
    const target = this._aliasTarget("vehicle", tokenId, ref ?? sourceRef(getHostId(), SOURCE_KINDS.vehicle, tokenId), tokenId);
    if (!target) return;
    this._show(target.key, target.url, name, "vehicle.frame", target);
    this.characterId = null;
    this.petId = null;
    this.portraitButton.hidden = true;
  }

  /**
   * Show the GM's panel of a foe token.
   * @param {string} tokenId
   * @param {string} name
   * @param {SourceRef} [ref]  the foe's source
   */
  openFoe(tokenId, name, ref) {
    const target = this._aliasTarget("foe", tokenId, ref ?? sourceRef(getHostId(), SOURCE_KINDS.foe, tokenId), tokenId);
    if (!target) return;
    this._show(target.key, target.url, name, "foe.frame", target);
    this.characterId = null;
    this.petId = null;
    this.portraitButton.hidden = true;
  }

  /**
   * Show a sheet the host's four keys don't open: one of the host's by provider and kind, or a
   * plugin's (a document's sheet, in a sandboxed frame).
   * @param {SheetTarget} target
   * @param {string} name
   */
  openSheet(target, name) {
    this._show(target.key, target.url, name, "sheet.frame", target);
    this.characterId = null;
    this.petId = null;
    this.portraitButton.hidden = true;
  }

  /**
   * The target of one of the host's four keys.
   * @param {AliasKey} alias
   * @param {string} id  the character's id, else the token's
   * @param {SourceRef} ref
   * @param {string | null} token
   * @returns {SheetTarget | null}
   */
  _aliasTarget(alias, id, ref, token) {
    const url = this.sheets?.page(alias, id);
    if (!url && alias !== "character") return null;
    const sheets = this.sheets;
    return {
      key: `${alias}:${id}`, url: url || "", ref, token, alias,
      sandboxed: false, v1: sheets?.v1 === true, origins: sheets?.origins ?? [], plugin: null,
    };
  }

  /**
   * @param {string} key
   * @param {string} url
   * @param {string} name
   * @param {FrameLabel} frameLabel  the iframe's accessible title
   * @param {SheetTarget} target
   */
  _show(key, url, name, frameLabel, target) {
    const previous = this._openKey;
    if (this._document?.id !== target.ref.id) this._document = null;
    // The sheet shown so far is closed for its page (§7.14 close), unless it stays.
    if (previous && previous !== key) this._channel(this.frame)?.close();
    this._openKey = key;
    this.target = target;
    this.accessButton.hidden = !(target.ref.provider === "docs" && this.protocol?.mayAccess?.());
    if (key === this._loadedKey) {
      this._cancelPending();
      this._setTitle(name, frameLabel);
    } else {
      this._pendingTitle = { name, frameLabel };
      if (key !== this._pendingKey) this._load(key, url, target);
      // Without a page on show yet the title says what is coming; otherwise it changes with the page.
      if (!this._loadedKey) this._setTitle(name, frameLabel);
    }
    this.element.removeAttribute("aria-hidden");
    this.element.inert = false;
    this.element.classList.add("is-open");
    this.root.classList.add("has-character-panel");
  }

  /**
   * @param {string} name
   * @param {FrameLabel} frameLabel
   */
  _setTitle(name, frameLabel) {
    this._title = { name, frameLabel };
    this.title.textContent = name;
    this.frame.title = t(frameLabel, { name });
    this.element.setAttribute("aria-label", name);
  }

  /**
   * Load a page in a hidden iframe beside the shown one; it takes the shown one's place when it
   * is ready (`_ready`). A plugin's page is sandboxed, and a page that speaks the protocol gets
   * its channel.
   * @param {string} key
   * @param {string} url
   * @param {SheetTarget} target
   */
  _load(key, url, target) {
    this._cancelPending();
    const frame = frameElement();
    if (target.sandboxed) frame.setAttribute("sandbox", FRAME_SANDBOX);
    if (target.v1 && this.protocol) this._attach(frame, target);
    // Transparent, not hidden: the page lays out and loads its fonts as if it were shown.
    frame.classList.add("is-pending");
    frame.inert = true;
    this._pending = frame;
    this._pendingKey = key;
    frame.addEventListener("load", () => {
      if (this._pending === frame) void this._ready(frame);
    }, { once: true });
    frame.src = url;
    this.frame.after(frame);
    window.clearTimeout(this._hintTimer);
    this._hintTimer = window.setTimeout(() => this.element.classList.add("is-loading"), HINT_DELAY_MS);
  }

  /**
   * The pending page has loaded: wait for its fonts (icons drawn with them would pop in), then
   * show it in place of the old one.
   * @param {HTMLIFrameElement} frame
   */
  async _ready(frame) {
    let fonts = null;
    try {
      fonts = frame.contentDocument?.fonts?.ready ?? null;
    } catch {
      fonts = null; // another origin (a login redirect elsewhere): show it as it is
    }
    if (fonts) await Promise.race([fonts, new Promise((resolve) => window.setTimeout(resolve, FONTS_TIMEOUT_MS))]);
    if (this._pending !== frame) return;
    const old = this.frame;
    this.frame = frame;
    this._pending = null;
    this._loadedKey = this._pendingKey;
    this._pendingKey = "";
    window.clearTimeout(this._hintTimer);
    this.element.classList.remove("is-loading");
    frame.classList.remove("is-pending");
    frame.inert = false;
    // Focus inside the old page moves to the panel instead of getting lost with it.
    const hadFocus = old.contains(document.activeElement) || document.activeElement === old;
    this._channel(old)?.close();
    this._drop(old);
    old.remove();
    const { name, frameLabel } = this._pendingTitle;
    this._setTitle(name, frameLabel);
    if (hadFocus) frame.focus({ preventScroll: true });
  }

  /**
   * Ask the panel page `page` (`vitalsPage`) to reload its health card, after the health or
   * protection of its token changed elsewhere (panel_embed.js). The page stays loaded while the
   * panel is closed, so it is asked then too; other pages are left alone. A page that answered
   * the protocol's `hello` gets its `refresh` only (one opened for a token gets it from
   * `followToken`), any other host page the legacy message; a plugin's page never the legacy one.
   * @param {string} page
   */
  refreshPage(page) {
    const frames = [];
    if (page === this._loadedKey) frames.push(this.frame);
    if (this._pending && page === this._pendingKey) frames.push(this._pending);
    for (const frame of frames) {
      const known = this._frames.get(frame);
      const channel = known?.channel;
      if (channel?.isReady) {
        if (!channel.token) channel.refresh("vitals");
      } else if (!known?.spec.sandboxed) {
        frame.contentWindow?.postMessage({ type: REFRESH_MESSAGE }, window.location.origin);
      }
    }
  }

  /**
   * The server confirmed a change of a token (`data`, its object shape as the store has it): a
   * page opened for it gets `refresh` when its data outside `data.ext` changed (§7.14), and
   * `token.changed` with the changed fields if it listed that.
   * @param {string} tokenId
   * @param {Record<string, any> | null | undefined} data
   */
  followToken(tokenId, data) {
    this._followName(tokenId, data);
    for (const known of this._frames.values()) {
      if (known.spec.token !== tokenId || !data) continue;
      const seen = tokenSignature(data);
      const before = known.shape;
      // A token without data when the frame was attached: its first data is a change too.
      const changed = seen !== known.seen;
      known.seen = seen;
      known.shape = data;
      if (changed) known.channel?.refresh("token");
      if (before && known.channel) {
        const patch = changedFields(before, data);
        if (patch) known.channel.tokenChanged(patch);
      }
    }
  }

  /**
   * The title follows the name of the token the panel was opened for: a renamed document or
   * character renames its tokens (§5.4). A panel opened by its source follows its document
   * (`_followDocument`), and a character's keeps its title.
   * @param {string} tokenId
   * @param {Record<string, any> | null | undefined} data
   */
  _followName(tokenId, data) {
    const target = this.target;
    const name = typeof data?.name === "string" ? data.name : "";
    if (!name || !target || target.token !== tokenId) return;
    this._rename(target, name);
  }

  /**
   * The title of a sheet opened by its document (a new one, or from the "Characters" drawer)
   * follows the document's name as the socket brings it: in the answers to the page's own requests
   * and in what the table's subscriptions hear. Until the name changes the title stays as it was
   * opened, which may be a token's name ("Ghoul 3"). One opened without a name gets the document's.
   * @param {any} doc
   */
  _followDocument(doc) {
    const target = this.target;
    if (!target || target.token || target.ref.provider !== "docs" || doc?.id !== target.ref.id) return;
    const { name, revision } = doc;
    if (typeof name !== "string" || !name || typeof revision !== "number") return;
    const known = this._document;
    if (known && revision < known.revision) return;
    this._document = { id: doc.id, name, revision };
    const title = this._pendingKey === target.key ? this._pendingTitle.name : this._title?.name;
    if (known ? known.name !== name : !title) this._rename(target, name);
  }

  /**
   * Another name for the sheet that is open, also while its page still loads.
   * @param {SheetTarget} target
   * @param {string} name
   */
  _rename(target, name) {
    if (this._pendingKey === target.key) {
      this._pendingTitle = { ...this._pendingTitle, name };
      if (!this._loadedKey) this._setTitle(name, this._pendingTitle.frameLabel);
    } else if (this._loadedKey === target.key && this._title && this._title.name !== name) {
      this._setTitle(name, this._title.frameLabel);
    }
  }

  /**
   * The table's skin changed: pages that listed `theme` get it.
   * @param {{skin: string, tokens: Record<string, string>}} theme
   */
  theme(theme) {
    for (const known of this._frames.values()) known.channel?.theme(theme);
  }

  /**
   * Give a frame that speaks the protocol its channel: the module loads with the first such
   * frame, the channel says `hello` at each load of the frame.
   * @param {HTMLIFrameElement} frame
   * @param {SheetTarget} target
   */
  _attach(frame, target) {
    const protocol = /** @type {PanelProtocol} */ (this.protocol);
    const data = target.token ? protocol.tokenData?.(target.token) ?? null : null;
    const known = { spec: target, channel: /** @type {SheetChannel | null} */ (null), seen: data ? tokenSignature(data) : null, shape: data ?? null };
    this._frames.set(frame, known);
    const module = loadSheetModule();
    void module.then(({ SheetChannel, contentPacks }) => {
      if (this._frames.get(frame) !== known) return;
      known.channel = new SheetChannel({
        frame,
        ref: target.ref,
        token: target.token,
        sandboxed: target.sandboxed,
        url: target.url,
        origins: target.origins,
        plugin: target.plugin,
        content: target.sandboxed && protocol.plugins ? contentPacks(protocol.plugins(), target.plugin) : null,
        documents: this._documents(target),
        sync: protocol.sync ?? null,
        capabilities: protocol.capabilities,
        context: protocol.context,
        onNotice: (message) => this.onNotice?.(message),
        onKey: () => this._replayEscape(frame),
        onPortrait: (portrait) => this.onPortrait?.(target.ref.id, portrait, target.ref),
        onOpen: (ref) => protocol.onOpen?.(ref),
      });
    }).catch((error) => console.warn("table: the sheet protocol", error));
    frame.addEventListener("load", () => {
      void module.then(() => {
        if (this._frames.get(frame) === known) known.channel?.hello();
      }).catch(() => {});
    });
  }

  /**
   * The other documents of the system for a frame: only for a sheet of the game's system whose
   * manifest has the permission `documents` (§7.14), which the server marks in the lock.
   * @param {SheetTarget} target
   */
  _documents(target) {
    const protocol = /** @type {PanelProtocol} */ (this.protocol);
    const system = target.sandboxed && target.plugin ? target.plugin : null;
    if (!system || !protocol.plugins?.().some((entry) => entry.id === system && entry.frames_url && entry.documents === true)) return null;
    return { gm: protocol.isGm?.() ?? false, creatable: protocol.creatable?.(system) ?? [] };
  }

  /**
   * The channel of a frame, if it has one yet.
   * @param {HTMLIFrameElement | null} frame
   */
  _channel(frame) {
    return frame ? this._frames.get(frame)?.channel ?? null : null;
  }

  /**
   * A frame is gone: its channel stops.
   * @param {HTMLIFrameElement} frame
   */
  _drop(frame) {
    this._frames.get(frame)?.channel?.dispose();
    this._frames.delete(frame);
  }

  /**
   * Escape pressed in the page: replayed on its iframe like a real key, so window listeners run
   * capture first (dispatched on window itself, they would run in registration order).
   * @param {HTMLIFrameElement} frame
   */
  _replayEscape(frame) {
    if (frame !== this.frame) return;
    frame.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true, cancelable: true }));
  }

  /** Stop loading a page that is no longer wanted. */
  _cancelPending() {
    window.clearTimeout(this._hintTimer);
    this.element.classList.remove("is-loading");
    if (this._pending) this._drop(this._pending);
    this._pending?.remove();
    this._pending = null;
    this._pendingKey = "";
  }

  /**
   * When the open panel shows the roller of `roll` and covers most of the table (a phone), slide
   * it aside to a handle at the edge so the roller sees the dice and the result card; the
   * returned function brings it back (once the card has faded), as does the handle.
   * @param {DiceRoll} roll
   * @returns {(() => void) | null}
   */
  stepAsideFor(roll) {
    if (!this.isOpen || !this._shows(roll)) return null;
    const width = this.root.getBoundingClientRect().width;
    if (!width || this.element.getBoundingClientRect().width < width * COVERS_TABLE) return null;
    this._asideFor += 1;
    this.element.classList.add("is-aside");
    let done = false;
    return () => {
      if (done) return;
      done = true;
      this._asideFor = Math.max(0, this._asideFor - 1);
      if (!this._asideFor) this.element.classList.remove("is-aside");
    };
  }

  get isAside() {
    return this.element.classList.contains("is-aside");
  }

  /** @param {DiceRoll} roll */
  _shows(roll) {
    const actor = roll.actor;
    const target = this.target;
    if (target && !target.alias) {
      return !!actor && sameSource(actor, target.ref) && (!target.token || roll.token_id == null || String(roll.token_id) === target.token);
    }
    if (actor?.kind === SOURCE_KINDS.pet) {
      return this.petId === String(actor.id) &&
        (roll.token_id == null || this._openKey === `pet:${roll.token_id}`);
    }
    if (actor && CHARACTER_KINDS.has(actor.kind)) return this._openKey === `character:${actor.id}`;
    if (roll.foe_token_id != null) return this._openKey === `foe:${roll.foe_token_id}`;
    return false;
  }

  _comeBack() {
    this._asideFor = 0;
    this.element.classList.remove("is-aside");
  }

  /** Slide the panel out; the sheet stays loaded until another character is opened. */
  close() {
    if (!this.isOpen) return;
    this._comeBack();
    this._channel(this.frame)?.close();
    this._openKey = "";
    this.target = null;
    this.accessButton.hidden = true;
    this.characterId = null;
    this.petId = null;
    this.element.classList.remove("is-open");
    this.element.setAttribute("aria-hidden", "true");
    this.element.inert = true;
    this.root.classList.remove("has-character-panel");
    this.onClose?.();
  }
}

/** The sandbox of a plugin's frame (`sheets/channel.js` `FRAME_SANDBOX`, §7.14). */
const FRAME_SANDBOX = "allow-scripts allow-forms allow-popups";

/**
 * What the panel's frames that speak the sheet protocol need of the table.
 * @typedef {Object} PanelProtocol
 * @property {import("./sheets/channel.js").SheetSync | null} [sync]  the socket (none: rolls and
 *   documents are refused)
 * @property {() => Set<string>} capabilities  the table's
 * @property {() => {lang: string, theme: {skin: string, tokens: Record<string, string>}}} context
 * @property {() => import("./types.js").PluginLockEntry[]} [plugins]  the page's plugin lock, for
 *   the content packs of the system's sheets
 * @property {(system: string) => {type: string, subtype: string, title: string}[]} [creatable]  the
 *   subtypes of the system the user may create
 * @property {() => boolean} [isGm]  whether the user is a game master of the table
 * @property {(tokenId: string) => Record<string, any> | null | undefined} [tokenData]  a token's
 *   confirmed object shape
 * @property {(ref: SourceRef) => void} [onOpen]  open the sheet of a document embedded in the
 *   frame's
 * @property {() => boolean} [mayAccess]  whether the access dialog is offered (the GM's, on a
 *   table with docs)
 * @property {(ref: SourceRef, name: string) => void} [onAccess]  open it for a document
 */

/**
 * What a page opened for a token follows of it: its data outside `data.ext` (§7.14).
 * @param {Record<string, any>} shape  the token's object shape
 */
function tokenSignature(shape) {
  const data = shape.data && typeof shape.data === "object" ? shape.data : {};
  const { ext: _ext, ...rest } = data;
  return JSON.stringify(rest);
}

/**
 * The fields of an object shape that differ, or null.
 * @param {Record<string, any>} before
 * @param {Record<string, any>} after
 */
function changedFields(before, after) {
  /** @type {Record<string, unknown>} */
  const patch = {};
  for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
    if (JSON.stringify(before[key]) !== JSON.stringify(after[key])) patch[key] = after[key] ?? null;
  }
  return Object.keys(patch).length ? patch : null;
}

/** An iframe for a panel page. */
function frameElement() {
  const frame = document.createElement("iframe");
  frame.className = "table-character-panel__frame";
  return frame;
}
