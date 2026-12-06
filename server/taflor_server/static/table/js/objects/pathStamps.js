// @ts-check
import { SVG_NS } from "../svg.js";

/**
 * The machinery that places stamp artwork along decorated paths and as path markers. The
 * artwork is a plugin's: each stamp brings its `shape` (the `paths` plugin's, sea-pack's). Inline
 * SVG path data, like `icons.js`, filled with `currentColor` so the path's colour applies.
 * Uploaded SVGs are not used.
 *
 * Every shape lives in a 24×24 box centred on (12, 12) and points **up**: the top is the
 * direction of travel. A stamp at tangent angle `a` (radians, SVG coordinates) is rotated by
 * `a * 180 / π + 90` degrees.
 */

/** @typedef {{d: string, evenOdd?: boolean}} StampShape  path data in the 24 px box, pointing up */

/** Degrees to add to a tangent's angle so that a stamp's top points along it. */
export const STAMP_ROTATION = 90;

/** The shapes are drawn in a 24 px box around (12, 12). */
export const STAMP_BOX = 24;

/** @typedef {{x: number, y: number, width: number, height: number}} StampBox */

/** @type {WeakMap<StampShape, StampBox>} by shape */
const bounds = new WeakMap();

/**
 * The box a stamp's artwork fills within its 24 px box, measured once per shape; the whole box
 * where it can't be measured (no rendered document).
 * @param {StampShape} shape
 */
export function stampBounds(shape) {
  let box = bounds.get(shape);
  if (!box) {
    box = { x: 0, y: 0, width: STAMP_BOX, height: STAMP_BOX };
    try {
      const svg = document.createElementNS(SVG_NS, "svg");
      svg.setAttribute("style", "position: absolute; width: 0; height: 0; visibility: hidden");
      const path = stampPath(shape, "");
      path.removeAttribute("id");
      svg.append(path);
      document.body.append(svg);
      const measured = path.getBBox();
      svg.remove();
      if (measured.width > 0 && measured.height > 0) box = { x: measured.x, y: measured.y, width: measured.width, height: measured.height };
    } catch {
      // Keep the whole box.
    }
    bounds.set(shape, box);
  }
  return box;
}

/**
 * A `<path>` with a stamp's artwork, for a `<defs>` block: `<use>` elements then place it.
 * @param {StampShape} stamp
 * @param {string} id
 * @returns {SVGPathElement}
 */
export function stampPath(stamp, id) {
  const path = document.createElementNS(SVG_NS, "path");
  path.id = id;
  path.setAttribute("d", stamp.d);
  path.setAttribute("fill", "currentColor");
  if (stamp.evenOdd) path.setAttribute("fill-rule", "evenodd");
  return path;
}
