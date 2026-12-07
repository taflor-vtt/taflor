// @ts-check
import { frozenCopy, hooks } from "../plugins/hooks.js";
import { cssId } from "../plugins/ids.js";
import { CORE_OWNER, registries, RegistryError } from "../plugins/registry.js";
import { labelFrom, t } from "../i18n.js";

/**
 * Token overlays (SPEC §7.6, since 0.8.0): what a system draws on a token besides its picture,
 * name and health bar, such as stars above the head or status discs down an edge. They are the
 * `tokenOverlays` registry's. Since 0.9.0 the core registers none of its own: a host's or a
 * system's plugin draws them. Should the core register one, a plugin's def that names the same
 * `key` takes its place on every token.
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
 * Each `hiddenBy` gives the GM one switch, "Players see <label>", in the inspector and the context
 * menu (`hideSwitches`), on the tokens that have one of its overlays' keys. A def with `hiddenBy`
 * names its `key`.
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
 * @property {string} label  a label key, the overlay's name inside a sentence ("Players see <label>"):
 *   a key of the owning plugin's own labels, else of the core's, else plain text (`overlayLabel`)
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
    optionalKey(def.hiddenBy) &&
    (def.hiddenBy === undefined || def.key !== undefined);
  if (!fine) {
    throw new RegistryError(
      `tokenOverlays: ${id} needs a label and render(token, element), and at most a slot (${OVERLAY_SLOTS.join(", ")}), ` +
        "a when(token) and a key and hiddenBy of lower-case letters, digits and _ (hiddenBy with a key)",
    );
  }
}

/** @type {ActiveOverlay[] | null} */
let active = null;
/** @type {HideSwitch[] | null} */
let switches = null;
TOKEN_OVERLAYS.on("change", () => {
  active = null;
  switches = null;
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
 * @typedef {Object} HideSwitch
 * @property {string} key  the GM switch, a `data` key (the overlays' `hiddenBy`)
 * @property {string[]} keys  the `data` keys of its overlays
 * @property {string} label  the label key of its first overlay
 * @property {string} owner  that overlay's owner, whose labels the key is read in first
 */

/**
 * The GM's switches for what players see of tokens: one per `hiddenBy` of the overlays a token may
 * show, in their order.
 * @returns {HideSwitch[]}
 */
export function hideSwitches() {
  if (!switches) {
    /** @type {Map<string, HideSwitch>} */
    const byKey = new Map();
    for (const overlay of activeOverlays()) {
      const { def } = overlay;
      if (!def.key || !def.hiddenBy) continue;
      const known = byKey.get(def.hiddenBy);
      if (!known) byKey.set(def.hiddenBy, { key: def.hiddenBy, keys: [def.key], label: def.label, owner: overlay.owner });
      else if (!known.keys.includes(def.key)) known.keys.push(def.key);
    }
    switches = [...byKey.values()];
  }
  return switches;
}

/**
 * The switch's text, "Players see <label>". Players are kept from the data only where the host's
 * data policy uses the switch (`hideSwitchHint`).
 * @param {HideSwitch} hideSwitch
 */
export function hideSwitchLabel(hideSwitch) {
  return t("menu.playersSee", { label: overlayLabel(hideSwitch) });
}

/**
 * The text of an overlay's label (`{label, owner}`, an `ActiveOverlay`'s `info` with its owner or a
 * `HideSwitch`): a key of the owning plugin's own labels, else of the core's, else the text as it is.
 * @param {{label: string, owner: string}} overlay
 */
export function overlayLabel(overlay) {
  return labelFrom(overlay.owner, overlay.label);
}

/** What every switch says on hover: it keeps the data from players only by the host's policy. */
export function hideSwitchHint() {
  return t("menu.playersSeeHint");
}

/**
 * The tokens among `objects` the switch is for: those with one of its keys in their data, set or
 * not shown yet.
 * @template {{kind: string, data: {data?: Record<string, any>}}} O
 * @param {HideSwitch} hideSwitch
 * @param {O[]} objects
 * @returns {O[]}
 */
export function hideSwitchTokens(hideSwitch, objects) {
  return objects.filter((object) => object.kind === "token" && hideSwitch.keys.some((key) => object.data.data?.[key] != null));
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
