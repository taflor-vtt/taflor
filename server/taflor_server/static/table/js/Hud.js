// @ts-check
import { t } from "./i18n.js";
import { hasIcon, icon } from "./objects/icons.js";
import { PresenceDots } from "./PresenceDots.js";
import { SVG_NS } from "./svg.js";
import { button, iconButton, initials } from "./ui.js";

/** @typedef {import("./types.js").SyncStatus} SyncStatus */
/** @typedef {import("./plugins/mounts.js").Mounts} Mounts */
/** @typedef {import("./plugins/mounts.js").HudButtonDef} HudButtonDef */
/** @typedef {import("./access.js").Access} Access */

const TOAST_MS = 4000;
/** Radius of the health ring round the "my character" portrait (SVG units, 48 × 48 box). */
const RING_RADIUS = 22;

/**
 * What the "my character" badge shows: the character's name, portrait (its token's image, else
 * its own) and health (from its token on the table, when there is one).
 * @typedef {{name: string, image: string | null, health: {value: number, max: number} | null}} CharacterLook
 */

/**
 * The minimal chrome on top of the table: connection status, who else is at the table, zoom
 * controls and short notifications. The buttons between the presence dots and the zoom controls
 * are slots (`bind`, SPEC §7.9): the entries of the `ui.hud` mount point, ordered by group, the
 * core's (whose elements are built here) and the plugins' (built from their label and icon). Each
 * entry's `gate` decides whether it shows, whenever the access changes. The top centre belongs to the combat tracker; a player's own character sits
 * in the top left corner as a portrait badge, below the link back to the campaign.
 */
