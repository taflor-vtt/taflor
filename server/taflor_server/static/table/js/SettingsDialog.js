// @ts-check
import { perBatch } from "./batch.js";
import { t } from "./i18n.js";
import { MIN_CELL, readGridDefaults, UNITS } from "./objects/grid.js";
import { PatternControls } from "./PatternControls.js";
import { PerformancePanel } from "./PerformancePanel.js";
import { PERMISSION_KINDS, PERMISSION_PROPERTIES, readPermissions } from "./permissions.js";
import { shortName } from "./plugins/ids.js";
import { creditBlock, creditElement, otherCredits } from "./props/credits.js";
import { propLibrary } from "./props/library.js";
import { Mounts } from "./plugins/mounts.js";
import { CORE_OWNER } from "./plugins/registry.js";
import { appendEffectOptions, knownEffect, TABLE_EFFECTS } from "./TableEffects.js";
import { button, element, field, group, input, setValue } from "./ui.js";

/** @typedef {import("./DicePanel.js").DicePanel} DicePanel */
/** @typedef {import("./LooksPanel.js").LooksPanel} LooksPanel */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").TableInfo} TableInfo */
/** @typedef {import("./types.js").TablePatch} TablePatch */
/** @typedef {import("./types.js").TableSettingsPatch} TableSettingsPatch */
/** @typedef {import("./access.js").Access} Access */
/** @typedef {import("./plugins/mounts.js").SettingsTabDef} SettingsTabDef */
/**
 * A tab: the core's "dice", "looks", "table", "players", "credits", "performance", or a plugin's.
 * @typedef {string} Section
 */
/**
 * A tab on the dialog: its button, its pane and, for a plugin's, the teardown of what it mounted.
 * @typedef {{def: SettingsTabDef, tab: HTMLButtonElement, pane: HTMLElement, mounted: boolean,
 *   dispose: (() => void) | null}} MountedTab
 */
/**
 * A tab's name in DOM ids: a plugin's `<plugin>:<name>` becomes `<plugin>--<name>`, easier in CSS.
 * @param {string} section
 */
const domId = (section) => section.replace(/:/g, "--");
/** Kinds only the GM places, listed in the players section so the GM sees they exist. */
const GM_ONLY_KINDS = /** @type {const} */ (["perm.uploads", "perm.maps", "perm.tokens", "perm.props"]);

/**
 * The settings dialog behind the HUD's gear button. Sections as tabs: "Dice" for everyone (the
 * user's dice preferences, when the page has them), "Appearance" for everyone with preferences
 * (the user's token frame, see LooksPanel), "Table" for the GM (the table's name, start
 * view, cloth, animated effect and the defaults for new battlemaps), "Players" for the GM (what
 * players may create and change, see permissions.js), "Credits" for everyone while a 3D prop of
 * the table has one (who made which model, under which licence), and "Performance" for everyone
 * (which effects this device shows, see PerformancePanel). The table section can also
 * remove the start view, which the HUD's camera button saves. Table changes are sent right away
 * (`table.update`, the cloth image over HTTP) and the fields follow `table.updated` from anyone.
 *
 * The tabs are the entries of the `ui.settings` mount point (SPEC §7.9): the core registers its
 * six with their panes, plugin tabs come after them and fill their pane the first time it shows.
 * Each tab's `gate` decides whether it shows, with every access the mounts pass on.
 */
