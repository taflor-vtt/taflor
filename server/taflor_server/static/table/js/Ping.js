// @ts-check
import { cssId } from "./plugins/ids.js";
import { DOT, RING } from "./api/pings.js";
import { effectEnabled } from "./effectSettings.js";
import { CORE_OWNER, registries, RegistryError } from "./plugins/registry.js";
import { userColor } from "./userColors.js";

/** @typedef {import("./Camera.js").Camera} Camera */

/** As the server (consumers.PING_LIMIT / PING_WINDOW): more pings are dropped there. */
const PING_LIMIT = 3;
const PING_WINDOW_MS = 2000;
/** How long a ping (ripple or edge arrow) stays; the CSS animations fit into it. */
export const PING_MS = 2600;
/** Distance of an edge arrow from the viewport border, in px. */
const EDGE_MARGIN = 28;

/**
 * @typedef {Object} Ping
 * @property {number} x  world coordinates
 * @property {number} y
 * @property {HTMLElement} ripple
 * @property {HTMLElement} arrow
 * @property {boolean | null} inside  where it was placed last; null before the first placement
 */

/**
 * How a user's pings look (their table preferences, `preferences.PING_STYLES`); everyone sees the
 * sender's style. The styles are the `pingStyles` registry's (SPEC §7.6): the core registers the
 * ripple (the default), the bundled `pings` plugin and sea-pack (its seafaring styles) the others;
 * the bundled `pings`
 * plugin the others. A def's `markup()` returns the ping's parts (`@taflor/api` `pings` has the
 * helpers): fixed markup of the plugin's code, never anything a user sent. Unknown names show as
 * the ripple (R-2).
 */
export const PING_STYLES = /** @type {import("./plugins/registry.js").Registry<PingStyleDef>} */ (registries.registry("pingStyles"));
/** @typedef {string} PingStyle  a `pingStyles` id */
/** @typedef {{label: string, markup: () => string}} PingStyleDef */

// A def's markup comes from code (a function), never from a data file (`DATA_DEF_REGISTRIES`).
PING_STYLES.addCheck((def, id) => {
  if (typeof def?.label !== "string" || typeof def.markup !== "function") throw new RegistryError(`pingStyles: ${id} needs a label and a markup() function`);
});

const DEFAULT_STYLE = "ripple";
PING_STYLES.register(DEFAULT_STYLE, { label: "ping.style.ripple", markup: () => `${RING}${RING}${DOT}` }, CORE_OWNER);

/**
 * A ping style that something registered, else the ripple.
 * @param {unknown} style
 * @returns {PingStyle}
 */
export function readPingStyle(style) {
  return typeof style === "string" && PING_STYLES.has(style) ? style : DEFAULT_STYLE;
}

/**
 * The styles to offer, in registration order (the core's first, then the plugins').
 * @returns {PingStyle[]}
 */
export function pingStyleIds() {
  return PING_STYLES.list().map((entry) => entry.id);
}

/**
 * The marker of one ping at the spot: its style's parts in the pinger's colour, or with reduced
 * motion (system or the table's "reduce effects") a still ring and dot that fade. A style nothing
 * registered (or whose markup fails) shows as the ripple.
 * @param {unknown} style
 * @param {string} color
 * @param {boolean} [reduced]
 */
export function pingElement(style, color, reduced = !effectEnabled("pings")) {
  const id = readPingStyle(style);
  const element = document.createElement("div");
  element.className = `table-ping table-ping--${reduced ? "still" : cssId(id)}`;
  element.style.setProperty("--ping-color", color);
  element.innerHTML = reduced ? `${RING}${DOT}` : pingMarkup(id, element);
  return element;
}

/**
 * @param {PingStyle} id
 * @param {HTMLElement} element  takes the ripple's class when the style's markup fails
 */
