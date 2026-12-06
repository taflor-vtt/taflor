// @ts-check
import { round2, seededRandom } from "../math.js";
import { SVG_NS } from "../svg.js";

/**
 * Helpers for image frames (`imageFrames` registry, SPEC §7.6), shared by the core's frames and
 * the bundled `image-frames` plugin. A frame's `render(layer, box, source)` fills the frame layer
 * in world px: an "inner" frame over the image (0…width × 0…height), an "outer" one around it, on
 * a layer reaching `thickness` past every edge with the image at (t, t) (`area`). Static parts are
 * `.if-sheet` SVGs over the layer (`sheet`); colours are classes whose custom properties the
 * frame's CSS sets on `.if-<id>`; SVG ids carry the layer's prefix (`frameIdPrefix`), so several
 * framed images can share a table. Shapes are seeded by the box size (`seeded`), so rendering the
 * same box again draws the same frame. Motion is CSS on transform and opacity only; the core
 * pauses it while the camera moves, with reduced motion and with the "image-frames" switch, so a
 * frame must look right at any point of its animation.
 */

/** @typedef {"inner" | "outer"} FramePlacement */
/** @typedef {{width: number, height: number, thickness: number}} FrameBox  world px */
/** @typedef {{url: string | null}} FrameSource  the framed image */
/**
 * @typedef {Object} ImageFrameDef  an `imageFrames` def
 * @property {string} label  a label key (`imageFrame.<id>` for the core's and the bundled ones)
 * @property {FramePlacement} placement
 * @property {boolean} animated  with `perfKey` (R-4)
 * @property {string} [perfKey]
 * @property {(layer: HTMLElement, box: FrameBox, source: FrameSource) => void} render  fills the
 *   layer, called again whenever the box or the image's URL changes, so it replaces the layer's
 *   children; a frame that loads the image ignores loads a later render overtook
 */
/** @typedef {[number, number]} Point */
/** @typedef {"top" | "right" | "bottom" | "left"} Side */
/** @typedef {{w: number, h: number, t: number, x: number, y: number, width: number, height: number}} Area
 *  the image (x, y, w, h) on the layer's sheet (width × height), frame thickness t */

let lastId = 0;

/**
 * A prefix for the SVG ids of one frame layer ("if3-"), the same on every render of it.
 * @param {HTMLElement} layer
 */
export function frameIdPrefix(layer) {
  if (!layer.dataset.ifId) layer.dataset.ifId = `if${++lastId}-`;
  return layer.dataset.ifId;
}

/**
 * The four mitred sides of a band between `outer` and `inner` px inside a width × height
 * rectangle, as polygon points: top, right, bottom, left, each listed outer edge first.
 * @param {number} width
 * @param {number} height
 * @param {number} outer
 * @param {number} inner
 * @returns {Record<Side, string>}
 */
export function bandSides(width, height, outer, inner) {
  const [a, b, w, h] = [outer, inner, width, height];
  /** @param {number[][]} points */
  const polygon = (points) => points.map(([x, y]) => `${round2(x)},${round2(y)}`).join(" ");
  return {
    top: polygon([[a, a], [w - a, a], [w - b, b], [b, b]]),
    right: polygon([[w - a, a], [w - a, h - a], [w - b, h - b], [w - b, b]]),
    bottom: polygon([[w - a, h - a], [a, h - a], [b, h - b], [w - b, h - b]]),
    left: polygon([[a, h - a], [a, a], [b, b], [b, h - b]]),
  };
}

/** World px with one decimal: plenty, and keeps the markup short. */
export function px(/** @type {number} */ n) {
  return String(Math.round(n * 10) / 10);
}

/**
 * A small seeded generator, seeded by the frame and the box size.
 * @param {string} name
 * @param {FrameBox} box
 * @returns {() => number}  numbers in [0, 1)
 */
export function seeded(name, box) {
  return seededRandom(`${name}/${Math.round(box.width)}x${Math.round(box.height)}`);
}

/**
 * Where the image sits on the frame's sheet: inner frames draw over the image, outer ones on a
 * sheet `t` larger on every side.
 * @param {FrameBox} box
 * @param {"inner" | "outer"} placement
 * @returns {Area}
 */
export function area(box, placement) {
  const { width: w, height: h, thickness: t } = box;
  return placement === "outer"
    ? { w, h, t, x: t, y: t, width: w + 2 * t, height: h + 2 * t }
    : { w, h, t, x: 0, y: 0, width: w, height: h };
}

/**
 * An SVG over the frame layer, or with `at` over that part of it, in world px.
 * @param {string} className
 * @param {number} width
 * @param {number} height
 * @param {string} markup
 * @param {{left: number, top: number} | null} [at]
 */
export function sheet(className, width, height, markup, at = null) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `if-sheet ${className}`);
  svg.setAttribute("viewBox", `0 0 ${px(width)} ${px(height)}`);
  svg.setAttribute("preserveAspectRatio", "none");
  if (at) {
    svg.style.left = `${px(at.left)}px`;
    svg.style.top = `${px(at.top)}px`;
    svg.style.width = `${px(width)}px`;
    svg.style.height = `${px(height)}px`;
  }
  svg.innerHTML = markup;
  return svg;
}

/** @param {number} x @param {number} y @param {number} w @param {number} h */
export function rectPath(x, y, w, h) {
  return `M${px(x)} ${px(y)}H${px(x + w)}V${px(y + h)}H${px(x)}Z`;
}

/**
 * A rectangle with round corners.
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {number} r
 */
export function roundRect(x, y, w, h, r) {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  const arc = (/** @type {number} */ ex, /** @type {number} */ ey) => `A${px(r)} ${px(r)} 0 0 1 ${px(ex)} ${px(ey)}`;
  return (
    `M${px(x + r)} ${px(y)}H${px(x + w - r)}${arc(x + w, y + r)}V${px(y + h - r)}${arc(x + w - r, y + h)}` +
    `H${px(x + r)}${arc(x, y + h - r)}V${px(y + r)}${arc(x + r, y)}Z`
  );
}

/** @param {Point[]} points @param {boolean} [close] */
export function polyPath(points, close = true) {
  return points.map(([x, y], i) => `${i ? "L" : "M"}${px(x)} ${px(y)}`).join("") + (close ? "Z" : "");
}

/** A dot for a path with round caps: a zero-length line. @param {number} x @param {number} y */
export function dot(x, y) {
  return `M${px(x)} ${px(y)}h0`;
}

/** A circle, left open (close it with "Z"). @param {number} x @param {number} y @param {number} r */
export function circlePath(x, y, r) {
  return `M${px(x - r)} ${px(y)}a${px(r)} ${px(r)} 0 1 0 ${px(2 * r)} 0a${px(r)} ${px(r)} 0 1 0 ${px(-2 * r)} 0`;
}

/**
 * Wrap a drawing function: every render starts from an empty layer. Set 4 calls it while it
 * loads, possibly before this module has run.
 * @param {(layer: HTMLElement, box: FrameBox) => void} draw
 * @returns {(layer: HTMLElement, box: FrameBox) => void}
 */
export function fresh(draw) {
  return (layer, box) => {
    layer.replaceChildren();
    draw(layer, box);
  };
}
