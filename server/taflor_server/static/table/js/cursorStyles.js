// @ts-check
import { cssId } from "./plugins/ids.js";
import { CORE_OWNER, registries, RegistryError } from "./plugins/registry.js";

/**
 * How a ghost cursor looks: the user's cursor style (`preferences.CURSOR_STYLES` on the server,
 * which sends the sender's style with every cursor), drawn in the user's colour. Shapes are
 * inline SVG on a 32 × 32 grid; `hotspot` is the point of the shape that sits on the pointer's
 * position. The styles are the `cursorStyles` registry's (`CURSOR_STYLES`). Styles with a `trail` leave sparkles or a comet tail behind (GhostCursors.js draws
 * those, and not with reduced motion or "reduce effects").
 */

/** Rendered size of a cursor shape, CSS px (the 32-unit grid is scaled to it). */
export const CURSOR_SIZE = 28;

/** @typedef {"sparkle" | "comet" | null} CursorTrail */
/**
 * A ghost cursor style (`cursorStyles`, SPEC §7.6): its shape as inline SVG on a 32 × 32 grid (the
 * style's code, never anything a user sent), the hotspot on that grid and the trail it leaves.
 * @typedef {{label: string, svg: string, hotspot: [number, number], trail?: CursorTrail}} CursorStyleDef
 */
/** @typedef {string} CursorStyle  a `cursorStyles` id */

/**
 * The styles: the core registers the arrow (the default), the bundled `cursors` plugin and
 * sea-pack (its seafaring ones) the others.
 */
export const CURSOR_STYLES = /** @type {import("./plugins/registry.js").Registry<CursorStyleDef>} */ (registries.registry("cursorStyles"));
CURSOR_STYLES.addCheck(checkCursorDef);

const DEFAULT_STYLE = "arrow";
CURSOR_STYLES.register(DEFAULT_STYLE, {
  label: "cursor.style.arrow",
  hotspot: [4, 3],
  svg: '<path class="c-fill c-edge" d="M4 3V26L10 20.4L14 29.5L18.2 27.7L14.4 18.8H22.4Z"/>',
}, CORE_OWNER);

/**
 * Refuse a def the cursor can't draw safely: its hotspot goes into a style attribute.
 * @param {any} def
 * @param {string} id
 */
function checkCursorDef(def, id) {
  const fine = typeof def?.label === "string" && typeof def.svg === "string" && Array.isArray(def.hotspot)
    && def.hotspot.length === 2 && def.hotspot.every((/** @type {unknown} */ value) => Number.isFinite(value))
    && [undefined, null, "sparkle", "comet"].includes(def.trail);
  if (!fine) throw new RegistryError(`cursorStyles: ${id} needs a label, an svg, a hotspot [x, y] and at most a sparkle or comet trail`);
}

/**
 * @param {unknown} style
 * @returns {CursorStyle}  unknown names show as the arrow (R-2)
 */
export function readCursorStyle(style) {
  return typeof style === "string" && CURSOR_STYLES.has(style) ? style : DEFAULT_STYLE;
}

/**
 * The styles to offer, in registration order (the core's first, then the plugins').
 * @returns {CursorStyle[]}
 */
export function cursorStyleIds() {
  return CURSOR_STYLES.list().map((entry) => entry.id);
}

/**
 * The trail a style leaves (null for none).
 * @param {CursorStyle} style
 * @returns {CursorTrail}
 */
export function cursorTrail(style) {
  return CURSOR_STYLES.get(readCursorStyle(style))?.trail || null;
}

/**
 * A cursor: the style's shape in `color` with its hotspot on the element's origin, and a name chip.
 * Place it with a `translate` to the pointer's screen position.
 * @param {CursorStyle} style
 * @param {string} color  any CSS colour
 * @param {string} [name]  the chip's text; none without it
 */
export function cursorElement(style, color, name) {
  const id = readCursorStyle(style);
  const { svg, hotspot } = /** @type {CursorStyleDef} */ (CURSOR_STYLES.get(id));
  const element = document.createElement("div");
  element.className = `table-cursor table-cursor--${cssId(id)}`;
  element.style.setProperty("--cursor-color", color);
  element.style.setProperty("--cursor-ink", inkFor(color));
  const scale = CURSOR_SIZE / 32;
  element.innerHTML =
    `<svg class="table-cursor__shape" width="${CURSOR_SIZE}" height="${CURSOR_SIZE}" viewBox="0 0 32 32" ` +
    `style="left:${-hotspot[0] * scale}px;top:${-hotspot[1] * scale}px" aria-hidden="true">${svg}</svg>`;
  if (name) {
    const chip = document.createElement("span");
    chip.className = "table-cursor__name";
    chip.textContent = name;
    element.append(chip);
  }
  return element;
}

/**
 * A dark or a light text colour, whichever reads better on `color` (`#rrggbb` or `hsl()`; other
 * colours count as light, like the automatic ones).
 * @param {string} color
 */
export function inkFor(color) {
  let luminance = 0.6;
  const hex = /^#([0-9a-f]{6})$/i.exec(color);
  const hsl = /^hsl\(\s*[\d.]+(?:deg)?[\s,]+([\d.]+)%[\s,]+([\d.]+)%/i.exec(color);
  if (hex) {
    const value = parseInt(hex[1], 16);
    const [r, g, b] = [value >> 16, (value >> 8) & 255, value & 255].map((channel) => {
      const c = channel / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  } else if (hsl) {
    luminance = Number(hsl[2]) / 100 - 0.2;
  }
  return luminance > 0.25 ? "#10131a" : "#f7f8fb";
}