function pingMarkup(id, element) {
  try {
    const markup = /** @type {PingStyleDef} */ (PING_STYLES.get(id)).markup();
    if (typeof markup === "string") return markup;
  } catch (error) {
    console.warn(`[table] ping style ${id} failed`, error);
  }
  element.className = `table-ping table-ping--${DEFAULT_STYLE}`;
  return `${RING}${RING}${DOT}`;
}

/**
 * Pings on the table: a marker in the pinger's style and colour at a world position, with their
 * name, or an arrow at the viewport edge pointing towards it while the spot is out of view. Both follow
 * the camera; per frame only their transforms change.
 */
export class Pings {
  /**
   * @param {{overlay: HTMLElement, camera: Camera}} options
   */
  constructor({ overlay, camera }) {
    this.camera = camera;
    this.element = document.createElement("div");
    this.element.className = "table-pings";
    this.element.setAttribute("aria-hidden", "true");
    overlay.append(this.element);
    /** @type {Set<Ping>} */
    this.pings = new Set();
    /** Times of the local user's last pings, for the same throttle as the server's. */
    /** @type {number[]} */
    this._sent = [];
    camera.on("change", () => {
      if (this.pings.size) this._placeAll();
    });
  }

  /**
   * Whether the local user may ping now; counts the ping when it may.
   * @param {number} [now]
   */
  take(now = performance.now()) {
    this._sent = this._sent.filter((time) => now - time < PING_WINDOW_MS);
    if (this._sent.length >= PING_LIMIT) return false;
    this._sent.push(now);
    return true;
  }

  /**
   * @param {{x: number, y: number, name: string, userId: number | null, style?: unknown}} ping
   */
  show({ x, y, name, userId, style }) {
    const color = userColor(userId);
    const ripple = pingElement(style, color);
    const arrow = document.createElement("div");
    arrow.className = "table-ping-arrow";
    arrow.style.setProperty("--ping-color", color);
    arrow.innerHTML = '<span class="table-ping-arrow__head"></span>';
    for (const element of [ripple, arrow]) {
      const label = document.createElement("span");
      label.className = "table-ping__label";
      label.textContent = name;
      element.append(label);
    }
    /** @type {Ping} */
    const ping = { x, y, ripple, arrow, inside: null };
    this.pings.add(ping);
    this.element.append(ripple, arrow);
    this._place(ping, this.camera.rect);
    window.setTimeout(() => {
      ripple.remove();
      arrow.remove();
      this.pings.delete(ping);
    }, PING_MS);
  }

  _placeAll() {
    const rect = this.camera.rect;
    for (const ping of this.pings) this._place(ping, rect);
  }

  /**
   * @param {Ping} ping
   * @param {DOMRect} rect  the viewport
   */
  _place(ping, rect) {
    const screen = this.camera.worldToScreen(ping.x, ping.y);
    const inside = screen.x >= 0 && screen.y >= 0 && screen.x <= rect.width && screen.y <= rect.height;
    if (inside !== ping.inside) {
      ping.inside = inside;
      ping.ripple.hidden = !inside;
      ping.arrow.hidden = inside;
    }
    if (inside) {
      ping.ripple.style.transform = `translate(${screen.x}px, ${screen.y}px)`;
      return;
    }
    // Where the line from the viewport centre to the ping leaves the inset viewport.
    const cx = rect.width / 2;
    const cy = rect.height / 2;
    const dx = screen.x - cx;
    const dy = screen.y - cy;
    const halfW = Math.max(cx - EDGE_MARGIN, 1);
    const halfH = Math.max(cy - EDGE_MARGIN, 1);
    const t = Math.min(halfW / Math.abs(dx || 1e-9), halfH / Math.abs(dy || 1e-9));
    const angle = Math.atan2(dy, dx);
    ping.arrow.style.transform = `translate(${cx + dx * t}px, ${cy + dy * t}px)`;
    ping.arrow.style.setProperty("--ping-angle", `${angle}rad`);
    // The label sits on the side facing the table's middle, so it stays on screen.
    ping.arrow.classList.toggle("is-right", dx > 0);
    ping.arrow.classList.toggle("is-bottom", dy > 0);
  }
}
