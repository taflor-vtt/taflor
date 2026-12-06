// @ts-check
import { ERROR } from "./errorCodes.js";
import { HttpError } from "./http.js";
import { t } from "./i18n.js";
import { FOLDER, folderPath, libraryErrorText } from "./library.js";
import { icon } from "./objects/icons.js";
import { readStoredFlag, writeStoredFlag } from "./storedFlag.js";
import { button, message } from "./ui.js";

/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").LibraryInfo} LibraryInfo */
/** @typedef {import("./types.js").LibraryEntry} LibraryEntry */
/** @typedef {import("./objects/icons.js").IconName} IconName */

/** Pause after the last key before a search is sent. */
const SEARCH_DELAY_MS = 250;
/** The "Add hidden" switch: off is stored, on (hidden) is the default. */
const ADD_HIDDEN_KEY = "table:add-hidden";

/** The switch as set on this page, for when storage refuses it. @type {boolean | null} */
let addHiddenSetting = null;

/** Whether the picker adds hidden from the players. */
export function addHidden() {
  return addHiddenSetting ?? readStoredFlag(ADD_HIDDEN_KEY, true);
}

/** @param {boolean} hidden */
function setAddHidden(hidden) {
  addHiddenSetting = hidden;
  writeStoredFlag(ADD_HIDDEN_KEY, hidden, true);
}

/**
 * The picture of an entry without an image, by the words providers commonly use for their kinds.
 * @param {string} kind
 * @returns {IconName}
 */
export function entryIcon(kind) {
  if (kind === FOLDER) return "book";
  if (/image|picture|map|location|handout|scene/i.test(kind)) return "image";
  if (/text|note|page|article/i.test(kind)) return "note";
  if (/token|foe|npc|character|creature|monster/i.test(kind)) return "pawn";
  return "objects";
}

/**
 * Where the GM is in one library: the search, and the folders opened from its top.
 * @typedef {{q: string, trail: {path: string, name: string}[]}} Place
 */

/**
 * The GM's "Add from the library" dialog (SPEC §6.9): one tab per library of the page config,
 * a search, the entries as cards. A click on an entry adds it near the view centre, hidden from
 * the players while "Add hidden" is on; the server places what it makes where it covers nothing
 * and answers with the new objects. A folder (`kind` "folder") opens instead; a trail above the
 * list leads back. Each library keeps its own search and folder while the page is open.
 *
 * Refusals are said in words (`libraryErrorText`); an entry that is gone reloads the list.
 */
