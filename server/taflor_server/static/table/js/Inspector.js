// @ts-check
import { cssId } from "./plugins/ids.js";
import { LazyFill, perBatch } from "./batch.js";
import { FramePicker } from "./FramePicker.js";
import { IMAGE_KINDS, showcaseImageOf } from "./GmActions.js";
import { t } from "./i18n.js";
import { readImageEffect } from "./ImageEffects.js";
import { icon } from "./objects/icons.js";
import { shownKind } from "./objects/kind.js";
import { IMAGE_FRAMES, readImageFrame } from "./objects/imageFrames.js";
import { isLabel, LABEL_SIZES, NOTE_ALIGNS, NOTE_SIZES, noteFonts, noteInks, notePapers, pickerIds, readNoteLook } from "./objects/noteStyles.js";
import { MAX_BORDER_WIDTH, readBorder, readShape, SHAPES } from "./objects/token.js";
import { readTokenFrame, tokenLooks } from "./objects/tokenFrames.js";
import { hideSwitches, hideSwitchHint, hideSwitchLabel, hideSwitchTokens } from "./objects/tokenOverlays.js";
import { readStoredFlag, writeStoredFlag } from "./storedFlag.js";
import { appendEffectOptions, isEffectKind, TABLE_EFFECTS } from "./TableEffects.js";
import { ARRANGE_ACTIONS, minCount } from "./selectionGeometry.js";
import { LAYERS } from "./types.js";
import { Mounts } from "./plugins/mounts.js";
import { CORE_OWNER } from "./plugins/registry.js";
import { button, field, input, setValue } from "./ui.js";

/** @typedef {import("./selectionGeometry.js").ArrangeAction} ArrangeAction */
/** @typedef {import("./plugins/mounts.js").InspectorDef} InspectorDef */
/** @typedef {import("./access.js").Access} Access */

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./GmActions.js").GmActions} GmActions */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").Player} Player */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./objects/noteStyles.js").NoteStyle} NoteStyle */
/** @typedef {import("./objects/noteStyles.js").NoteFont} NoteFont */
/** @typedef {import("./objects/noteStyles.js").NoteSize} NoteSize */
/** @typedef {import("./objects/noteStyles.js").NoteAlign} NoteAlign */
/** @typedef {import("./objects/noteStyles.js").NoteInk} NoteInk */

/** Phones: the panel is a bottom sheet (see table.css), collapsed to its title by default. */
const SHEET_QUERY = "(max-width: 576px)";
const SHEET_STORAGE_KEY = "table.inspectorExpanded";
/**
 * Room in screen px kept around the selection when the camera brings it above the sheet: the
 * step arrows (44 px and an 8 px gap) and a little air; below a token, also its name, which the
 * lower arrow sits under. The top keeps clear of the back link.
 */
const REVEAL_MARGIN = 60;
const REVEAL_BELOW = 92;
const REVEAL_TOP = 56;
/**
 * GM panel for the selected object(s): name, visibility, lock, layer, stacking, which players
 * control them, for tokens their frame, colour and shape, for notes their paper, font, size and alignment (text labels also their ink) and for images and battlemaps their
 * animated effect and frame, for dice their type, value (set or rolled) and skin. With several
 * objects selected, every change applies to all of them; mixed values show as indeterminate /
 * empty. A player who selects dice gets their part alone, its controls as far as they may use
 * them (access.js `mayRollDie`, `mayChangeDieSkin`).
 *
 * Its parts are the fieldsets of the `ui.inspector` mount point (SPEC §7.9): the core's, built
 * here and registered in their order, then the plugins' and those of the selected objects' kinds
 * (`KindDef.inspector`). Each shows while one of the selected objects is of its kind and its
 * `when` says so, and gets the selected objects of its kind.
 *
 * On phones it is a bottom sheet that shows only its title until expanded. When a new selection
 * or expanding it would put the selection (with its step arrows) under the sheet, the camera
 * pans it into view above.
 */
