// @ts-check
import { emptyHint, noHints } from "./hints.js";
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { sourceGroup, sourceRef } from "./objectSource.js";
import { pickerBadges } from "./pickerBadges.js";
import { button, message } from "./ui.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").TokenSource} TokenSource */

/** Drag data type of a token source. */
const DRAG_TYPE = "application/x-taflor-token-source";
/** How long the search waits after the last key before it asks the provider. */
const SEARCH_DELAY_MS = 250;
/** The groups of a picker whose provider lists no kinds (the offline pages). */
const GROUPS = /** @type {const} */ ([
  ["character", "tokens.characters"],
  ["pet", "tokens.pets"],
  ["vehicle", "tokens.vehicles"],
  ["npc", "tokens.npcs"],
  ["plot_foe", "tokens.plotFoes"],
]);
/** A master plot's table offers its pregens as characters (`sources.player_characters`). */
const MASTER_GROUP_LABELS = /** @type {Record<string, import("./i18n.js").LabelKey>} */ ({ character: "tokens.pregens" });
/** Hints shown below a group's heading. */
const GROUP_HINTS = /** @type {Record<string, import("./i18n.js").LabelKey>} */ ({ plot_foe: "tokens.plotFoesHint" });

/**
 * GM side panel listing what the host's token source providers offer, under the provider's kinds
 * (`SourceKind`: label, the group that gathers kinds, filters). The search, the chosen kind and
 * its filters go to the provider, which does the narrowing. A source dragged onto the table (or
 * clicked: view centre) becomes a token via `object.create`; the server fills in name, image,
 * size, border and owner. A row shows the source's type and detail, the host's badges
 * (`pickerBadges`) and its health.
 */
