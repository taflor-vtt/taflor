// @ts-check
/**
 * The plugin's end markers, drawn at a path's start or end (`data.start`, `data.end`) on top of
 * its style, in the path's colour. The artwork is in `stamps.js`.
 */

import { paths } from "@taflor/api";

import { STAMPS } from "./stamps.js";

const { placeStamps, STAMP_ROTATION } = paths.decor;

/** @typedef {import("@taflor/api").PathRenderContext} PathRenderContext */
/** @typedef {{x: number, y: number}} Point */

/**
 * The size of a marker: big enough to read on a thin path, in step with a thick one.
 * @param {PathRenderContext} ctx
 * @param {number} factor
 * @param {number} minimum
 */
function markerSize(ctx, factor, minimum) {
  return Math.max(minimum, ctx.data.width * factor);
}

/**
 * One still stamp of the plugin's artwork.
 * @param {PathRenderContext} ctx
 * @param {string} name
 * @param {{x: number, y: number, angle: number, size: number}} at
 */
function mark(ctx, name, at) {
  placeStamps(ctx, [{ name, shape: STAMPS[name], ...at }], ctx.group, { still: true });
}

/** @type {Record<string, {render: (ctx: PathRenderContext, at: Point, direction: Point) => void}>} */
export const MARKERS = {
  arrow: {
    render(ctx, at, direction) {
      // The head sits on the end of the curve and points away from it.
      const size = markerSize(ctx, 3.4, 16);
      const angle = (Math.atan2(direction.y, direction.x) * 180) / Math.PI + STAMP_ROTATION;
      mark(ctx, "arrow", { x: at.x + direction.x * size * 0.35, y: at.y + direction.y * size * 0.35, angle, size });
    },
  },
  dot: {
    render(ctx, at) {
      mark(ctx, "dot", { x: at.x, y: at.y, angle: 0, size: markerSize(ctx, 2.6, 12) });
    },
  },
  cross: {
    render(ctx, at) {
      // "X marks the spot": upright, like on an old map.
      mark(ctx, "cross", { x: at.x, y: at.y, angle: 0, size: markerSize(ctx, 4, 18) });
    },
  },
  flag: {
    render(ctx, at) {
      // Upright, its pole standing on the end of the curve.
      const size = markerSize(ctx, 4.6, 22);
      mark(ctx, "flag", { x: at.x + size * 0.13, y: at.y - size * 0.42, angle: 0, size });
    },
  },
};