export class Inspector {
  /**
   * @param {{root: HTMLElement, store: ObjectStore, selection: Selection, actions: GmActions,
   *   players: Player[], camera?: Camera, onError?: (message: string) => void,
   *   keepActions?: (object: TableObject) => {label: string, run: () => void}[],
   *   keptOf?: (object: TableObject) => {name: string, url: string | null} | null,
   *   onShowcase?: ((image: TableObject) => void) | null, mounts?: Mounts}} options
   *   `keepActions`: what the host's libraries can keep an object as ("Keep as …"), none for most
   *   objects; `keptOf`: what a library kept of the object, if the table knows it, shown
   *   instead of the keep buttons; `onShowcase`: shows an image to everyone (the GM's "Show
   *   image to everyone" of a single image), none without a showcase.
   *   What shows follows the store's `access`: the whole panel for who manages the table; for a
   *   player the look controls the GM allows for the notes they control, or, while players edit
   *   everything, the whole panel for objects they may move, but for the GM's fields
   */
  constructor({
    root,
    store,
    selection,
    actions,
    players,
    camera,
    onError = () => {},
    keepActions = () => [],
    keptOf = () => null,
    onShowcase = null,
    mounts = new Mounts(),
  }) {
    this.mounts = mounts;
    /**
     * The fieldsets on the panel, by mount id: their element and, for a plugin's, whether it is
     * mounted and what shows the objects again.
     * @type {Map<string, {def: InspectorDef, element: HTMLElement, mounted: boolean, show: ((objects: TableObject[]) => void) | null}>}
     */
    this._parts = new Map();
    /** While `update` shows the parts (see the mount point's `change`). */
    this._updating = false;
    /** The kinds whose `KindDef.inspector` fieldsets are registered. @type {Set<string>} */
    this._kindsMounted = new Set();
    this.onError = onError;
    this.keepActions = keepActions;
    this.keptOf = keptOf;
    this.onShowcase = onShowcase;
    this.camera = camera || null;
    this.store = store;
    this.selection = selection;
    this.actions = actions;
    this.players = players;
    /** @type {TableObject[]} */
    this.objects = [];

    this.element = document.createElement("form");
    this.element.className = "table-panel table-inspector";
    this.element.hidden = true;
    this.element.addEventListener("submit", (event) => event.preventDefault());

    this.title = document.createElement("div");
    this.title.className = "table-panel__title";
    // The sheet's handle on phones; hidden on wider screens, where the panel is always open.
    this.toggle = document.createElement("button");
    this.toggle.type = "button";
    this.toggle.className = "table-inspector__toggle";
    this.toggle.append(icon("arrowUp"));
    this.toggle.addEventListener("click", () => this._setExpanded(!this.expanded));
    const head = document.createElement("div");
    head.className = "table-inspector__head";
    head.append(this.title, this.toggle);
    this._sheet = typeof window.matchMedia === "function" ? window.matchMedia(SHEET_QUERY) : null;
    /** Ids of the selection last brought into view, so store updates don't pan again. */
    this._revealed = "";
    this._revealFrame = 0;
    this._setExpanded(readStoredFlag(SHEET_STORAGE_KEY, false), false);

    this.nameInput = input("text");
    this.nameInput.maxLength = 200;
    this.nameField = field(t("inspector.name"), this.nameInput, "is-wide");
    this.nameInput.addEventListener("change", () => {
      if (this.objects.length === 1) this.actions.rename(this.objects[0].id, this.nameInput.value.trim());
    });

    this.hiddenInput = input("checkbox");
    this.hiddenInput.addEventListener("change", () => this.actions.setHidden(this._ids(), this.hiddenInput.checked));
    this.lockedInput = input("checkbox");
    this.lockedInput.addEventListener("change", () => this.actions.setLocked(this._ids(), this.lockedInput.checked));
    /**
     * The GM's "Players see …" switches of the token overlays (`hideSwitches`), one checkbox each,
     * checked while players see it. They lie in the panel's flow (`data-player-view`, `display:
     * contents`) and are built again when the overlays change.
     */
    this.playerView = document.createElement("div");
    this.playerView.dataset.playerView = "";
    /** @type {{field: HTMLElement, box: HTMLInputElement, hideSwitch: import("./objects/tokenOverlays.js").HideSwitch}[]} */
    this.playerViewFields = [];
    /** The switches the fields were built for. @type {readonly object[] | null} */
    this.playerViewFor = null;

    this.layerSelect = select(LAYERS.map((layer) => [layer, t(`layer.${layer}`)]));
    this.layerField = field(t("inspector.layer"), this.layerSelect);
    this.layerSelect.addEventListener("change", () => {
      const layer = /** @type {Layer} */ (this.layerSelect.value);
      if (LAYERS.includes(layer)) this.actions.setLayer(this._ids(), layer);
    });

    const stack = document.createElement("div");
    stack.className = "table-panel__row";
    stack.append(
      button(t("inspector.front"), () => this.actions.bringToFront(this._ids()), "table-panel__button"),
      button(t("inspector.back"), () => this.actions.sendToBack(this._ids()), "table-panel__button"),
    );

    this.arrangeGroup = document.createElement("div");
    this.arrangeGroup.className = "table-panel__row table-inspector__arrange table-inspector__gm";
    this.arrangeSelect = select(ARRANGE_ACTIONS.map((action) => [action, t(`arrange.${action}`)]));
    this.arrangeSelect.value = "left";
    this.arrangeGroup.append(
      field(t("arrange.title"), this.arrangeSelect, "is-wide"),
      button(t("arrange.apply"), () => this.actions.arrange(this._ids(),
        /** @type {Parameters<GmActions["arrange"]>[1]} */ (this.arrangeSelect.value)), "table-panel__button"),
    );

    this.controllers = document.createElement("fieldset");
    this.controllers.className = "table-panel__group table-inspector__gm";
    const legend = document.createElement("legend");
    legend.textContent = t("inspector.controlledBy");
    this.controllers.append(legend);
    /** @type {Map<number, HTMLInputElement>} */
    this.playerInputs = new Map();
    if (!players.length) {
      const empty = document.createElement("div");
      empty.className = "table-panel__muted";
      empty.textContent = t("inspector.noPlayers");
      this.controllers.append(empty);
    }
    for (const player of players) {
      const box = input("checkbox");
      box.addEventListener("change", () => this.actions.setController(this._ids(), player.user_id, box.checked));
      this.playerInputs.set(player.user_id, box);
      this.controllers.append(field(player.name, box, "is-check"));
    }

    this.borderGroup = document.createElement("fieldset");
    this.borderGroup.className = "table-panel__group";
    const borderLegend = document.createElement("legend");
    borderLegend.textContent = t("border.title");
    this.colorInput = input("color");
    this.widthInput = input("range", { min: "0", max: String(MAX_BORDER_WIDTH), step: "1" });
    // The width is the classic frame's line; other frames draw their own.
    this.widthField = field(t("border.width"), this.widthInput);
    this.shapeSelect = select(SHAPES.map((shape) => [shape, t(`shape.${shape}`)]));
    // The frame is a button with the current one; its menu of every frame opens beside the panel.
    this.framePicker = new FramePicker({
      root,
      panel: this.element,
      onPick: (frame) => this.actions.setFrame(this._tokenIds(), frame),
    });
    this.borderGroup.append(
      borderLegend,
      this.framePicker.element,
      field(t("border.color"), this.colorInput),
      this.widthField,
      field(t("border.shape"), this.shapeSelect),
    );
    // Live preview while dragging / picking, sent on change.
    this.colorInput.addEventListener("input", () => this._border({ color: this.colorInput.value }, false));
    this.colorInput.addEventListener("change", () => this._border({ color: this.colorInput.value }, true));
    this.widthInput.addEventListener("input", () => this._border({ width: Number(this.widthInput.value) }, false));
    this.widthInput.addEventListener("change", () => this._border({ width: Number(this.widthInput.value) }, true));
    this.shapeSelect.addEventListener("change", () => {
      const shape = /** @type {import("./objects/token.js").TokenShape} */ (this.shapeSelect.value);
      if (SHAPES.includes(shape)) this.actions.setShape(this._tokenIds(), shape);
    });

    this.noteGroup = document.createElement("fieldset");
    this.noteGroup.className = "table-panel__group table-inspector__notes";
    const noteLegend = document.createElement("legend");
    this.noteLegend = noteLegend;
    // Papers, fonts and inks: the registries' (the `papers` plugin's and the core's), filled in
    // `_fillNoteLooks` when the panel shows after one of them changed (`_lazyFills`).
    this.noteStyleSelect = select([]);
    this.noteFontSelect = select([]);
    this.noteSizeSelect = select(Object.entries(NOTE_SIZES).map(([id, size]) => [id, t(size.label)]));
    this.noteAlignSelect = select(Object.entries(NOTE_ALIGNS).map(([id, label]) => [id, t(label)]));
    this.noteGroup.append(
      noteLegend,
      field(t("note.style"), this.noteStyleSelect),
      field(t("note.font"), this.noteFontSelect),
      field(t("note.size"), this.noteSizeSelect),
      field(t("note.align"), this.noteAlignSelect),
    );
    const inks = this._buildInks();
    this.inkField = inks.group;
    this.inkInputs = inks.inputs;
    this.inkName = inks.name;
    this.inkTiles = inks.tiles;
    this.noteGroup.append(inks.group);
    // Hidden until something is selected: filled by the first `update` that shows the panel,
    // and while it shows once per batch of registrations (S5-L).
    const shown = () => !this.element.hidden;
    const noteLooks = new LazyFill(() => this._fillNoteLooks(), { shown, refresh: () => this.update() });
    for (const registry of [notePapers(), noteFonts(), noteInks()]) registry.on("change", noteLooks.changed);
    /** The note look controls (their rows) by the permission (permissions.js) that guards them. */
    this.noteControls = {
      style: this.noteStyleSelect.closest("label") || this.noteStyleSelect,
      font: this.noteFontSelect.closest("label") || this.noteFontSelect,
      size: this.noteSizeSelect.closest("label") || this.noteSizeSelect,
      align: this.noteAlignSelect.closest("label") || this.noteAlignSelect,
      color: this.inkField,
    };
    this.noteStyleSelect.addEventListener("change", () => {
      const style = /** @type {NoteStyle} */ (this.noteStyleSelect.value);
      const paper = notePapers().get(style);
      // A new paper brings its own font.
      if (paper) this.actions.setNoteLook(this._noteIds(), { style, font: paper.font ?? "default" });
    });
    this.noteFontSelect.addEventListener("change", () => {
      const font = /** @type {NoteFont} */ (this.noteFontSelect.value);
      if (noteFonts().has(font)) this.actions.setNoteLook(this._noteIds(), { font });
    });
    this.noteSizeSelect.addEventListener("change", () => {
      const size = /** @type {NoteSize} */ (this.noteSizeSelect.value);
      if (Object.hasOwn(NOTE_SIZES, size)) this.actions.setNoteLook(this._noteIds(), { size });
    });
    this.noteAlignSelect.addEventListener("change", () => {
      const align = /** @type {NoteAlign} */ (this.noteAlignSelect.value);
      if (Object.hasOwn(NOTE_ALIGNS, align)) this.actions.setNoteLook(this._noteIds(), { align });
    });

    this.effectGroup = document.createElement("fieldset");
    this.effectGroup.className = "table-panel__group";
    const effectLegend = document.createElement("legend");
    effectLegend.textContent = t("effect.title");
    this.effectSelect = select([]);
    appendEffectOptions(this.effectSelect, (key) => t(/** @type {any} */ (key)));
    // The selected images' effect again once its plugin registers it (after the refill above).
    // After the picker's own refill, which comes once per batch too.
    TABLE_EFFECTS.on("change", perBatch(() => {
      const images = (this.objects ?? []).filter((object) => IMAGE_KINDS.has(object.kind));
      if (images.length && !this.element.hidden) this._showEffect(images);
    }));
    this.effectIntensityInput = input("range", { min: "10", max: "100", step: "5" });
    this.effectIntensityField = field(t("effect.intensity"), this.effectIntensityInput);
    const effectHint = document.createElement("p");
    effectHint.className = "table-panel__muted";
    effectHint.textContent = t("effect.imageHint");
    this.effectGroup.append(effectLegend, field(t("effect.kind"), this.effectSelect), this.effectIntensityField, effectHint);
    this.effectSelect.addEventListener("change", () => {
      const kind = this.effectSelect.value;
      if (isEffectKind(kind)) this.actions.setImageEffect(this._imageIds(), { kind });
    });
    const intensity = () => Number(this.effectIntensityInput.value) / 100;
    this.effectIntensityInput.addEventListener("input", () => this.actions.setImageEffect(this._imageIds(), { intensity: intensity() }, false));
    this.effectIntensityInput.addEventListener("change", () => this.actions.setImageEffect(this._imageIds(), { intensity: intensity() }));

    this.imageFrameGroup = document.createElement("fieldset");
    this.imageFrameGroup.className = "table-panel__group";
    const imageFrameLegend = document.createElement("legend");
    imageFrameLegend.textContent = t("imageFrame.title");
    const imageFrameHint = document.createElement("p");
    imageFrameHint.className = "table-panel__muted";
    imageFrameHint.textContent = t("imageFrame.hint");
    // "none" stands for no frame: "" is the select's blank for differing frames. The frames are
    // the `imageFrames` registry's (`_fillImageFrames`), filled when the panel shows.
    this.imageFrameSelect = select([["none", t("imageFrame.none")]]);
    const imageFrames = new LazyFill(() => this._fillImageFrames(), { shown, refresh: () => this.update() });
    /** The pickers filled from registries when the panel shows (`update`). */
    this._lazyFills = [noteLooks, imageFrames];
    this.imageFrameSelect.addEventListener("change", () => {
      const value = this.imageFrameSelect.value;
      if (value === "none" || IMAGE_FRAMES.has(value)) {
        this.actions.setImageFrame(this._imageIds(), value === "none" ? null : value);
      }
    });
    this.imageFrameGroup.append(imageFrameLegend, field(t("imageFrame.title"), this.imageFrameSelect), imageFrameHint);

    // "Show image to everyone" for a single image (the GM's): off, with a hint, while players
    // don't see it.
    this.showcaseGroup = document.createElement("fieldset");
    this.showcaseGroup.className = "table-panel__group table-inspector__showcase table-inspector__gm";
    const showcaseLegend = document.createElement("legend");
    showcaseLegend.textContent = t("showcase.title");
    /** The image the group shows for. @type {TableObject | null} */
    this.showcaseImage = null;
    this.showcaseButton = button(t("menu.showcase"), () => {
      const image = this.showcaseImage && this.store.get(this.showcaseImage.id);
      if (image && showcaseImageOf(image)) this.onShowcase?.(image);
    }, "table-panel__button");
    this.showcaseHint = document.createElement("p");
    this.showcaseHint.className = "table-panel__muted";
    this.showcaseHint.id = "table-inspector-showcase-hint";
    this.showcaseHint.textContent = t("showcase.hiddenHint");
    const showcaseRow = document.createElement("div");
    showcaseRow.className = "table-panel__row";
    showcaseRow.append(this.showcaseButton);
    this.showcaseGroup.append(showcaseLegend, showcaseRow, this.showcaseHint);

    // "Keep as …" for an object a library keeps (the GM's).
    this.keepGroup = document.createElement("fieldset");
    this.keepGroup.className = "table-panel__group table-inspector__keep table-inspector__gm";
    const keepLegend = document.createElement("legend");
    keepLegend.textContent = t("library.keepLegend");
    this.keepRow = document.createElement("div");
    this.keepRow.className = "table-panel__row";
    this.keepGroup.append(keepLegend, this.keepRow);

    // Visibility, lock, layer and controllers stay the GM's (`is-editor` hides them).
    const hiddenField = field(t("inspector.hidden"), this.hiddenInput, "is-check");
    const lockedField = field(t("inspector.locked"), this.lockedInput, "is-check");
    for (const gmOnly of [hiddenField, lockedField, this.layerField]) {
      gmOnly.classList.add("table-inspector__gm");
    }
    this.element.append(head);
    this._registerCore({ hiddenField, lockedField, stack });
    this._renderParts();
    // A fieldset that comes or goes while the panel shows: shown at once (not from within an
    // update, which registers the kinds' fieldsets itself).
    mounts.inspector.on("change", () => {
      this._renderParts();
      if (!this.element.hidden && !this._updating) this.update();
    });
    root.append(this.element);

    const refresh = () => this.update();
    selection.on("change", refresh);
    // What the user may do changed: the panel and its parts follow (`Mounts.applyAccess`).
    mounts.on("access", refresh);
    store.on("changed", (object) => {
      if (this.objects.includes(object)) this.update();
    });
    store.on("removed", refresh);
    store.on("state", refresh);
    // "Standard" shows the player's (or the GM's) current choice; a frame's plugin that registers
    // after the state (or stops) changes the frames too.
    tokenLooks.on("change", () => {
      if (!this.element.hidden) this.update();
    });
    IMAGE_FRAMES.on("change", imageFrames.changed);
  }