export class LibraryPicker {
  /**
   * @param {{root: HTMLElement, library: import("./types.js").LibraryProvider | undefined,
   *   onAdded: (objects: ObjectData[]) => void, onError: (message: string) => void}} options
   *   `library`: the host's libraries (none: the picker lists nothing)
   */
  constructor({ root, library, onAdded, onError }) {
    this.provider = library;
    const libraries = library?.providers || [];
    this.libraries = libraries;
    this.onAdded = onAdded;
    this.onError = onError;
    /** World point the new objects are placed around. */
    this.at = { x: 0, y: 0 };
    /** The open library's id. */
    this.current = libraries[0]?.id ?? "";
    /** @type {Map<string, Place>} */
    this.places = new Map(libraries.map((library) => [library.id, { q: "", trail: [] }]));
    /** The open library's entries, null while none came. @type {LibraryEntry[] | null} */
    this.entries = null;
    /** The search and folder the shown entries were listed with: an add names the same (§6.9). */
    this.listed = { q: "", path: "" };
    this._busy = false;
    /** Counts browses, so an older answer never replaces a newer one. */
    this._loads = 0;
    this._searchTimer = 0;
    /** @type {HTMLElement | null} */
    this._returnFocus = null;

    this.backdrop = document.createElement("div");
    this.backdrop.className = "table-library-picker";
    this.backdrop.hidden = true;
    this.backdrop.addEventListener("pointerdown", (event) => {
      if (event.target === this.backdrop) this.close();
    });

    this.element = document.createElement("div");
    this.element.className = "table-panel table-library-picker__dialog";
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-modal", "true");
    this.element.setAttribute("aria-label", t("library.title"));
    this.element.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        this.close();
      }
    });

    const header = document.createElement("div");
    header.className = "table-library-picker__header";
    const title = document.createElement("div");
    title.className = "table-panel__title";
    title.textContent = t("library.title");
    this.hiddenInput = document.createElement("input");
    this.hiddenInput.type = "checkbox";
    this.hiddenInput.addEventListener("change", () => setAddHidden(this.hiddenInput.checked));
    const hidden = document.createElement("label");
    hidden.className = "table-library-picker__hidden";
    hidden.title = t("library.addHiddenHint");
    const hiddenText = document.createElement("span");
    hiddenText.textContent = t("library.addHidden");
    hidden.append(this.hiddenInput, hiddenText);
    this.closeButton = button("×", () => this.close(), "table-library-picker__close");
    this.closeButton.title = t("tokens.close");
    this.closeButton.setAttribute("aria-label", t("tokens.close"));
    header.append(title, hidden, this.closeButton);

    // One tab per library; a single library needs none.
    this.tabList = document.createElement("div");
    this.tabList.className = "table-settings__tabs";
    this.tabList.setAttribute("role", "tablist");
    this.tabList.hidden = libraries.length < 2;
    this.tabList.addEventListener("keydown", (event) => this._onTabKey(event));
    /** @type {Map<string, HTMLButtonElement>} */
    this.tabs = new Map();
    for (const library of libraries) {
      const tab = button(library.label, () => this.select(library.id), "table-settings__tab");
      tab.id = `table-library-tab-${library.id}`;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", "table-library-pane");
      this.tabs.set(library.id, tab);
      this.tabList.append(tab);
    }

    this.pane = document.createElement("div");
    this.pane.className = "table-library-picker__pane";
    this.pane.id = "table-library-pane";
    if (libraries.length > 1) this.pane.setAttribute("role", "tabpanel");
    this.searchInput = document.createElement("input");
    this.searchInput.type = "search";
    this.searchInput.className = "table-library-picker__search";
    this.searchInput.placeholder = t("library.search");
    this.searchInput.setAttribute("aria-label", t("library.search"));
    this.searchInput.addEventListener("input", () => {
      this._place().q = this.searchInput.value;
      window.clearTimeout(this._searchTimer);
      this._searchTimer = window.setTimeout(() => this.browse(), SEARCH_DELAY_MS);
    });
    this.searchInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this.browse();
      }
    });
    this.trail = document.createElement("nav");
    this.trail.className = "table-library-picker__trail";
    this.trail.setAttribute("aria-label", t("library.trail"));
    this.list = document.createElement("div");
    this.list.className = "table-library-picker__list";
    this.list.setAttribute("aria-live", "polite");
    this.pane.append(this.searchInput, this.trail, this.list);

    this.element.append(header, this.tabList, this.pane);
    this.backdrop.append(this.element);
    root.append(this.backdrop);
  }

  get isOpen() {
    return !this.backdrop.hidden;
  }

  /** The open library. */
  get library() {
    return this.libraries.find((library) => library.id === this.current) || null;
  }

  /**
   * Open the dialog to add around a world point. The open library is browsed again: its content
   * may have changed meanwhile.
   * @param {{x: number, y: number}} at
   */
  open(at) {
    if (!this.libraries.length) return;
    this.at = { x: at.x, y: at.y };
    this._returnFocus = /** @type {HTMLElement | null} */ (document.activeElement);
    this.backdrop.hidden = false;
    this.hiddenInput.checked = addHidden();
    this._setBusy(false);
    this.select(this.current);
  }

  close() {
    if (!this.isOpen) return;
    window.clearTimeout(this._searchTimer);
    this.backdrop.hidden = true;
    this._returnFocus?.focus({ preventScroll: true });
  }

  /**
   * Show a library with its own search and folder, and browse it.
   * @param {string} id
   */
  select(id) {
    if (!this.places.has(id)) return;
    this.current = id;
    for (const [library, tab] of this.tabs) {
      const selected = library === id;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
    }
    if (this.libraries.length > 1) this.pane.setAttribute("aria-labelledby", `table-library-tab-${id}`);
    this.searchInput.value = this._place().q;
    if (!this.isOpen) return;
    this.searchInput.focus({ preventScroll: true });
    this.browse();
  }

  /** @returns {Place} */
  _place() {
    return /** @type {Place} */ (this.places.get(this.current));
  }

  /** The open folder's path, "" at the top. */
  get path() {
    return this._place().trail.at(-1)?.path ?? "";
  }

  /** Arrow keys, Home and End move between the tabs. @param {KeyboardEvent} event */
  _onTabKey(event) {
    const ids = this.libraries.map((library) => library.id);
    const index = ids.indexOf(this.current);
    const next = {
      ArrowRight: (index + 1) % ids.length,
      ArrowLeft: (index - 1 + ids.length) % ids.length,
      Home: 0,
      End: ids.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    this.select(ids[next]);
    this.tabs.get(ids[next])?.focus({ preventScroll: true });
  }

  /** List the open library's entries for its search and folder. */
  async browse() {
    window.clearTimeout(this._searchTimer);
    const library = this.current;
    const q = this._place().q.trim();
    const path = this.path;
    const load = ++this._loads;
    this._renderTrail();
    this.entries = null;
    this.list.replaceChildren(message(t("tokens.loading")));
    /** @type {LibraryEntry[]} */
    let entries = [];
    try {
      if (this.provider) entries = await this.provider.browse(library, { q, path });
    } catch (error) {
      if (load === this._loads) this.list.replaceChildren(message(libraryErrorText(error, "browse")));
      return;
    }
    if (load !== this._loads) return;
    this.entries = entries;
    this.listed = { q, path };
    this.render();
  }

  render() {
    /** @type {LibraryEntry[]} */
    const entries = this.entries || [];
    if (!entries.length) {
      this.list.replaceChildren(message(t(this.listed.q ? "library.noMatch" : "library.empty")));
      return;
    }
    const grid = document.createElement("div");
    grid.className = "table-library-picker__grid";
    for (const entry of entries) grid.append(this._card(entry));
    this.list.replaceChildren(grid);
    this._setBusy(this._busy);
  }

  /** The way back from the open folders: the library's top, then each folder but the last. */
  _renderTrail() {
    const trail = this._place().trail;
    this.trail.hidden = !trail.length;
    if (!trail.length) {
      this.trail.replaceChildren();
      return;
    }
    const items = [];
    const top = button(this.library?.label || "", () => this._goTo(0), "table-library-picker__crumb");
    items.push(top);
    trail.forEach((step, index) => {
      const separator = document.createElement("span");
      separator.className = "table-library-picker__separator";
      separator.setAttribute("aria-hidden", "true");
      separator.textContent = "›";
      items.push(separator);
      if (index === trail.length - 1) {
        const here = document.createElement("span");
        here.className = "table-library-picker__here";
        here.setAttribute("aria-current", "location");
        here.textContent = step.name;
        items.push(here);
      } else {
        items.push(button(step.name, () => this._goTo(index + 1), "table-library-picker__crumb"));
      }
    });
    this.trail.replaceChildren(...items);
  }

  /**
   * Back to a folder of the trail (0: the library's top), with an empty search.
   * @param {number} depth
   */
  _goTo(depth) {
    const place = this._place();
    place.trail = place.trail.slice(0, depth);
    place.q = "";
    this.searchInput.value = "";
    this.browse();
    this.searchInput.focus({ preventScroll: true });
  }

  /**
   * Open a folder entry: its path, with an empty search.
   * @param {LibraryEntry} entry
   */
  openFolder(entry) {
    const place = this._place();
    place.trail = [...place.trail, { path: folderPath(entry), name: entry.name }];
    place.q = "";
    this.searchInput.value = "";
    this.browse();
  }

  /**
   * An entry: its picture (or the sign of its kind), its name, what it is and how many objects it
   * adds. The whole card adds it (or opens a folder).
   * @param {LibraryEntry} entry
   */
  _card(entry) {
    const folder = entry.kind === FOLDER;
    const count = Number.isInteger(entry.count) && Number(entry.count) > 1 ? Number(entry.count) : 1;
    const label = folder
      ? t("library.open", { name: entry.name })
      : count > 1 ? t("library.addCount", { name: entry.name, count }) : t("library.add", { name: entry.name });
    const card = button("", () => (folder ? this.openFolder(entry) : this.add(entry)), `table-library-picker__item${folder ? " is-folder" : ""}`);
    card.title = entry.name;
    card.setAttribute("aria-label", label);
    const thumb = document.createElement("span");
    thumb.className = "table-library-picker__thumb";
    if (entry.image_url && !folder) {
      const img = document.createElement("img");
      img.src = entry.image_url;
      img.alt = "";
      img.loading = "lazy";
      thumb.append(img);
    } else {
      thumb.classList.add("is-empty");
      thumb.append(icon(entryIcon(entry.kind)));
    }
    const name = document.createElement("span");
    name.className = "table-library-picker__name";
    name.textContent = entry.name;
    const meta = document.createElement("span");
    meta.className = "table-library-picker__meta";
    meta.textContent = folder ? t("library.folder") : count > 1 ? t("library.kindCount", { kind: entry.kind, count }) : entry.kind;
    card.append(thumb, name, meta);
    return card;
  }

  /**
   * Add an entry around the dialog's point, under the search and folder it was listed with.
   * @param {LibraryEntry} entry
   */
  async add(entry) {
    const provider = this.provider;
    if (this._busy || !provider) return;
    this._setBusy(true);
    const library = this.current;
    // What the list was loaded with, not the search typed since: the server lists it again.
    const { q, path } = this.listed;
    try {
      const objects = await provider.add(library, {
        entry: entry.id,
        x: this.at.x,
        y: this.at.y,
        q,
        path,
        hidden: this.hiddenInput.checked,
      });
      this.close();
      this.onAdded(objects);
    } catch (error) {
      this.onError(libraryErrorText(error, "add"));
      // Gone from the library meanwhile: the list shows what is there now.
      if (error instanceof HttpError && error.code === ERROR.objectUnknown && this.isOpen && library === this.current) {
        this._busy = false;
        this.browse();
      }
    } finally {
      this._setBusy(false);
    }
  }

  /** @param {boolean} busy */
  _setBusy(busy) {
    this._busy = busy;
    this.element.classList.toggle("is-busy", busy);
    for (const control of this.list.querySelectorAll("button")) {
      /** @type {HTMLButtonElement} */ (control).disabled = busy;
    }
  }
}