export class Hud {
  /**
   * @param {HTMLElement} root
   * @param {{onZoomIn: () => void, onZoomOut: () => void, onFit: () => void,
   *   onEnableSound: () => void, onToggleCharacter: () => void, onPortrait?: () => void,
   *   onGoToMyToken?: () => void,
   *   onViews: () => void, onToggleDiceLog?: () => void,
   *   onToggleSelectionMode?: () => void}} actions
   */
  constructor(root, actions) {
    this.element = document.createElement("div");
    this.element.className = "table-hud";

    const bar = document.createElement("div");
    bar.className = "table-hud__bar";
    this.status = document.createElement("span");
    this.status.className = "table-hud__status";
    this.status.setAttribute("role", "status");
    // The compact bar (table.css) shows only the dot: then the word is its tooltip.
    this.status.addEventListener("pointerenter", () => {
      const compact = parseFloat(getComputedStyle(this.status).fontSize) === 0;
      this.status.title = compact ? this.status.textContent || "" : "";
    });
    /** Who is at the table, as coloured dots next to the status (PresenceDots). */
    this.presence = new PresenceDots(root);
    this.zoom = document.createElement("button");
    this.zoom.type = "button";
    this.zoom.className = "table-hud__zoom";
    this.zoom.title = `${t("zoom.fit")}\n${t("pan.hint")}`;
    this.zoom.addEventListener("click", actions.onFit);
    /**
     * The viewfinder: opens the user's saved views (SavedViewsMenu); a viewer, who has none,
     * jumps straight to the start view with it.
     */
    this.views = iconButton("viewfinder", t("views.title"), actions.onViews, "table-hud__icon");
    this.views.classList.add("table-hud__views");
    this.views.hidden = true;
    /**
     * A player's "my character" badge, like a game's player frame: portrait with a health ring,
     * name and health; it opens their sheet in the character panel.
     */
    this.character = document.createElement("button");
    this.character.type = "button";
    this.character.className = "table-character-badge";
    this.character.title = t("character.mineTitle");
    this.character.setAttribute("aria-pressed", "false");
    this.character.hidden = true;
    this.character.addEventListener("click", actions.onToggleCharacter);
    const portrait = document.createElement("span");
    portrait.className = "table-character-badge__portrait";
    this.characterImage = document.createElement("img");
    this.characterImage.alt = "";
    this.characterImage.decoding = "async";
    this.characterImage.draggable = false;
    this.characterSigil = document.createElement("span");
    this.characterSigil.className = "table-character-badge__sigil";
    const ring = document.createElementNS(SVG_NS, "svg");
    ring.setAttribute("class", "table-character-badge__ring");
    ring.setAttribute("viewBox", "0 0 48 48");
    ring.setAttribute("aria-hidden", "true");
    ring.innerHTML =
      `<circle class="table-character-badge__track" cx="24" cy="24" r="${RING_RADIUS}"/>` +
      `<circle class="table-character-badge__fill" cx="24" cy="24" r="${RING_RADIUS}" pathLength="100"/>`;
    this.characterRing = ring;
    portrait.append(this.characterImage, this.characterSigil, ring);
    const text = document.createElement("span");
    text.className = "table-character-badge__text";
    this.characterName = document.createElement("span");
    this.characterName.className = "table-character-badge__name";
    this.characterHealth = document.createElement("span");
    this.characterHealth.className = "table-character-badge__health";
    text.append(this.characterName, this.characterHealth);
    this.character.append(portrait, text);
    this.characterFrame = document.createElement("div");
    this.characterFrame.className = "table-character-badge-wrap";
    this.characterFrame.hidden = true;
    this.characterPortraitButton = iconButton(
      "image",
      t("character.viewPortrait", { name: t("character.mine") }),
      () => actions.onPortrait?.(),
      "table-hud__icon",
    );
    this.characterPortraitButton.classList.add("table-character-badge__view");
    /**
     * "Go to my token": centres the view on the user's own character tokens, one per click
     * (`setMyTokens`). Without one it stays focusable but says why it does nothing.
     */
    this.characterGoTo = iconButton(
      "crosshair",
      t("character.goToToken"),
      () => actions.onGoToMyToken?.(),
      "table-hud__icon",
    );
    this.characterGoTo.classList.add("table-character-badge__view", "table-character-badge__goto");
    this.characterFrame.append(this.character, this.characterGoTo, this.characterPortraitButton);
    this.setMyTokens(0);
    this.setCharacterLook({ name: t("character.mine"), image: null, health: null });
    /** Opens and closes the dice log (DiceLog), with a dot for rolls that came in while closed. */
    this.diceLog = iconButton("dice", t("diceLog.title"), () => actions.onToggleDiceLog?.(), "table-hud__icon");
    this.diceLog.classList.add("table-hud__dice-log");
    this.diceLog.setAttribute("aria-expanded", "false");
    this.diceLog.hidden = true;
    this.diceLogBadge = document.createElement("span");
    this.diceLogBadge.className = "table-hud__badge";
    this.diceLogBadge.setAttribute("aria-hidden", "true");
    this.diceLogBadge.hidden = true;
    this.diceLog.append(this.diceLogBadge);
    /** What a box selection takes: tokens only or every object (Selection); a click switches. */
    this.selectionMode = iconButton("pawn", t("selection.tokens"), () => actions.onToggleSelectionMode?.(), "table-hud__icon");
    this.selectionMode.classList.add("table-hud__selection-mode");
    this.selectionMode.hidden = true;
    /** Opens the settings dialog (wired by SettingsDialog): dice for everyone, the table for the GM. */
    this.settings = document.createElement("button");
    this.settings.type = "button";
    this.settings.className = "table-hud__settings";
    const label = document.createElement("span");
    label.textContent = t("settings.open");
    this.settings.append(icon("gear"), label);
    this.settings.title = t("settings.title");
    this.settings.hidden = true;
    /** Opens the GM's "Add" menu (wired by AddMenu). */
    this.add = document.createElement("button");
    this.add.type = "button";
    this.add.className = "table-hud__add";
    this.add.textContent = t("add.open");
    this.add.title = t("add.title");
    this.add.hidden = true;
    /** Shown to viewers, who see the table but change nothing. */
    this.viewOnly = document.createElement("span");
    this.viewOnly.className = "table-hud__view-only";
    this.viewOnly.textContent = t("viewer.badge");
    this.viewOnly.title = t("viewer.badgeTitle");
    this.viewOnly.hidden = true;
    /** Where the slots end: the HUD's buttons go before it (`_renderSlots`). */
    this.zoomOut = button("−", actions.onZoomOut, "", t("zoom.out"));
    this.bar = bar;
    bar.append(
      this.viewOnly,
      this.status,
      this.presence.button,
      this.zoomOut,
      this.zoom,
      button("+", actions.onZoomIn, "", t("zoom.in")),
    );
    /** @type {Mounts | null} */
    this.mounts = null;
    /** The elements of the slots, by mount id. @type {Map<string, HTMLElement>} */
    this._slots = new Map();

    this.soundHint = document.createElement("button");
    this.soundHint.type = "button";
    this.soundHint.className = "table-hud__sound";
    this.soundHint.textContent = t("sound.enable");
    this.soundHint.hidden = true;
    this.soundHint.addEventListener("click", actions.onEnableSound);

    this.toasts = document.createElement("div");
    this.toasts.className = "table-hud__toasts";
    this.toasts.setAttribute("aria-live", "polite");

    this.element.append(this.characterFrame, this.soundHint, bar, this.toasts);
    root.append(this.element);
  }