  /** The image frame picker's frames after "none": every registered one, in the registry's order. */
  _fillImageFrames() {
    const options = [...this.imageFrameSelect.options];
    for (const option of options.slice(options.findIndex((option) => option.value === "none") + 1)) option.remove();
    for (const { id } of IMAGE_FRAMES.list()) {
      const option = document.createElement("option");
      option.value = id;
      option.textContent = IMAGE_FRAMES.label(id);
      this.imageFrameSelect.append(option);
    }
  }

  /**
   * The ink field of text labels: tiles (`_fillNoteLooks`), each showing letters in its ink with
   * the outline, the way the label draws them, and named by the ink. A paper has no ink.
   */
  _buildInks() {
    const group = document.createElement("div");
    group.className = "table-panel__field is-wide table-inspector__ink-field";
    const title = document.createElement("span");
    title.id = "table-inspector-ink-title";
    title.textContent = t("note.ink");
    const tiles = document.createElement("div");
    tiles.className = "table-inspector__inks";
    tiles.setAttribute("role", "radiogroup");
    tiles.setAttribute("aria-labelledby", title.id);
    /** @type {Map<NoteInk, HTMLInputElement>} */
    const inputs = new Map();
    const name = document.createElement("span");
    name.className = "table-inspector__frame-name";
    group.append(title, tiles, name);
    return { group, inputs, name, tiles };
  }

