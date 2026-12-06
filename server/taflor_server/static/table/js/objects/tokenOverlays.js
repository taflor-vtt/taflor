// @ts-check
import { frozenCopy, hooks } from "../plugins/hooks.js";
import { cssId } from "../plugins/ids.js";
import { CORE_OWNER, registries, RegistryError } from "../plugins/registry.js";
import { t } from "../i18n.js";

/**
 * Token overlays (SPEC §7.6, since 0.8.0): what a system draws on a token besides its picture,
 * name and health bar, such as stars above the head or status discs down an edge. They are the
 * `tokenOverlays` registry's. The core draws two of its own (`builtinOverlays.js`); a plugin's def
 * that names the same `key` takes the core's place on every token.
 *
 * A def is `{label, render(token, element), slot?, key?, hiddenBy?, when?(token)}`:
 *
 * - `slot`: where the overlay sits, `above` the head (the default), down the `right` or the `left`
 *   edge. Overlays in one slot stack in registration order, the first nearest the token. The
 *   slots grow with the token and the zoom up to the same cap as the name (`--token-ui-max`).
 * - `key`: the token `data` key the overlay draws.
 * - `hiddenBy`: the GM switch (a `data` key) the GM uses to hide `key` from players. While it is
 *   on, the GM sees the overlay dimmed (`is-hidden-from-players`) with "hidden from players" after
 *   its title. That is all it does here: whether players get the key at all is the host's
 *   `DataKeyPolicy` (`hidden_by`, `visible_to`), which the server applies. Without one they get it,
 *   and the overlay draws it for them.
 * - `when(token)`: whether the token shows it. Without one, whether `data[key]` is set (and always
 *   without a key).
 * - `render(token, element)`: draws the overlay into its element, `div.table-token__overlay` with
 *   `data-overlay="<cssId(id)>"`. It runs whenever the token renders (its data changed, the
 *   overlays changed) and the token shows the overlay, and keeps the element between runs. The
 *   core clears the element's title before each run, so `render` sets it every time. It builds
 *   with `textContent` and DOM methods, never `innerHTML` from token data: players may write the
 *   keys of the tokens they control.
 *
 * `token` is a read-only copy of the object (`{id, name, data, ...}`). An overlay that throws is
 * hidden on that token and reported once. The `token.overlays` filter gets the list of
 * `{id, label, slot, key, hiddenBy}` a token would show and the token as context, and may drop or
 * reorder entries; it takes effect at a token's next render.
 */

/** Where an overlay may sit. */
export const OVERLAY_SLOTS = Object.freeze(["above", "right", "left"]);

/** A `data` key or switch an overlay names. */
const DATA_KEY_RE = /^[a-z][a-z0-9_]{0,63}$/;

/**
 * @typedef {Object} TokenOverlayDef
 * @property {string} label  a label key, or the text
 * @property {(token: any, element: HTMLElement) => void} render
 * @property {"above" | "right" | "left"} [slot]
 * @property {string} [key]
 * @property {string} [hiddenBy]
 * @property {(token: any) => boolean} [when]
 */

/**
 * @typedef {Object} ActiveOverlay
 * @property {string} id
 * @property {TokenOverlayDef} def
 * @property {string} owner
 * @property {Readonly<{id: string, label: string, slot: string, key: string | null, hiddenBy: string | null}>} info
 *   what the `token.overlays` filter sees
 */

export const TOKEN_OVERLAYS = /** @type {import("../plugins/registry.js").Registry<TokenOverlayDef>} */ (
  registries.registry("tokenOverlays")
);
TOKEN_OVERLAYS.addCheck(checkOverlayDef);

/**
 * Refuse a def the core can't place.
 * @param {any} def
 * @param {string} id
 */
export function checkOverlayDef(def, id) {
  const optionalKey = (/** @type {unknown} */ value) => value === undefined || (typeof value === "string" && DATA_KEY_RE.test(value));
  const fine =
    typeof def?.label === "string" &&
    def.label !== "" &&
    typeof def.render === "function" &&
    (def.when === undefined || typeof def.when === "function") &&
    (def.slot === undefined || OVERLAY_SLOTS.includes(def.slot)) &&
    optionalKey(def.key) &&
    optionalKey(def.hiddenBy);
  if (!fine) {
    throw new RegistryError(
      `tokenOverlays: ${id} needs a label and render(token, element), and at most a slot (${OVERLAY_SLOTS.join(", ")}), ` +
        "a when(token) and a key and hiddenBy of lower-case letters, digits and _",
    );
  }
}

/** @type {ActiveOverlay[] | null} */
let active = null;
TOKEN_OVERLAYS.on("change", () => {
  active = null;
});

/**
 * The overlays a token may show, in registration order: every registered def, less the core's
 * whose `key` a plugin's def names.
 * @returns {ActiveOverlay[]}
 */