export class TokenPicker {
  /**
   * @param {{root: HTMLElement, viewport: HTMLElement, camera: Camera, sync: Sync,
   *   tokens?: import("./types.js").TokensProvider, onError: (message: string) => void, onShowcase?: (source: import("./types.js").SourceRef) => void,
   *   snapDrop?: (at: {x: number, y: number}) => {x: number, y: number},
   *   freeDrop?: (at: {x: number, y: number}) => {x: number, y: number}, isMaster?: () => boolean,
   *   hints?: import("./types.js").EmptyHints}} options
   *   `tokens`: the host's token sources (none without); `snapDrop`: where a token dropped at a
   *   point goes (the table's snapping); `freeDrop`: where a clicked one goes, placed in the middle
   *   of the view (the nearest cell there no token takes); `isMaster`: whether it is a master
   *   plot's table, whose characters are its pregens; `hints`: what the host says when the list
   *   is empty (`tokens`, `tokenKinds`)
   */
  constructor({ root, viewport, camera, sync, tokens, onError, onShowcase, snapDrop = (at) => at, freeDrop = snapDrop, isMaster = () => false, hints = noHints() }) {
    this.hints = hints;
    /** Shows the source's image to everyone; the button is left out without it. */
    this.onShowcase = onShowcase;
    this.snapDrop = snapDrop;
    this.freeDrop = freeDrop;
    this.isMaster = isMaster;
    this.root = root;
    this.viewport = viewport;
    this.camera = camera;
    this.sync = sync;
    this.tokens = tokens;
    this.onError = onError;
    /** @type {TokenSource[] | null} */
    this.sources = null;
    /** @type {import("./types.js").SourceKindInfo[]} */
    this.kinds = [];
    /** The kind the GM narrowed the list to ("" for all) and its filters' values. */
    this.kind = "";
    /** @type {Record<string, string>} */
    this.filters = {};
    /** What the shown sources were listed for (`where`): an empty list says so by it. */
    /** @type {{q: string, kind: string, filters: Record<string, string>}} */
    this.listed = { q: "", kind: "", filters: {} };
    this._loading = false;
    /** The answer of the newest request counts, older ones are dropped. */
    this._request = 0;
    /** @type {number | undefined} */
    this._searchTimer = undefined;

    this.element = document.createElement("aside");
    this.element.className = "table-panel table-token-picker";
    this.element.hidden = true;
    this.element.setAttribute("aria-label", t("tokens.title"));

    const header = document.createElement("div");
    header.className = "table-token-picker__header";
    const title = document.createElement("div");
    title.className = "table-panel__title";
    title.textContent = t("tokens.title");
    const reload = button("↻", () => this.load(), "table-token-picker__icon-button", t("tokens.reload"));
    const close = button("×", () => this.toggle(false), "table-token-picker__icon-button", t("tokens.close"));
    header.append(title, reload, close);

    this.search = document.createElement("input");
    this.search.type = "search";
    this.search.className = "table-token-picker__search";
    this.search.placeholder = t("tokens.search");
    this.search.setAttribute("aria-label", t("tokens.search"));
    this.search.addEventListener("input", () => {
      window.clearTimeout(this._searchTimer);
      this._searchTimer = window.setTimeout(() => this.load(), SEARCH_DELAY_MS);
    });

    /** The kind select and the chosen kind's filters; empty while the provider lists no kinds. */
    this.narrow = document.createElement("div");
    this.narrow.className = "table-token-picker__narrow";

    const hint = document.createElement("div");
    hint.className = "table-panel__muted";
    hint.textContent = t("tokens.hint");

    this.list = document.createElement("div");
    this.list.className = "table-token-picker__list";

    this.element.append(header, this.search, this.narrow, hint, this.list);
    root.append(this.element);

    viewport.addEventListener("dragover", (event) => {
      if (!isSourceDrag(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    });
    viewport.addEventListener("drop", (event) => {
      if (!isSourceDrag(event) || !event.dataTransfer) return;
      event.preventDefault();
      try {
        const source = JSON.parse(event.dataTransfer.getData(DRAG_TYPE));
        this.place(source, this.camera.screenToWorld(event.clientX, event.clientY));
      } catch {
        // not one of ours
      }
    });
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /** @param {boolean} [open] */
  toggle(open = !this.isOpen) {
    this.element.hidden = !open;
    this.root.classList.toggle("has-token-picker", open);
    if (open && !this.sources && !this._loading) this.load();
    if (open) this.search.focus({ preventScroll: true });
  }

  /** What the list is narrowed to: the search, the chosen kind and its filters. */
  get where() {
    return { q: this.search.value.trim(), kind: this.kind, filters: { ...this.filters } };
  }

  /** Ask the provider for the sources of `where` and show them. */
  async load() {
    window.clearTimeout(this._searchTimer);
    const request = ++this._request;
    this._loading = true;
    // A new search or filter keeps the old list until the answer replaces it.
    if (!this.sources) this._message(t("tokens.loading"));
    const where = this.where;
    try {
      const answer = this.tokens ? await this.tokens.list(where) : { kinds: [], sources: [] };
      if (request !== this._request) return;
      this.kinds = answer.kinds;
      this.sources = answer.sources;
      this.listed = where;
    } catch (error) {
      if (request !== this._request) return;
      this.sources = null;
      const message = t("tokens.error", { message: error instanceof Error ? error.message : String(error) });
      this._message(message);
      this.onError(message);
      return;
    } finally {
      if (request === this._request) this._loading = false;
    }
    this.renderNarrow();
    this.render();
  }

  /**
   * The kind select and the chosen kind's filters, each a select of its choices (a text field
   * without choices). A change asks the provider again.
   */
  renderNarrow() {
    // The control the GM just changed is rebuilt: give it the focus back.
    const active = document.activeElement;
    const focused = active instanceof HTMLElement && this.narrow.contains(active) ? active.dataset.control : undefined;
    this.narrow.replaceChildren();
    if (!this.kinds.length) return;
    if (this.kind && !this.kinds.some((kind) => kind.kind === this.kind)) {
      this.kind = "";
      this.filters = {};
    }
    const kinds = /** @type {[string, string][]} */ ([["", t("tokens.allKinds")], ...this.kinds.map((kind) => /** @type {[string, string]} */ ([kind.kind, kind.label]))]);
    this.narrow.append(
      this._select("kind", t("tokens.allKinds"), kinds, this.kind, (value) => {
        this.kind = value;
        this.filters = {};
        this.load();
      }),
    );
    const chosen = this.kinds.find((kind) => kind.kind === this.kind);
    for (const filter of chosen?.filters ?? []) {
      const value = this.filters[filter.id] ?? "";
      const change = (/** @type {string} */ next) => {
        if (next) this.filters[filter.id] = next;
        else delete this.filters[filter.id];
        this.load();
      };
      if (filter.choices.length) {
        // Each choice under the filter's name ("Tier: 3"), as "Tier: Any": a bare "3" says nothing.
        const choices = filter.choices.map(([choice, label]) => /** @type {[string, string]} */ ([choice, `${filter.label}: ${label}`]));
        this.narrow.append(this._select(`filter.${filter.id}`, filter.label, [["", `${filter.label}: ${t("tokens.anyChoice")}`], ...choices], value, change));
      } else {
        const input = document.createElement("input");
        input.type = "search";
        input.className = "table-token-picker__filter";
        input.placeholder = filter.label;
        input.setAttribute("aria-label", filter.label);
        input.value = value;
        input.dataset.filter = filter.id;
        input.dataset.control = `filter.${filter.id}`;
        input.addEventListener("change", () => change(input.value.trim()));
        this.narrow.append(input);
      }
    }
    if (focused) /** @type {HTMLElement[]} */ ([...this.narrow.children]).find((control) => control.dataset.control === focused)?.focus();
  }

  /**
   * A select of `[value, label]` options.
   * @param {string} control  which control it is (`kind`, `filter.<id>`), to find it again
   * @param {string} label  its accessible name
   * @param {[string, string][]} options
   * @param {string} value
   * @param {(value: string) => void} onChange
   */
  _select(control, label, options, value, onChange) {
    const select = document.createElement("select");
    select.className = "table-token-picker__filter";
    select.dataset.control = control;
    select.setAttribute("aria-label", label);
    for (const [optionValue, optionLabel] of options) {
      const option = document.createElement("option");
      option.value = optionValue;
      option.textContent = optionLabel;
      option.selected = optionValue === value;
      select.append(option);
    }
    select.addEventListener("change", () => onChange(select.value));
    return select;
  }

  /**
   * The sources under their headings: the provider's kinds in its order, a kind that starts
   * another group of kinds marked (`is-group-start`); without kinds, the fallback groups.
   */
  render() {
    if (!this.sources) return;
    const sources = this.sources;
    this.list.replaceChildren();
    if (!sources.length) {
      this._empty();
      return;
    }
    if (this.kinds.length) {
      this._renderKinds(sources);
      return;
    }
    for (const [name, label] of GROUPS) {
      const group = sources.filter((source) => sourceGroup(source) === name);
      if (!group.length) continue;
      const heading = document.createElement("div");
      heading.className = "table-token-picker__group";
      heading.textContent = t((this.isMaster() && MASTER_GROUP_LABELS[name]) || label);
      this.list.append(heading);
      const hint = GROUP_HINTS[name];
      if (hint) {
        const text = document.createElement("div");
        text.className = "table-panel__muted";
        text.textContent = t(hint);
        this.list.append(text);
      }
      for (const source of group) this.list.append(this._row(source));
    }
  }

  /**
   * The sources under the provider's kinds. A source whose kind the provider didn't list comes
   * last, under its group's id.
   * @param {TokenSource[]} sources
   */
  _renderKinds(sources) {
    const listed = new Set();
    let lastGroup = null;
    /** @type {Map<string, TokenSource[]>} */
    const rest = new Map();
    for (const kind of this.kinds) {
      const group = sources.filter((source) => source.provider === kind.provider && sourceGroup(source) === kind.kind);
      if (!group.length) continue;
      const heading = document.createElement("div");
      heading.className = "table-token-picker__group";
      if (lastGroup !== null && kind.group !== lastGroup) heading.classList.add("is-group-start");
      lastGroup = kind.group;
      heading.textContent = kind.label;
      this.list.append(heading);
      for (const source of group) {
        listed.add(source);
        this.list.append(this._row(source));
      }
    }
    for (const source of sources) {
      if (listed.has(source)) continue;
      const name = sourceGroup(source);
      rest.set(name, [...(rest.get(name) ?? []), source]);
    }
    for (const [name, group] of rest) {
      const heading = document.createElement("div");
      heading.className = "table-token-picker__group is-group-start";
      heading.textContent = name;
      this.list.append(heading);
      for (const source of group) this.list.append(this._row(source));
    }
  }

  /**
   * Ask the server for a token of the source at a world position (the token's centre), in the
   * cell there when the battlemap snaps. `free` (a click, not a drop): in the nearest cell there
   * that no token takes, so tokens placed one after the other don't stack.
   * @param {{provider: string, kind: string, id: number | string}} source  a `TokenSource`, or a dragged one
   * @param {{x: number, y: number}} at
   * @param {boolean} [free]
   */
  place(source, at, free = false) {
    if (typeof source.provider !== "string" || typeof source.kind !== "string" || source.id == null || source.id === "") return;
    const point = { x: Math.round(at.x), y: Math.round(at.y) };
    const position = free ? this.freeDrop(point) : this.snapDrop(point);
    this.sync.create("token", { ...position, source: sourceRef(source.provider, source.kind, source.id) });
  }

  /**
   * The source's item, and next to it the showcase button.
   * @param {TokenSource} source
   */
  _row(source) {
    const item = this._item(source);
    const onShowcase = this.onShowcase;
    if (!onShowcase) return item;
    const row = document.createElement("div");
    row.className = "table-token-picker__row";
    const show = button(
      "",
      () => onShowcase(sourceRef(source.provider, source.kind, source.id)),
      "table-token-picker__icon-button",
      t("tokens.showcase", { name: source.name }),
    );
    show.append(icon("image"));
    show.classList.add("table-token-picker__showcase");
    row.append(item, show);
    return row;
  }

  /** @param {TokenSource} source */
  _item(source) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "table-token-picker__item";
    item.draggable = true;
    item.dataset.sourceKind = source.kind;
    item.dataset.sourceId = String(source.id);

    const portrait = document.createElement("span");
    portrait.className = "table-token-picker__portrait";
    if (source.image_url) {
      const img = document.createElement("img");
      img.src = source.image_url;
      img.alt = "";
      img.loading = "lazy";
      img.draggable = false;
      portrait.append(img);
    } else {
      portrait.textContent = (source.name || "?").trim().charAt(0).toUpperCase() || "?";
    }
    const name = document.createElement("span");
    name.className = "table-token-picker__name";
    name.textContent = source.name;
    const about = [source.type, source.detail].filter(Boolean).join(" · ");
    const badges = pickerBadges(source);
    if (about || badges) {
      const text = document.createElement("span");
      text.className = "table-token-picker__text";
      text.append(name);
      if (about) {
        const line = document.createElement("span");
        line.className = "table-token-picker__about";
        line.textContent = about;
        text.append(line);
      }
      if (badges) text.append(badges);
      item.append(portrait, text);
    } else {
      item.append(portrait, name);
    }
    if (source.health && source.health.max > 0) {
      const health = document.createElement("span");
      health.className = "table-token-picker__health";
      health.textContent = `${source.health.value}/${source.health.max}`;
      health.title = t("tokens.health", { value: source.health.value, max: source.health.max });
      item.append(health);
    }

    item.addEventListener("click", () => this.place(source, this.camera.center(), true));
    item.addEventListener("dragstart", (event) => {
      if (!event.dataTransfer) return;
      event.dataTransfer.effectAllowed = "copy";
      event.dataTransfer.setData(DRAG_TYPE, JSON.stringify({ provider: source.provider, kind: source.kind, id: source.id }));
      event.dataTransfer.setData("text/plain", source.name);
    });
    return item;
  }

  /** @param {string} text */
  _message(text) {
    this.list.replaceChildren(message(text));
  }

  /**
   * An empty list: after a search or a filter, that nothing matches; else the host's hint for the
   * chosen kind (all kinds: for the picker), or the core's text without one.
   */
  _empty() {
    const { q, kind, filters } = this.listed;
    if (q || Object.keys(filters).length) {
      this._message(t("tokens.empty"));
      return;
    }
    const hint = kind ? this.hints.tokenKinds.get(kind) : this.hints.tokens;
    this.list.replaceChildren(emptyHint(hint, t("tokens.none")));
  }
}

/** @param {DragEvent} event */
function isSourceDrag(event) {
  return !!event.dataTransfer && [...event.dataTransfer.types].includes(DRAG_TYPE);
}