  /**
   * The paper and font pickers and the ink tiles from their registries: the plugins' entries,
   * then the core's (`pickerIds`). A value no longer offered shows blank until the next update.
   */
  _fillNoteLooks() {
    /** @param {HTMLSelectElement} control @param {import("./plugins/registry.js").Registry<{label: string}>} registry */
    const fill = (control, registry) => {
      const value = control.value;
      const options = pickerIds(registry).map((id) => new Option(registry.label(id), id));
      control.replaceChildren(/** @type {HTMLOptionElement} */ (control.options[0]), ...options);
      control.value = value;
    };
    fill(this.noteStyleSelect, notePapers());
    fill(this.noteFontSelect, noteFonts());
    this.inkInputs.clear();
    const tiles = [];
    const inks = noteInks();
    for (const ink of pickerIds(inks)) {
      const name = inks.label(ink);
      const tile = document.createElement("label");
      tile.className = "table-inspector__ink";
      tile.dataset.noteInk = cssId(ink);
      tile.title = name;
      const radio = input("radio");
      radio.name = "table-inspector-ink";
      radio.value = ink;
      radio.setAttribute("aria-label", name);
      radio.addEventListener("change", () => {
        if (radio.checked) this.actions.setNoteLook(this._labelIds(), { ink });
      });
      const sample = document.createElement("span");
      sample.className = "table-inspector__ink-sample";
      sample.setAttribute("aria-hidden", "true");
      sample.textContent = "Aa";
      tile.append(radio, sample);
      tiles.push(tile);
      this.inkInputs.set(ink, radio);
    }
    this.inkTiles.replaceChildren(...tiles);
  }