  /**
   * Fill the slots from `mounts.hud` and follow its changes and the access it passes on.
   * @param {Mounts} mounts
   */
  bind(mounts) {
    this.mounts = mounts;
    mounts.hud.on("change", () => this._renderSlots());
    mounts.on("access", (access) => this.applyAccess(access));
    this._renderSlots();
  }

  /**
   * What `access` says, on the HUD: the viewer's badge, and each slot's gate.
   * @param {Access} access
   */
  applyAccess(access) {
    this.viewOnly.hidden = access.role !== "viewer";
    for (const { id, def } of this.mounts?.hud.list() ?? []) {
      const element = this._slots.get(id);
      if (!element) continue;
      if (def.gate) element.hidden = !def.gate(access);
      def.update?.(access);
      this._showPressed(element, def);
    }
  }

  /** Ask the gates again: something they read besides the access changed. */
  refresh() {
    if (this.mounts?.access) this.applyAccess(this.mounts.access);
  }

  _renderSlots() {
    const entries = this.mounts?.hudButtons() ?? [];
    const ids = new Set(entries.map((entry) => entry.id));
    for (const [id, element] of this._slots) {
      if (ids.has(id)) continue;
      element.remove();
      this._slots.delete(id);
    }
    for (const { id, def } of entries) {
      let element = this._slots.get(id);
      if (!element) {
        element = def.element ?? this._button(id, def);
        this._slots.set(id, element);
      }
      this.bar.insertBefore(element, this.zoomOut);
    }
    this.refresh();
  }

  /**
   * A plugin's button: its icon (else its label), its label as the tooltip.
   * @param {string} id
   * @param {HudButtonDef} def
   */
  _button(id, def) {
    const run = () => {
      def.run?.();
      this.refresh();
    };
    const element = hasIcon(def.icon) ? iconButton(def.icon, def.label, run, "table-hud__icon") : button(def.label, run, "table-hud__plugin", def.label);
    element.dataset.mount = id;
    if (def.toggle) element.setAttribute("aria-pressed", "false");
    return element;
  }

  /**
   * @param {HTMLElement} element
   * @param {HudButtonDef} def
   */
  _showPressed(element, def) {
    if (!def.toggle || def.element) return;
    const pressed = def.toggle() === true;
    element.setAttribute("aria-pressed", String(pressed));
    element.classList.toggle("is-active", pressed);
  }

  /** @param {SyncStatus} status */
  setStatus(status) {
    this.status.dataset.status = status;
    this.status.textContent = t(`status.${status}`);
  }

  /**
   * The dice log button: shown while the user may read the log, pressed while it is open.
   * @param {{available: boolean, open: boolean, unread: number}} state
   */
  setDiceLog({ available, open, unread }) {
    this.diceLog.hidden = !available;
    this.diceLog.classList.toggle("is-active", open);
    this.diceLog.setAttribute("aria-expanded", String(open));
    const label = unread === 1 ? t("diceLog.unreadOne")
      : unread ? t("diceLog.unread", { count: unread }) : t("diceLog.title");
    this.diceLog.title = label;
    this.diceLog.setAttribute("aria-label", label);
    this.diceLogBadge.hidden = !unread;
    this.diceLogBadge.textContent = unread > 9 ? "9+" : String(unread);
  }

  /**
   * The box selection switch: its icon and label name the current mode (its slot's gate shows it
   * to everyone who may select).
   * @param {"tokens" | "all"} mode
   */
  setSelectionMode(mode) {
    this.selectionMode.dataset.mode = mode;
    this.selectionMode.replaceChildren(icon(mode === "all" ? "objects" : "pawn"));
    const label = t("selection.switch", { mode: t(`selection.${mode}`) });
    this.selectionMode.setAttribute("aria-label", label);
    this.selectionMode.title = `${label}\n${t("selection.altHint")}`;
  }

