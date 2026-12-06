// @ts-check
/**
 * Helpers for token frame builders (`tokenFrames` registry, SPEC §7.6): markup along the token's
 * outline. A builder gets the outline (`build(outline)`) and returns SVG markup in a 0…100 box
 * around the token, which may reach 14 % past it; colours are the `tf-f*` / `tf-s*` classes whose
 * custom properties the frame's CSS sets on `.table-token[data-frame="<cssId(id)>"]` (see the core's
 * `objects/tokenFrames.js`). Shared by the core's frames and the bundled `token-frames` plugin.
 */

/** @typedef {"round" | "square"} TokenShape */
/** @typedef {{x: number, y: number, a: number}} Spot  a point on an outline, `a` turns local up outward */
/**
 * The token's outline, offset outward by `d` (inward when negative), in the 0…100 box.
 * @typedef {Object} Outline
 * @property {TokenShape} shape
 * @property {(d: number) => number} radius  the corner radius (round: the circle's)
 * @property {(d: number) => number} length
 * @property {(d: number) => string} path  SVG path data, clockwise from the top middle
 * @property {(t: number, d: number) => Spot} at  the point at `t` (0…1, clockwise from the top middle)
 * @property {(count: number, d: number, phase?: number) => Spot[]} spots  evenly spaced points
 * @property {(gap: number, d: number, min?: number) => number} count  a count that spaces items about `gap` apart
 */
/**
 * What a builder returns: the static layer, the animated layer and its motion (a `tf-anim--*`
 * class: spin turns round tokens and pulses square ones, sway rocks a little, pulse/twinkle/
 * flicker change the opacity, rise lifts and fades, breathe scales a little, strike flashes).
 * @typedef {{base: string, anim: string, motion: string}} FrameMarkup
 */

/**
 * A number for the markup, rounded to 2 decimals.
 * @param {number} value
 */
function num(value) {
  return String(Math.round(value * 100) / 100);
}

/**
 * A stroked outline.
 * @param {Outline} o
 * @param {number} d
 * @param {string} cls  colour classes
 * @param {number} width
 * @param {string} [extra]  more attributes
 */
export function ring(o, d, cls, width, extra = "") {
  return `<path class="${cls}" fill="none" stroke-width="${num(width)}" d="${o.path(d)}" ${extra}/>`;
}

/**
 * Copies of `markup` at the spots, turned outward (local up points away from the token).
 * @param {Spot[]} spots
 * @param {string | ((index: number) => string)} markup
 * @param {(index: number) => number} [turn]  extra rotation per item
 */
export function place(spots, markup, turn) {
  return spots
    .map((spot, index) => {
      const inner = typeof markup === "function" ? markup(index) : markup;
      const angle = spot.a + (turn ? turn(index) : 0);
      return `<g transform="translate(${num(spot.x)} ${num(spot.y)}) rotate(${num(angle)})">${inner}</g>`;
    })
    .join("");
}

/**
 * Path data of a polyline through outline points, `[t, d]` each.
 * @param {Outline} o
 * @param {[number, number][]} points
 */
export function trace(o, points) {
  return points.map(([t, d], index) => `${index ? "L" : "M"}${num(o.at(t, d).x)} ${num(o.at(t, d).y)}`).join("");
}