export class SettingsDialog {
  /**
   * @param {{root: HTMLElement, button: HTMLButtonElement, sync: Sync, dicePanel: DicePanel | null,
   *   looksPanel?: LooksPanel | null, files?: import("./types.js").FilesProvider | null,
   *   notify: (message: string) => void, isMaster?: () => boolean, mounts?: Mounts, manageUrl?: string}} options
   *   `files`: the host's uploads (the cloth's image; without `setCloth` the table has a colour
   *   only); `isMaster`: a master plot's table, which has no players; `mounts`: the page's mount
   *   points; `manageUrl`: the game's page of the management screens (SPEC §11.2), for the GM
   */
  constructor({ root, button: opener, sync, dicePanel, looksPanel = null, files = null, notify, isMaster = () => false, mounts = new Mounts(), manageUrl = "" }) {
    this.manageUrl = manageUrl;
    this.button = opener;
    this.isMaster = isMaster;
    this.sync = sync;
    this.dicePanel = dicePanel;
    this.looksPanel = looksPanel;
    this.notify = notify;
    this.files = files;
    const maxUploadMb = files?.maxUploadMb;
    this.maxUploadMb = typeof maxUploadMb === "number" && maxUploadMb > 0 ? maxUploadMb : 50;
    this.mounts = mounts;
    /** What the gates are asked with: the last access the mounts passed on. @type {Access | null} */
    this.access = mounts.access;
    /** The tabs on the dialog, by mount id. @type {Map<string, MountedTab>} */
    this._mounted = new Map();
    /** @type {TableInfo | null} */
    this.table = null;
    /** @type {Section} */
    this.section = "dice";
    this._uploading = false;
    /** @type {HTMLElement | null} */
    this._returnFocus = null;

    this.backdrop = element("div", "table-settings");
    this.backdrop.hidden = true;
    this.backdrop.addEventListener("pointerdown", (event) => {
      if (event.target === this.backdrop) this.close();
    });
    this.element = element("div", "table-panel table-settings__dialog");
    this.element.id = "table-settings";
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-modal", "true");
    this.element.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      this.close();
    });

    const head = element("div", "table-settings__head");
    const title = element("h2", "table-panel__title table-settings__title", t("settings.title"));
    title.id = "table-settings-title";
    this.element.setAttribute("aria-labelledby", title.id);
    this.closeButton = button("×", () => this.close(), "table-settings__close");
    this.closeButton.title = t("settings.close");
    this.closeButton.setAttribute("aria-label", t("settings.close"));
    head.append(title, this.closeButton);

    this.tabs = element("div", "table-settings__tabs");
    this.tabs.setAttribute("role", "tablist");
    this.tabs.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      const tabs = this._visibleTabs();
      const next = tabs[(tabs.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement)) + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
      if (next) {
        event.preventDefault();
        this.select(/** @type {Section} */ (next.dataset.section));
        next.focus();
      }
    });

    this.dicePane = this._pane("dice");
    if (dicePanel) this.dicePane.append(dicePanel.element);
    this.looksPane = this._pane("looks");
    if (looksPanel) this.looksPane.append(looksPanel.element);
    // The table section's controls (wired in `_buildTable`).
    this.nameInput = input("text", { maxlength: "80" });
    this.colorInput = input("color");
    this.fileInput = input("file", { accept: "image/*" });
    this.imageButton = button(t("cloth.image"), () => this.fileInput.click(), "table-panel__button");
    this.clearButton = button(t("cloth.clear"), () => this._cloth(null), "table-panel__button");
    this.clothPreview = element("span", "table-settings__cloth-preview");
    this.clothStatus = element("span", "table-panel__muted");
    this.patternControls = new PatternControls({ update: (pattern) => this._updateSettings({ pattern }) });
    this.sizeInput = input("number", { min: String(MIN_CELL), max: "1000", step: "1" });
    this.gridColorInput = input("color");
    this.opacityInput = input("range", { min: "0", max: "100", step: "1" });
    this.amountInput = input("number", { min: "0.01", max: "1000", step: "0.5" });
    this.unitSelect = select(UNITS.map((unit) => [unit, t(`unit.${unit}`)]));
    // The animated effect's controls (wired in `_buildEffect`).
    this.effectSelect = select([]);
    appendEffectOptions(this.effectSelect, (key) => t(/** @type {any} */ (key)));
    // The table's effect again once its plugin registers it (after the refill above): the state
    // usually arrives before the plugins start, and showed an id nothing knew yet as none.
    TABLE_EFFECTS.on("change", perBatch(() => {
      if (this.table) this._showEffect(this.table.settings);
    }));
    this.effectLayerSelect = select([
      ["below", t("effect.below")],
      ["above", t("effect.above")],
    ]);
    this.effectIntensityInput = input("range", { min: "10", max: "100", step: "5" });
    this.effectLayerField = field(t("effect.layer"), this.effectLayerSelect);
    /** The GM's switch for everyone's ghost cursors. */
    this.cursorsInput = input("checkbox");
    this.effectIntensityField = field(t("effect.intensity"), this.effectIntensityInput);
    this.tablePane = this._pane("table");
    this._buildTable();
    /** The players section's switches: `kind.what` (or `ping`) -> checkbox. */
    this.permissionInputs = new Map();
    this.playersPane = this._pane("players");
    this.playersPane.classList.add("table-settings__permissions");
    this._buildPermissions();

    this.creditsPane = this._pane("credits");
    this.performance = new PerformancePanel();
    this.performancePane = this._pane("performance");
    this.performancePane.append(this.performance.element);
    this.element.append(head, this.tabs);
    // The core's tabs, in their order, through the mount point the plugins use.
    for (const [id, label, pane, gate, show] of /** @type {const} */ ([
      ["dice", t("settings.dice"), this.dicePane, () => !!this.dicePanel, () => this.dicePanel?.show()],
      ["looks", t("settings.looks"), this.looksPane, () => !!this.looksPanel, () => this.looksPanel?.show()],
      ["table", t("settings.table"), this.tablePane, (/** @type {Access | null} */ access) => !!access?.mayManage, () => this.table && this._showTable(this.table)],
      [
        "players",
        t("settings.players"),
        this.playersPane,
        // A master plot's table has no players to set permissions for.
        (/** @type {Access | null} */ access) => !!access?.mayManage && !this.isMaster(),
        () => this.table && this._showPermissions(this.table),
      ],
      ["credits", t("props.credits"), this.creditsPane, () => propLibrary.credited().length > 0 || otherCredits().length > 0, () => this._showCredits()],
      ["performance", t("perf.title"), this.performancePane, undefined, () => this.performance.show()],
    ])) {
      mounts.settingsTabs.register(id, { label, pane, gate: /** @type {any} */ (gate), show }, CORE_OWNER);
    }
    this._bindMounts();
    propLibrary.on("change", () => this._applyRole());
    this.backdrop.append(this.element);
    root.append(this.backdrop);

    opener.setAttribute("aria-haspopup", "dialog");
    opener.setAttribute("aria-controls", this.element.id);
    opener.setAttribute("aria-expanded", "false");
    opener.addEventListener("click", () => (this.isOpen ? this.close() : this.open()));
  }

  get isOpen() {
    return !this.backdrop.hidden;
  }

  open() {
    if (this.isOpen) return;
    this._returnFocus = /** @type {HTMLElement | null} */ (document.activeElement);
    this.backdrop.hidden = false;
    this.button.setAttribute("aria-expanded", "true");
    this.button.classList.add("is-active");
    this.select(this.section);
    this.closeButton.focus({ preventScroll: true });
  }

  close() {
    if (!this.isOpen) return;
    this.backdrop.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    this.button.classList.remove("is-active");
    (this._returnFocus || this.button).focus({ preventScroll: true });
  }

  /** @param {Section} section  falls back to the first section the user has */
  select(section) {
    const visible = this._visibleTabs();
    if (!visible.some((tab) => tab.dataset.section === section) && visible.length) {
      section = /** @type {Section} */ (visible[0].dataset.section);
    }
    this.section = section;
    for (const [name, mounted] of this._mounted) {
      const selected = name === section;
      mounted.tab.setAttribute("aria-selected", String(selected));
      mounted.tab.tabIndex = selected ? 0 : -1;
      mounted.pane.hidden = !selected;
    }
    const mounted = this._mounted.get(section);
    if (!mounted) return;
    if (mounted.def.show) {
      mounted.def.show();
    } else if (!mounted.mounted && mounted.def.mount) {
      // A plugin's tab fills its pane the first time it shows.
      mounted.mounted = true;
      const dispose = mounted.def.mount(mounted.pane);
      mounted.dispose = typeof dispose === "function" ? dispose : null;
    }
  }

  /**
   * The table's current settings (state or `table.updated`).
   * @param {TableInfo} table
   */
  setTable(table) {
    this.table = table;
    // A master plot's table has no players: the players tab follows the state.
    const players = this._mounted.get("players");
    if (players && players.tab.hidden === this._shows(players.def)) this._applyRole();
    if (this.isOpen && this.section === "table") this._showTable(table);
    if (this.isOpen && this.section === "players") this._showPermissions(table);
  }

  /** Each tab's gate, asked again; an open dialog falls back to a section that is left. */
  _applyRole() {
    for (const { def, tab } of this._mounted.values()) tab.hidden = !this._shows(def);
    // A single section needs no tabs.
    this.tabs.hidden = this._visibleTabs().length < 2;
    if (this.isOpen) this.select(this.section);
  }

  /**
   * Whether a tab shows: the core's gates also answer before the first access (null); a plugin's
   * gate is asked only with one.
   * @param {SettingsTabDef} def
   */
  _shows(def) {
    if (!def.gate) return true;
    if (!this.access && !def.pane) return false;
    return def.gate(/** @type {Access} */ (this.access)) === true;
  }

  _visibleTabs() {
    return /** @type {HTMLButtonElement[]} */ ([...this.tabs.children]).filter((tab) => !tab.hidden);
  }

  /**
   * Whether the user manages the table (`Access.mayManage`, the last access the mounts passed
   * on): only then the table's settings, cloth and permissions go to the sync.
   */
  get manages() {
    return !!this.access?.mayManage;
  }

  /** Show the mount point's tabs, and follow its changes and the access the mounts pass on. */
  _bindMounts() {
    this._renderTabs();
    this.mounts.settingsTabs.on("change", () => this._renderTabs());
    this.mounts.on("access", (access) => {
      this.access = access;
      this._applyRole();
    });
  }

  /** The tabs and panes of the mount point's entries, in its order (the core's first). */
  _renderTabs() {
    const entries = this.mounts.settingsTabList();
    const ids = new Set(entries.map((entry) => entry.id));
    for (const [id, mounted] of this._mounted) {
      if (ids.has(id)) continue;
      try {
        mounted.dispose?.();
      } catch (error) {
        console.error(`[settings] the teardown of the tab ${id} failed`, error);
      } finally {
        // A broken teardown leaves nothing of the tab behind.
        mounted.tab.remove();
        mounted.pane.remove();
        this._mounted.delete(id);
      }
    }
    for (const { id, def } of entries) {
      if (this._mounted.has(id)) continue;
      const pane = def.pane ?? this._pane(id);
      this._mounted.set(id, { def, tab: this._tab(id, def.label), pane, mounted: false, dispose: null });
      this.element.append(pane);
    }
    this.tabs.replaceChildren(...entries.map(({ id }) => /** @type {MountedTab} */ (this._mounted.get(id)).tab));
    this._applyRole();
  }

  /** Every credited prop the table knows, by name, then what else the page credits. */
  _showCredits() {
    const list = element("div", "table-settings__credits");
    for (const def of propLibrary.credited()) {
      const credit = creditElement(def);
      if (credit) list.append(credit);
    }
    for (const { name, credit } of otherCredits()) list.append(creditBlock(name, credit));
    this.creditsPane.replaceChildren(list);
  }

  /**
   * @param {Section} section
   * @param {string} label
   */
  _tab(section, label) {
    const tab = button(label, () => this.select(section), "table-settings__tab");
    tab.id = `table-settings-tab-${domId(section)}`;
    tab.dataset.section = section;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", `table-settings-${domId(section)}`);
    return tab;
  }

  /** @param {Section} section */
  _pane(section) {
    const pane = element("div", "table-settings__pane");
    pane.id = `table-settings-${domId(section)}`;
    pane.setAttribute("role", "tabpanel");
    pane.setAttribute("aria-labelledby", `table-settings-tab-${domId(section)}`);
    pane.hidden = true;
    return pane;
  }

  _buildTable() {
    // Name.
    this.nameInput.addEventListener("change", () => {
      const name = this.nameInput.value.trim();
      if (name) this._update({ name });
      else if (this.table) this.nameInput.value = this.table.name;
    });

    // Cloth: colour, image (a backdrop, unless it is the pattern), pattern.
    this.colorInput.addEventListener("change", () => this._updateSettings({ background_color: this.colorInput.value }));
    this.fileInput.hidden = true;
    this.fileInput.addEventListener("change", () => {
      const file = this.fileInput.files?.[0];
      this.fileInput.value = "";
      if (file) this._cloth(file);
    });
    this.clothStatus.setAttribute("role", "status");
    const imageRow = element("div", "table-settings__row");
    imageRow.append(this.clothPreview, this.imageButton, this.clearButton, this.fileInput, this.clothStatus);
    imageRow.hidden = !this.files?.setCloth;
    const cloth = group(t("cloth.title"), field(t("cloth.color"), this.colorInput), imageRow);

    // Defaults for new battlemaps.
    const distance = element("div", "table-settings__distance");
    distance.append(this.amountInput, this.unitSelect);
    for (const control of [this.sizeInput, this.gridColorInput, this.opacityInput, this.amountInput, this.unitSelect]) {
      control.addEventListener("change", () => this._defaults());
    }
    const hint = element("p", "table-panel__muted table-settings__hint", t("defaults.hint"));
    const defaults = group(
      t("defaults.title"),
      hint,
      field(t("map.size"), this.sizeInput),
      field(t("map.color"), this.gridColorInput),
      field(t("map.opacity"), this.opacityInput),
      field(t("map.distance"), distance),
    );

    // Ghost cursors: everyone's pointer on everyone's screen, or nobody's.
    this.cursorsInput.addEventListener("change", () => this._updateSettings({ cursors: this.cursorsInput.checked }));
    const cursors = group(
      t("cursors.title"),
      field(t("cursors.share"), this.cursorsInput, "is-check"),
      element("p", "table-panel__muted table-settings__hint", t("cursors.hint")),
    );

    // What the table is, then its look, then the defaults for new maps, then the game's page.
    this.tablePane.append(
      field(t("settings.name"), this.nameInput, "is-wide"),
      cloth,
      this.patternControls.element,
      this._buildEffect(),
      cursors,
      defaults,
    );
    if (this.manageUrl) {
      // The game's plugins and skin live on the management screens (SPEC §11.2).
      const link = /** @type {HTMLAnchorElement} */ (element("a", "table-settings__manage", t("manage.link")));
      link.href = this.manageUrl;
      link.target = "_blank";
      link.rel = "noopener";
      this.tablePane.append(
        group(t("manage.title"), link, element("p", "table-panel__muted table-settings__hint", t("manage.hint"))),
      );
    }
  }

  /** @param {TableInfo} table */
  _showTable(table) {
    const settings = table.settings;
    setValue(this.nameInput, table.name);
    setValue(this.colorInput, settings.background_color || "#171b22");
    const url = settings.cloth_image_url || null;
    this.clothPreview.style.backgroundImage = url ? `url("${url.replace(/["\\]/g, "\\$&")}")` : "";
    this.clothPreview.hidden = !url;
    this.clearButton.hidden = !url;
    this.imageButton.disabled = this._uploading;
    this.patternControls.show(settings);
    const defaults = readGridDefaults(settings.grid_defaults);
    setValue(this.sizeInput, defaults.size);
    setValue(this.gridColorInput, defaults.color);
    setValue(this.opacityInput, Math.round(defaults.opacity * 100));
    setValue(this.amountInput, defaults.amount);
    setValue(this.unitSelect, defaults.unit);
    this._showEffect(settings);
    if (document.activeElement !== this.cursorsInput) this.cursorsInput.checked = settings.cursors !== false;
  }

  // ---- Animated table effect (TableEffects.js) ----

  /** @returns {HTMLElement} the effect's group */
  _buildEffect() {
    this.effectSelect.addEventListener("change", () => this._updateSettings({ effect: { kind: this.effectSelect.value } }));
    this.effectLayerSelect.addEventListener("change", () =>
      this._updateSettings({ effect: { layer: this.effectLayerSelect.value === "above" ? "above" : "below" } }),
    );
    this.effectIntensityInput.addEventListener("change", () =>
      this._updateSettings({ effect: { intensity: Number(this.effectIntensityInput.value) / 100 } }),
    );
    const hint = element("p", "table-panel__muted table-settings__hint", t("effect.hint"));
    return group(t("effect.title"), field(t("effect.kind"), this.effectSelect), this.effectLayerField, this.effectIntensityField, hint);
  }

  // ---- What players may create and change (permissions.js) ----

  _buildPermissions() {
    /**
     * @param {string} key  `kind.what`, `ping` or `edit_all`
     * @param {string} label
     * @param {(checked: boolean) => TableSettingsPatch} patch
     */
    const check = (key, label, patch) => {
      const box = input("checkbox");
      box.addEventListener("change", () => this._updateSettings(patch(box.checked)));
      this.permissionInputs.set(key, box);
      return field(label, box, "is-check");
    };
    const intro = element("p", "table-panel__muted table-settings__hint", t("perm.hint"));
    this.playersPane.append(intro);
    // Past every switch below: they are greyed out while it is on.
    const editAll = check("edit_all", t("perm.editAll"), (on) => ({ player_permissions: { edit_all: on } }));
    const editAllHint = element("p", "table-panel__muted table-settings__hint", t("perm.editAllHint"));
    this.playersPane.append(group(t("perm.editAllTitle"), editAll, editAllHint));
    for (const kind of PERMISSION_KINDS) {
      const properties = element("div", "table-settings__checks");
      properties.setAttribute("role", "group");
      properties.setAttribute("aria-label", t("perm.change"));
      for (const what of Object.keys(PERMISSION_PROPERTIES[kind])) {
        properties.append(check(`${kind}.${what}`, t(/** @type {any} */ (`perm.prop.${what}`)), (on) => ({ player_permissions: { [kind]: { [what]: on } } })));
      }
      const create = check(`${kind}.create`, t("perm.create"), (on) => ({ player_permissions: { [kind]: { create: on } } }));
      create.classList.add("table-settings__create");
      const changeTitle = element("p", "table-settings__subtitle", t("perm.change"));
      this.playersPane.append(group(t(/** @type {any} */ (`perm.${shortName(kind)}`)), create, changeTitle, properties));
    }
    const ping = check("ping", t("perm.ping"), (on) => ({ player_permissions: { ping: on } }));
    this.playersPane.append(group(t("perm.other"), ping));

    // Listed so the GM sees they exist: players never place these.
    const gmOnly = element("ul", "table-settings__gm-only");
    for (const label of GM_ONLY_KINDS) gmOnly.append(element("li", "", t(label)));
    this.playersPane.append(group(t("perm.gmOnly"), element("p", "table-panel__muted table-settings__hint", t("perm.gmOnlyHint")), gmOnly));
  }

  /** @param {TableInfo} table */
  _showPermissions(table) {
    const permissions = readPermissions(table.settings.player_permissions);
    for (const [key, box] of this.permissionInputs) {
      const [kind, what] = key.split(".");
      /** @type {Record<string, any>} */
      const switches = permissions;
      const value = what ? switches[kind][what] : switches[kind];
      if (document.activeElement !== box) box.checked = value === true;
      if (what) box.disabled = permissions.edit_all;
    }
  }

  /** @param {import("./types.js").TableSettings} settings */
  _showEffect(settings) {
    // An id nothing registered shows as none (R-2); a change writes what it shows.
    const effect = knownEffect(settings.effect);
    setValue(this.effectSelect, effect.kind);
    setValue(this.effectLayerSelect, effect.layer);
    setValue(this.effectIntensityInput, Math.round(effect.intensity * 100));
    this.effectLayerField.hidden = this.effectIntensityField.hidden = effect.kind === "none";
  }

  _defaults() {
    const size = Number(this.sizeInput.value);
    const amount = Number(this.amountInput.value);
    if (!Number.isFinite(size) || size < MIN_CELL || size > 1000 || !(amount > 0) || amount > 1000) {
      if (this.table) this._showTable(this.table);
      return;
    }
    this._updateSettings({
      grid_defaults: {
        size,
        color: this.gridColorInput.value,
        opacity: Number(this.opacityInput.value) / 100,
        unit: /** @type {import("./objects/grid.js").Unit} */ (this.unitSelect.value),
        amount: Math.round(amount * 100) / 100,
      },
    });
  }

  /** @param {TablePatch} patch */
  _update(patch) {
    if (this.manages) this.sync.updateTable(patch);
  }

  /** @param {TableSettingsPatch} settings */
  _updateSettings(settings) {
    this._update({ settings });
  }

  /** @param {File | null} file */
  async _cloth(file) {
    const setCloth = this.files?.setCloth;
    if (this._uploading || !this.manages || !setCloth) return;
    if (file && !file.type.startsWith("image/")) {
      this.notify(t("upload.unsupported", { type: file.type || "?" }));
      return;
    }
    if (file && file.size > this.maxUploadMb * 1024 * 1024) {
      this.notify(t("upload.tooLarge", { name: file.name, size: (file.size / 1024 / 1024).toFixed(1), limit: this.maxUploadMb }));
      return;
    }
    this._uploading = true;
    this.imageButton.disabled = true;
    this.clothStatus.textContent = file ? t("cloth.uploading") : "";
    try {
      // The answer is the table; everyone, this client included, also gets `table.updated`.
      this.setTable(await setCloth(file));
    } catch (error) {
      this.notify(t("settings.saveError", { message: error instanceof Error ? error.message : String(error) }));
    } finally {
      this._uploading = false;
      this.imageButton.disabled = false;
      this.clothStatus.textContent = "";
    }
  }
}

/** @param {[string, string][]} options */
function select(options) {
  const node = document.createElement("select");
  for (const [value, label] of options) node.append(new Option(label, value));
  return node;
}