  /**
   * The selected object's "Keep as …" buttons, or what a library kept of it with a link to it;
   * hidden for several objects, players and what no library keeps.
   * @param {TableObject[]} objects
   * @param {boolean} gm
   */
  _showKeep(objects, gm) {
    const object = objects.length === 1 && gm ? objects[0] : null;
    const kept = object ? this.keptOf(object) : null;
    const actions = object && !kept ? this.keepActions(object) : [];
    this.keepGroup.hidden = !kept && !actions.length;
    if (!kept) {
      this.keepRow.replaceChildren(...actions.map((action) => button(action.label, () => action.run(), "table-panel__button")));
      return;
    }
    const line = document.createElement("p");
    line.className = "table-panel__muted table-inspector__kept";
    line.textContent = kept.name ? t("library.keptAs", { name: kept.name }) : t("library.keptAlready");
    if (kept.url) {
      const link = document.createElement("a");
      link.className = "table-inspector__kept-link";
      link.href = kept.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = t("library.openKept");
      line.append(" ", link);
    }
    this.keepRow.replaceChildren(line);
  }

  /**
   * Show the tokens' frame on the picker: their shared choice ("" Standard, null when they
   * differ), Standard as the first token's default frame, in its shape and colour.
   * @param {TableObject[]} tokens
   */
  _showFrames(tokens) {
    const own = tokens.map((token) => readTokenFrame(token.data.data) || "");
    this.framePicker.set({
      value: own.every((frame) => frame === own[0]) ? own[0] : null,
      fallback: tokenLooks.defaultFor(tokens[0].data),
      shape: readShape(tokens[0].data.data),
      color: readBorder(tokens[0].data.data).color,
    });
    // The width only draws the classic frame.
    this.widthField.hidden = !tokens.every((token) => tokenLooks.frameFor(token.data) === "classic");
  }

  /**
   * Show the panel for the current selection when the user is the GM, or a player who edits
   * everything (without the GM's fields) or may restyle the selected notes.
   */
  update() {
    this.objects = [...this.selection.ids]
      .map((id) => this.store.get(id))
      .filter(/** @returns {o is TableObject} */ (o) => !!o);
    const objects = this.objects;
    const access = this.store.access;
    const gm = access.mayManage;
    const movable = objects.length > 0 && objects.every((object) => access.mayEdit(object));
    const editor = access.editsAll && movable;
    /** A note property the user may set (permissions.js). @param {string} what */
    const playerMay = (what) => access.may("note", what);
    // A player gets the note look controls of the notes they control, as far as the GM allows.
    const playerNotes =
      !gm &&
      !editor &&
      movable &&
      objects.every((object) => object.kind === "note") &&
      // The colour switch guards a label's ink; a paper's colour has no control here.
      Object.keys(this.noteControls).some((what) => playerMay(what) && (what !== "color" || objects.every((object) => isLabel(object.data.data))));
    // A player gets the parts for players of the kinds they select (the plugin dice's), their
    // controls as far as they may.
    const playerParts = !gm && !editor && objects.length > 0 && !access.readOnly && objects.every((object) => this._hasPlayerPart(object.kind));
    this.element.classList.toggle("is-player", playerNotes || playerParts);
    this.element.classList.toggle("is-editor", editor);
    for (const [what, row] of Object.entries(this.noteControls)) row.hidden = !gm && !editor && !playerMay(what);
    // A kind edited elsewhere (`inspector: false`: GM info in its card, which knows its rules).
    this.element.hidden = !(gm || editor || playerNotes || playerParts) || !objects.length || objects.some((object) => object.kindDef.noInspector);
    if (this.element.hidden) {
      this._revealed = "";
      this.framePicker.close();
      return;
    }
    const key = this._ids().join(" ");
    if (key !== this._revealed) {
      this._revealed = key;
      // Another selection: a menu opened for the last one closes.
      this.framePicker.close();
      this._scheduleReveal();
    }

    // The pickers the registries changed while the panel was hidden.
    for (const fill of this._lazyFills) fill.flush();
    const single = objects.length === 1;
    const fallback = fallbackNameOf(objects[0]) || t("inspector.title");
    this.title.textContent = single ? objects[0].data.name || fallback : t("inspector.titleMany", { count: objects.length });
    this._updating = true;
    try {
      this._showParts(objects, access);
    } finally {
      this._updating = false;
    }
  }