  /**
   * @param {boolean} visible  the user has a character of their own in the campaign
   * @param {boolean} active  the character panel shows that character
   */
  setCharacter(visible, active) {
    this.characterFrame.hidden = !visible;
    this.character.hidden = !visible;
    this.character.classList.toggle("is-active", active);
    this.character.setAttribute("aria-pressed", String(active));
  }

  /**
   * The "Go to my token" button: how many of the user's own tokens they see on the table. With
   * none it is marked disabled (`aria-disabled`, so its hint stays readable on hover and focus).
   * @param {number} count
   */
  setMyTokens(count) {
    const label = count === 0 ? t("character.goToTokenNone")
      : count === 1 ? t("character.goToToken") : t("character.goToTokenNext", { count });
    this.characterGoTo.title = label;
    this.characterGoTo.setAttribute("aria-label", label);
    this.characterGoTo.setAttribute("aria-disabled", String(count === 0));
    this.characterGoTo.classList.toggle("is-disabled", count === 0);
  }

  /** @param {CharacterLook} look */
  setCharacterLook({ name, image, health }) {
    this.character.setAttribute("aria-label", `${t("character.mine")}: ${name}`);
    this.characterPortraitButton.title = t("character.viewPortrait", { name });
    this.characterPortraitButton.setAttribute("aria-label", this.characterPortraitButton.title);
    this.characterName.textContent = name;
    if (image) {
      if (this.characterImage.getAttribute("src") !== image) this.characterImage.src = image;
    } else {
      this.characterImage.removeAttribute("src");
    }
    this.characterImage.hidden = !image;
    this.characterSigil.hidden = !!image;
    this.characterSigil.textContent = initials(name);
    this.characterRing.classList.toggle("is-empty", !health);
    this.characterHealth.hidden = !health;
    if (health) {
      const ratio = health.value / health.max;
      this.characterHealth.textContent = t("tokens.health", { value: health.value, max: health.max });
      this.character.dataset.level = ratio > 0.5 ? "high" : ratio > 0.25 ? "mid" : "low";
      this.character.style.setProperty("--health", String(Math.round(ratio * 100)));
    } else {
      delete this.character.dataset.level;
    }
  }

  /**
   * The viewfinder's label (its slot's gate shows it): the saved views, or for a user without
   * them (a viewer) the way to the start view.
   * @param {boolean} hasMenu  the user keeps saved views (everyone but viewers)
   */
  labelViews(hasMenu) {
    const title = t(hasMenu ? "views.title" : "startView.go");
    this.views.title = title;
    this.views.setAttribute("aria-label", title);
  }

  /** A short shutter flash on the viewfinder: a view was saved. */
  flashViews() {
    this.views.classList.remove("is-flashing");
    // Restart the animation when saving twice in a row.
    void this.views.offsetWidth;
    this.views.classList.add("is-flashing");
  }

  /** @param {boolean} visible */
  setSoundHint(visible) {
    this.soundHint.hidden = !visible;
  }

  /** @param {number} scale */
  setZoom(scale) {
    // Called every camera frame: only touch the DOM when the shown value changes.
    const text = `${Math.round(scale * 100)}%`;
    if (this.zoom.textContent !== text) this.zoom.textContent = text;
  }

  /**
   * @param {string} message
   * @param {"info" | "error"} [level]
   * @param {boolean} [sticky]  stays until the returned function is called
   * @param {{href: string, text: string} | null} [link]  a link after the message, opened in a
   *   new tab
   * @returns {() => void} removes the toast
   */
  notify(message, level = "info", sticky = false, link = null) {
    const toast = document.createElement("div");
    toast.className = `table-toast table-toast--${level}`;
    toast.textContent = message;
    if (link) {
      const anchor = document.createElement("a");
      anchor.className = "table-toast__link";
      anchor.href = link.href;
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      anchor.textContent = link.text;
      toast.append(" ", anchor);
    }
    this.toasts.append(toast);
    const remove = () => toast.remove();
    if (!sticky) window.setTimeout(remove, TOAST_MS);
    return remove;
  }
}