export function activeOverlays() {
  if (!active) {
    const entries = TOKEN_OVERLAYS.list();
    const claimed = new Set(entries.filter((entry) => entry.owner !== CORE_OWNER && entry.def.key).map((entry) => entry.def.key));
    active = entries
      .filter((entry) => entry.owner !== CORE_OWNER || !entry.def.key || !claimed.has(entry.def.key))
      .map(({ id, def, owner }) => ({
        id,
        def,
        owner,
        info: Object.freeze({ id, label: def.label, slot: def.slot ?? "above", key: def.key ?? null, hiddenBy: def.hiddenBy ?? null }),
      }));
  }
  return active;
}

/**
 * The overlays of one token after the `token.overlays` filter. Without a filter it is
 * `activeOverlays()` itself and builds nothing.
 * @param {() => unknown} token  the read-only token, built only for a filter
 * @returns {ActiveOverlay[]}
 */
export function overlaysFor(token) {
  const list = activeOverlays();
  if (!hooks.has("token.overlays")) return list;
  const filtered = hooks.apply("token.overlays", Object.freeze(list.map((overlay) => overlay.info)), token());
  if (!Array.isArray(filtered)) return list;
  const byId = new Map(list.map((overlay) => [overlay.id, overlay]));
  /** @type {ActiveOverlay[]} */
  const chosen = [];
  for (const entry of filtered) {
    const overlay = byId.get(entry?.id);
    if (overlay) {
      chosen.push(overlay);
      byId.delete(overlay.id);
    }
  }
  return chosen;
}

/** Overlays already reported as failing, so a broken one doesn't flood the console. */
const reported = new Set();

/**
 * @param {ActiveOverlay} overlay
 * @param {unknown} error
 */
function report(overlay, error) {
  if (reported.has(overlay.id)) return;
  reported.add(overlay.id);
  console.error(`[plugin ${overlay.owner}] token overlay ${overlay.id} failed`, error);
}

/**
 * The overlay elements of one token: its slots and an element per overlay it ever showed.
 */
export class TokenOverlays {
  /** @param {HTMLElement} content  the token's content element, which the slots go into */
  constructor(content) {
    this.content = content;
    /** @type {Map<string, HTMLElement>} */
    this.slots = new Map();
    /** @type {Map<string, HTMLElement>} overlay id -> its element */
    this.elements = new Map();
    /** The ids last shown, in order, so the elements move only when the order changes. */
    this.order = "";
  }

  /**
   * Draw the overlays for the token's object data.
   * @param {Record<string, any>} object  the token's `ObjectData`
   */
  render(object) {
    /** @type {any} */
    let copy = null;
    const readOnly = () => (copy ??= frozenCopy(object));
    const overlays = overlaysFor(readOnly);
    const data = object.data ?? {};
    /** @type {[ActiveOverlay, HTMLElement][]} */
    const shown = [];
    const kept = new Set();
    for (const overlay of overlays) {
      kept.add(overlay.id);
      const { def } = overlay;
      // The core's own defs read the token as it is; a plugin's get the copy.
      const token = overlay.owner === CORE_OWNER ? object : readOnly();
      let element = this.elements.get(overlay.id);
      let show;
      try {
        show = def.when ? Boolean(def.when(token)) : !def.key || (data[def.key] !== undefined && data[def.key] !== null);
      } catch (error) {
        report(overlay, error);
        show = false;
      }
      if (!show) {
        if (element) element.hidden = true;
        continue;
      }
      if (!element) {
        element = document.createElement("div");
        element.className = "table-token__overlay";
        element.dataset.overlay = cssId(overlay.id);
        this.elements.set(overlay.id, element);
      }
      const hidden = Boolean(def.hiddenBy) && data[/** @type {string} */ (def.hiddenBy)] === true;
      element.title = "";
      try {
        def.render(token, element);
      } catch (error) {
        report(overlay, error);
        element.hidden = true;
        continue;
      }
      element.hidden = false;
      element.classList.toggle("is-hidden-from-players", hidden);
      if (hidden) {
        const note = t("tokens.hiddenFromPlayers");
        element.title = element.title ? `${element.title} (${note})` : note;
      }
      shown.push([overlay, element]);
    }
    for (const [id, element] of this.elements) {
      if (kept.has(id)) continue;
      element.remove();
      this.elements.delete(id);
    }
    const order = shown.map(([overlay]) => overlay.id).join("\n");
    if (order !== this.order) {
      this.order = order;
      for (const [overlay, element] of shown) this.slot(overlay.def.slot ?? "above").append(element);
    }
    for (const [name, slot] of this.slots) {
      slot.hidden = !shown.some(([overlay]) => (overlay.def.slot ?? "above") === name);
    }
  }

  /**
   * The slot element, made the first time an overlay sits in it.
   * @param {string} name
   */
  slot(name) {
    let slot = this.slots.get(name);
    if (!slot) {
      slot = document.createElement("div");
      slot.className = `table-token__slot table-token__slot--${name}`;
      this.content.append(slot);
      this.slots.set(name, slot);
    }
    return slot;
  }
}