  /**
   * Register the core's parts in their order (owner "core"): each with its element, the kinds it
   * is for, when it shows and how it shows the selected objects of its kinds.
   * @param {{hiddenField: HTMLElement, lockedField: HTMLElement, stack: HTMLElement}} parts
   */
  _registerCore({ hiddenField, lockedField, stack }) {
    const gm = (/** @type {Access} */ access) => access.mayManage;
    const single = () => this.objects.length === 1;
    /** @type {[string, InspectorDef][]} */
    const core = [
      ["name", { kind: "*", element: this.nameField, when: single, show: (objects) => setValue(this.nameInput, objects[0].data.name, true) }],
      ["hidden", { kind: "*", element: hiddenField, show: (objects) => setCheck(this.hiddenInput, objects.map((object) => object.data.hidden)) }],
      ["locked", { kind: "*", element: lockedField, show: (objects) => setCheck(this.lockedInput, objects.map((object) => object.data.locked)) }],
      ["player-view", {
        kind: "*",
        element: this.playerView,
        when: (objects, access) => gm(access) && hideSwitches().some((hideSwitch) => hideSwitchTokens(hideSwitch, objects).length > 0),
        show: (objects) => this._showPlayerView(objects),
      }],
      // Kinds that always lie on their layer (measures) offer no choice.
      ["layer", {
        kind: "*",
        element: this.layerField,
        when: (objects) => !objects.some((object) => object.kindDef?.layerFixed),
        show: (objects) => {
          const layers = new Set(objects.map((object) => object.data.layer));
          setValue(this.layerSelect, layers.size === 1 ? [...layers][0] : "", true);
        },
      }],
      ["stack", { kind: "*", element: stack }],
      ["arrange", {
        kind: "*",
        element: this.arrangeGroup,
        when: (_objects, access) => gm(access) && this.actions.arrangementObjects(this._ids()).length >= 2,
        show: () => {
          const arrangeCount = this.actions.arrangementObjects(this._ids()).length;
          for (const option of this.arrangeSelect.options) option.disabled = arrangeCount < minCount(/** @type {ArrangeAction} */ (option.value));
          if (arrangeCount < minCount(/** @type {ArrangeAction} */ (this.arrangeSelect.value))) this.arrangeSelect.value = "left";
        },
      }],
      ["controllers", {
        kind: "*",
        element: this.controllers,
        show: (objects) => {
          for (const [userId, box] of this.playerInputs) setCheck(box, objects.map((object) => object.data.controlled_by.includes(userId)));
        },
      }],
      ["border", { kind: "token", element: this.borderGroup, show: (tokens) => this._showBorder(tokens), hide: () => this.framePicker.close() }],
      ["note", { kind: "note", element: this.noteGroup, show: (notes) => this._showNotes(notes) }],
      ["effect", { kind: [...IMAGE_KINDS], element: this.effectGroup, show: (images) => this._showEffect(images) }],
      ["image-frame", {
        kind: [...IMAGE_KINDS],
        element: this.imageFrameGroup,
        show: (images) => {
          const frames = new Set(images.map((image) => readImageFrame(image.data.data) || "none"));
          setValue(this.imageFrameSelect, frames.size === 1 ? [...frames][0] : "", true);
        },
      }],
      ["showcase", {
        kind: "image",
        element: this.showcaseGroup,
        when: (objects, access) => objects.length === 1 && gm(access) && !!this.onShowcase && !!objects[0].data.url,
        show: ([image]) => {
          this.showcaseImage = image;
          const seen = showcaseImageOf(image);
          this.showcaseButton.disabled = !seen;
          this.showcaseHint.hidden = seen;
          if (seen) this.showcaseButton.removeAttribute("aria-describedby");
          else this.showcaseButton.setAttribute("aria-describedby", this.showcaseHint.id);
        },
      }],
      ["keep", {
        kind: "*",
        element: this.keepGroup,
        when: (objects, access) => objects.length === 1 && gm(access) && (!!this.keptOf(objects[0]) || this.keepActions(objects[0]).length > 0),
        show: (objects) => this._showKeep(objects, true),
      }],
    ];
    for (const [id, def] of core) this.mounts.inspector.register(id, def, CORE_OWNER);
  }

  /**
   * Put the mount point's fieldsets on the panel in their order: the core's ready-made parts,
   * then a fieldset with its legend for each plugin's, filled the first time it shows.
   */
  _renderParts() {
    const entries = this.mounts.inspector.list();
    const ids = new Set(entries.map((entry) => entry.id));
    for (const [id, part] of this._parts) {
      if (ids.has(id)) continue;
      part.element.remove();
      this._parts.delete(id);
    }
    for (const { id, def } of entries) {
      let part = this._parts.get(id);
      if (!part) {
        const element = def.element ?? this._fieldset(id, def.label ?? "");
        part = { def, element, mounted: false, show: null };
        this._parts.set(id, part);
      }
      // A part for players stays on a player's panel (`is-player`).
      part.element.classList.toggle("table-inspector__players", def.players === true);
      this.element.append(part.element);
    }
  }

  /**
   * Whether a part for players (`InspectorDef.players`) is for objects of `kind`.
   * @param {string} kind
   */
  _hasPlayerPart(kind) {
    for (const { def } of this.mounts.inspector.list()) {
      if (def.players === true && def.kind !== "*" && [def.kind].flat().includes(kind)) return true;
    }
    return false;
  }

  /**
   * A plugin's fieldset: its legend, then the body its `mount` fills.
   * @param {string} id
   * @param {string} label
   */
  _fieldset(id, label) {
    const element = document.createElement("fieldset");
    element.className = "table-panel__group table-inspector__plugin";
    element.dataset.mount = id;
    const legend = document.createElement("legend");
    legend.textContent = label;
    const body = document.createElement("div");
    body.className = "table-inspector__plugin-body";
    element.append(legend, body);
    element.hidden = true;
    return element;
  }

  /**
   * Show each part for the selected objects of its kinds, as its `when` says. The fieldsets of
   * the selected kinds' definitions (`KindDef.inspector`) join the mount point first.
   * @param {TableObject[]} objects
   * @param {Access} access
   */
  _showParts(objects, access) {
    this._mountKindFieldsets(objects);
    for (const part of this._parts.values()) {
      const { def } = part;
      const kinds = def.kind === "*" ? null : Array.isArray(def.kind) ? def.kind : [def.kind];
      // An unfit object takes no fieldsets of its kind's plugin (`shownKind`, §7.7).
      const mine = kinds ? objects.filter((object) => kinds.includes(shownKind(object))) : objects;
      let shown = false;
      try {
        shown = mine.length > 0 && (!def.when || def.when(mine, access) === true);
      } catch (error) {
        console.error("[inspector] a fieldset's when failed", error);
      }
      part.element.hidden = !shown;
      if (!shown) {
        def.hide?.();
        continue;
      }
      if (def.show) def.show(mine, access);
      else if (def.mount) this._showPlugin(part, mine);
    }
  }

  /**
   * A plugin's fieldset: mounted the first time it shows (its body, the objects, and what sends
   * a change of them), then shown the objects again.
   * @param {{def: InspectorDef, element: HTMLElement, mounted: boolean, show: ((objects: TableObject[]) => void) | null}} part
   * @param {TableObject[]} objects
   */
  _showPlugin(part, objects) {
    if (!part.mounted) {
      part.mounted = true;
      const body = /** @type {HTMLElement} */ (part.element.lastElementChild ?? part.element);
      const ids = () => {
        const kinds = part.def.kind === "*" ? null : [part.def.kind].flat();
        return this.objects.filter((object) => (!kinds || kinds.includes(shownKind(object))) && this.store.access.mayEdit(object)).map((object) => object.id);
      };
      /** @param {Record<string, any>} patch @param {boolean} [final] */
      const update = (patch, final = true) => {
        if (patch && typeof patch === "object") this.actions.apply(ids(), patch, final !== false);
      };
      const show = /** @type {any} */ (part.def.mount)?.(body, objects, update);
      part.show = typeof show === "function" ? show : null;
      return;
    }
    part.show?.(objects);
  }

  /**
   * The fieldsets of the selected objects' kinds (`KindDef.inspector`, §7.7), registered once per
   * kind for its objects, owned by the kind's owner.
   * @param {TableObject[]} objects
   */
  _mountKindFieldsets(objects) {
    for (const object of objects) {
      const list = object.kindDef?.inspector;
      if (!Array.isArray(list) || this._kindsMounted.has(object.kind)) continue;
      this._kindsMounted.add(object.kind);
      for (const def of list) {
        if (!def || typeof def.id !== "string" || typeof def.mount !== "function") continue;
        const id = `${object.kind}:${def.id}`;
        if (this.mounts.inspector.has(id)) continue;
        const mount = def.mount;
        this.mounts.inspector.register(id, {
          kind: object.kind,
          label: typeof def.label === "string" ? def.label : "",
          when: typeof def.when === "function" ? def.when : (list, access) => list.every((one) => access.mayEdit(one)),
          mount: (element, list, update) => {
            try {
              return mount(element, list, update);
            } catch (error) {
              console.error(`[inspector] a fieldset of the kind ${object.kind} failed`, error);
              return undefined;
            }
          },
        }, CORE_OWNER);
      }
    }
  }

  /**
   * The tokens' look: frame, colour, width and shape of the first.
   * @param {TableObject[]} tokens
   */
  _showBorder(tokens) {
    const border = readBorder(tokens[0].data.data);
    setValue(this.colorInput, border.color, true);
    setValue(this.widthInput, String(border.width), true);
    setValue(this.shapeSelect, readShape(tokens[0].data.data), true);
    this._showFrames(tokens);
  }

  /**
   * The notes' shared paper, font, size and alignment; text labels alone also their ink.
   * @param {TableObject[]} notes
   */
  _showNotes(notes) {
    const looks = notes.map((note) => readNoteLook(note.data.data));
    /** @param {"style" | "font" | "size" | "align" | "ink"} key */
    const shared = (key) => (looks.every((look) => look[key] === looks[0][key]) ? looks[0][key] : "");
    setValue(this.noteStyleSelect, shared("style"), true);
    setValue(this.noteFontSelect, shared("font"), true);
    setValue(this.noteSizeSelect, shared("size"), true);
    setValue(this.noteAlignSelect, shared("align"), true);
    // Text labels alone: the group is called "Text" and has the ink; a paper has none.
    const labels = notes.every((note) => isLabel(note.data.data));
    this.noteLegend.textContent = t(labels ? "note.labelTitle" : "note.title");
    // The heading sizes are for labels: a paper shows a word or two of them.
    for (const option of this.noteSizeSelect.options) {
      if (LABEL_SIZES.has(option.value)) option.hidden = !labels && option.value !== shared("size");
    }
    if (!labels) this.inkField.hidden = true;
    else {
      const ink = /** @type {NoteInk | ""} */ (shared("ink"));
      for (const [value, radio] of this.inkInputs) radio.checked = value === ink;
      this.inkName.textContent = ink ? noteInks().label(ink) : "–";
    }
  }

  /**
   * The images' shared effect and its intensity.
   * @param {TableObject[]} images
   */
  _showEffect(images) {
    const effects = images.map((image) => readImageEffect(image.data.data));
    const kinds = new Set(effects.map((effect) => effect.kind));
    setValue(this.effectSelect, kinds.size === 1 ? effects[0].kind : "", true);
    setValue(this.effectIntensityInput, String(Math.round(effects[0].intensity * 100)), true);
    this.effectIntensityField.hidden = kinds.size === 1 && kinds.has("none");
  }

  /** Whether the sheet is expanded on phones (it is always open on wider screens). */
  get isSheet() {
    return !!this._sheet?.matches;
  }

  /**
   * @param {boolean} expanded
   * @param {boolean} [remember]
   */
  _setExpanded(expanded, remember = true) {
    this.expanded = expanded;
    this.element.classList.toggle("is-collapsed", !expanded);
    this.toggle.setAttribute("aria-expanded", String(expanded));
    const label = t(expanded ? "inspector.collapse" : "inspector.expand");
    this.toggle.title = label;
    this.toggle.setAttribute("aria-label", label);
    if (remember) writeStoredFlag(SHEET_STORAGE_KEY, expanded, false);
    if (!expanded) this.framePicker?.close();
    // Only the opened sheet can cover the selection; collapsing (the default it starts with)
    // uncovers it.
    if (expanded) this._scheduleReveal();
  }

  /**
   * Bring the selection into view above the sheet on the next frame, once no drag or pan holds
   * it: a press that selects a token may go on to drag it.
   */
  _scheduleReveal() {
    if (!this.camera || this._revealFrame) return;
    this._revealFrame = requestAnimationFrame(() => {
      this._revealFrame = 0;
      const camera = this.camera;
      if (!camera || !this.isSheet || this.element.hidden) return;
      if (camera.isPanning || document.body.classList.contains("is-transforming")) {
        window.addEventListener("pointerup", () => this._scheduleReveal(), { once: true });
        return;
      }
      this._reveal(camera);
    });
  }

  /** @param {Camera} camera */
  _reveal(camera) {
    if (!this.objects.length) return;
    const rect = camera.rect;
    const sheetTop = this.element.getBoundingClientRect().top - rect.top;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const object of this.objects) {
      const { x, y, width, height } = object.data;
      const a = camera.worldToScreen(x, y);
      const b = camera.worldToScreen(x + width, y + height);
      minX = Math.min(minX, a.x);
      minY = Math.min(minY, a.y);
      maxX = Math.max(maxX, b.x);
      maxY = Math.max(maxY, b.y);
    }
    const top = REVEAL_TOP;
    const bottom = sheetTop;
    const dy = shiftInto(minY - REVEAL_MARGIN, maxY + REVEAL_BELOW, top, bottom);
    const dx = shiftInto(minX - REVEAL_MARGIN, maxX + REVEAL_MARGIN, 0, rect.width);
    if (dx || dy) camera.panBy(dx, dy);
  }

  _ids() {
    return this.objects.map((object) => object.id);
  }

  /**
   * The "Players see …" switches for the selected tokens: each shown where one of them has its
   * data, checked while players see it on all of them.
   * @param {TableObject[]} objects
   */
  _showPlayerView(objects) {
    const switches = hideSwitches();
    if (this.playerViewFor !== switches) {
      this.playerViewFor = switches;
      this.playerViewFields = switches.map((hideSwitch) => {
        const box = input("checkbox");
        box.addEventListener("change", () => {
          const ids = hideSwitchTokens(hideSwitch, this.objects).map((object) => object.id);
          this.actions.setTokenHide(ids, hideSwitch.key, !box.checked);
        });
        const label = field(hideSwitchLabel(hideSwitch), box, "is-check table-inspector__gm");
        label.title = hideSwitchHint();
        return { field: label, box, hideSwitch };
      });
      this.playerView.replaceChildren(...this.playerViewFields.map(({ field }) => field));
    }
    for (const { field, box, hideSwitch } of this.playerViewFields) {
      const tokens = hideSwitchTokens(hideSwitch, objects);
      field.hidden = tokens.length === 0;
      if (tokens.length) setCheck(box, tokens.map((object) => object.data.data?.[hideSwitch.key] !== true));
    }
  }


  _noteIds() {
    return this.objects.filter((object) => object.kind === "note").map((object) => object.id);
  }

  _labelIds() {
    return this.objects.filter((object) => object.kind === "note" && isLabel(object.data.data)).map((object) => object.id);
  }

  _imageIds() {
    return this.objects.filter((object) => IMAGE_KINDS.has(object.kind)).map((object) => object.id);
  }

  _tokenIds() {
    return this.objects.filter((object) => object.kind === "token").map((object) => object.id);
  }

  /**
   * @param {Partial<import("./objects/token.js").Border>} change
   * @param {boolean} final
   */
  _border(change, final) {
    this.actions.setBorder(this._tokenIds(), change, final);
  }
}

/**
 * How far to move the span [from, to] so it lies within [min, max]; not at all when it is longer
 * than the room (a battlemap): the view stays where the user put it.
 * @param {number} from
 * @param {number} to
 * @param {number} min
 * @param {number} max
 */
function shiftInto(from, to, min, max) {
  if (to - from > max - min) return 0;
  if (from < min) return min - from;
  if (to > max) return max - to;
  return 0;
}

/**
 * A checkbox for several objects: checked, unchecked or indeterminate when they differ.
 * @param {HTMLInputElement} box
 * @param {boolean[]} values
 */
function setCheck(box, values) {
  const all = values.every(Boolean);
  const none = !values.some(Boolean);
  box.checked = all;
  box.indeterminate = !all && !none;
}

/** @param {[string, string][]} options */
function select(options) {
  const element = document.createElement("select");
  const blank = document.createElement("option");
  blank.value = "";
  blank.textContent = "–";
  blank.hidden = true;
  element.append(blank);
  for (const [value, label] of options) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    element.append(option);
  }
  return element;
}

/**
 * What its kind's class calls an object without a name of its own (`TableObject.fallbackName`),
 * "" when it says nothing.
 * @param {TableObject} object
 */
function fallbackNameOf(object) {
  const Class = /** @type {any} */ (object.kindDef?.Class);
  if (typeof Class?.fallbackName !== "function") return "";
  try {
    const name = Class.fallbackName(object.data);
    return typeof name === "string" ? name : "";
  } catch (error) {
    console.error(`[inspector] the name of a ${object.kind} failed`, error);
    return "";
  }
}
