// @ts-check
/**
 * sea-pack's path styles, motions and end marker (the `paths` plugin draws the path kind; these
 * are drawn by the core's path renderer like its styles). The helpers are `paths.decor`; the
 * artwork is `pathStamps.js`, each stamp handed over as its `shape`. The CSS of the motions
 * (bob, tide, gust) is in `sea-pack.css`; the styles' own animation (flow) is the core's.
 */

import { paths } from "@taflor/api";

import { STAMPS } from "./pathStamps.js";

const { alongCurve, appendSvg, beside, between, glintColor, jitterColor, layer, motionSpeed, offsetLine, ownMotion, play, shade, stroke, synced } =
  paths.decor;

/** @typedef {import("@taflor/api").PathRenderContext} PathRenderContext */
/** @typedef {Omit<import("@taflor/api").Stamp, "shape">} Stamp  one of this plugin's stamps, by name; `placeStamps` adds its artwork */

/** @param {number} value @param {number} min @param {number} max */
function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/** @param {number} value */
function round2(value) {
  return Math.round(value * 100) / 100;
}

/** @param {number} value @param {number} digits */
function roundTo(value, digits) {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

/**
 * Place this plugin's stamps (by name) with their artwork.
 * @param {PathRenderContext} ctx
 * @param {Stamp[]} stamps
 * @param {Element} [parent]
 * @param {{still?: boolean}} [options]
 */
function placeStamps(ctx, stamps, parent, options) {
  paths.decor.placeStamps(ctx, stamps.map((stamp) => ({ ...stamp, shape: STAMPS[stamp.name] })), parent, options);
}

/**
 * A stroke along the whole curve.
 * @param {PathRenderContext} ctx
 * @param {Record<string, string | number>} [attributes]
 */
function strokeCurve(ctx, attributes = {}) {
  return appendSvg(ctx.group, "path", {
    d: ctx.d,
    fill: "none",
    stroke: ctx.data.color,
    "stroke-width": ctx.data.width,
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    ...attributes,
  });
}

/**
 * The styles, in the picker's order (group `sea-pack:path-sea`). Labels are the core's
 * `path.style.<name>`.
 * @type {Record<string, Omit<import("@taflor/api").PathStyle, "group">>}
 */
export const STYLES = {
  wake: {
    label: "path.style.wake",
    defaults: { color: "#e6f3f5", width: 6, spacing: 1 },
    animatable: true,
    render(ctx) {
      // A ship's wake: churned water behind it, foam lines spreading in a V towards the start
      // (where the ship has been) and flecks of foam in between; the churn flows when animated.
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      const length = Math.max(1, ctx.sampler.length);
      const spread = (/** @type {number} */ distance) => width * (0.5 + 2.8 * Math.max(0, 1 - distance / length) ** 0.8);
      const step = Math.max(width * 0.8, length / 600);
      stroke(ctx, ctx.d, { stroke: "#2f7f8c", "stroke-width": width * 2.6, opacity: 0.22 });
      for (const side of [-1, 1]) {
        const line = offsetLine(ctx, step, (distance) => side * spread(distance));
        stroke(ctx, line, { "stroke-width": width * 0.9, opacity: 0.18 });
        stroke(ctx, line, { "stroke-width": Math.max(1, width * 0.32), opacity: 0.8 });
      }
      const flecks = layer(ctx, { fill: color });
      alongCurve(ctx, width * 1.1 * spacing, ({ at, tangent, distance }) => {
        const reach = spread(distance) * 0.85;
        for (let fleck = 0; fleck < 2; fleck++) {
          const spot = beside(at, tangent, between(random, -reach, reach));
          appendSvg(flecks, "circle", { cx: spot.x.toFixed(1), cy: spot.y.toFixed(1), r: (width * between(random, 0.1, 0.24)).toFixed(2), opacity: between(random, 0.35, 0.8).toFixed(2) });
        }
        return null;
      });
      const dash = width * 1.6 * spacing;
      const period = dash * 2.6;
      stroke(ctx, ctx.d, {
        "stroke-width": Math.max(1.5, width * 0.55),
        opacity: 0.7,
        "stroke-dasharray": `${dash.toFixed(1)} ${(period - dash).toFixed(1)}`,
        ...(ownMotion(ctx) ? { class: "table-path-anim table-path-anim--flow", style: `--dash-period: ${(period).toFixed(1)}px; animation-duration: ${(period / (width * 3) / motionSpeed(ctx)).toFixed(2)}s` } : {}),
      });
    },
  },
  pegleg: {
    label: "path.style.pegleg",
    defaults: { color: "#8b6b4a", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // A boot's sole and heel, then the round print of a wooden leg, in turns.
      const { width, spacing } = ctx.data;
      const print = width * 4;
      const random = ctx.random;
      const stamps = alongCurve(ctx, print * 0.95 * spacing, ({ at, tangent, angle, index }) => {
        const peg = index % 2 === 1;
        const spot = beside(at, tangent, (peg ? 1 : -1) * print * 0.3);
        return peg
          ? { name: "peg", x: spot.x, y: spot.y, angle, size: print * 1.05 }
          : { name: "shoe", x: spot.x, y: spot.y, angle: angle + between(random, -4, 4), size: print * between(random, 1.06, 1.14) };
      });
      placeStamps(ctx, stamps);
    },
  },
  rhumbline: {
    label: "path.style.rhumbline",
    defaults: { color: "#8c3b2c", width: 2, spacing: 1 },
    animatable: false,
    render(ctx) {
      // A chart's bearing line: a fine ink line with a tick across it every few lengths and a
      // small star at every fifth.
      const { color, width, spacing } = ctx.data;
      strokeCurve(ctx, { "stroke-width": Math.max(1, width * 0.7), opacity: 0.9 });
      let ticks = "";
      /** @type {Stamp[]} */
      const stars = [];
      alongCurve(ctx, width * 12 * spacing, ({ at, tangent, angle, index }) => {
        const reach = width * (index % 5 === 0 ? 2.6 : 1.6);
        const a = beside(at, tangent, -reach);
        const b = beside(at, tangent, reach);
        ticks += `M${a.x.toFixed(1)} ${a.y.toFixed(1)}L${b.x.toFixed(1)} ${b.y.toFixed(1)}`;
        if (index % 5 === 0) stars.push({ name: "star", x: at.x, y: at.y, angle: angle - 90, size: width * 5.5, color: shade(color, -0.05) });
        return null;
      });
      if (ticks) stroke(ctx, ticks, { "stroke-width": Math.max(0.8, width * 0.5), "stroke-linecap": "butt" });
      placeStamps(ctx, stars);
    },
  },
  current: {
    label: "path.style.current",
    defaults: { color: "#3fa7b5", width: 6, spacing: 1 },
    animatable: true,
    stamped: true,
    render(ctx) {
      // A sea current: a pale band of moving water with wavy arrows drifting along it; its
      // streaks flow when animated.
      const { color, width, spacing } = ctx.data;
      stroke(ctx, ctx.d, { "stroke-width": width * 3, opacity: 0.16 });
      const dash = width * 2 * spacing;
      const period = dash * 3;
      for (const side of [-1, 1]) {
        stroke(ctx, offsetLine(ctx, Math.max(width, ctx.sampler.length / 600), () => side * width * 1.1), {
          "stroke-width": Math.max(1, width * 0.18),
          stroke: shade(color, 0.25),
          opacity: 0.55,
          "stroke-dasharray": `${dash.toFixed(1)} ${(period - dash).toFixed(1)}`,
          ...(ownMotion(ctx) ? { class: "table-path-anim table-path-anim--flow", style: `--dash-period: ${(-period).toFixed(1)}px; animation-duration: ${(period / (width * 4) / motionSpeed(ctx)).toFixed(2)}s` } : {}),
        });
      }
      const stamps = alongCurve(ctx, width * 4.5 * spacing, ({ at, angle }) => ({ name: "currentArrow", x: at.x, y: at.y, angle, size: width * 3, color: shade(color, -0.08) }));
      placeStamps(ctx, stamps);
    },
  },
  kelp: {
    label: "path.style.kelp",
    defaults: { color: "#6f8a3c", width: 5, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // A kelp bed along the sea floor: fronds rising to either side in olive and brown greens.
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      stroke(ctx, ctx.d, { stroke: shade(color, -0.25), "stroke-width": Math.max(1, width * 0.3), opacity: 0.5 });
      const stamps = alongCurve(ctx, width * 1.7 * spacing, ({ at, tangent, angle, index }) => {
        const side = index % 2 ? 1 : -1;
        const size = width * between(random, 3.4, 5);
        // Rooted on the curve and leaning out to its side, bent forward by the current: the
        // stamp's top turns from along the curve towards its side.
        const turned = angle + side * between(random, 30, 62);
        const up = ((turned - 90) * Math.PI) / 180;
        const base = beside(at, tangent, side * width * 0.2);
        return {
          name: "kelp",
          x: base.x + Math.cos(up) * size * 0.45,
          y: base.y + Math.sin(up) * size * 0.45,
          angle: turned,
          size,
          color: jitterColor(color, random, 0.08, 14),
          mirror: side > 0,
        };
      });
      placeStamps(ctx, stamps);
    },
  },
  net: {
    label: "path.style.net",
    defaults: { color: "#d2c29a", width: 10, spacing: 1 },
    animatable: false,
    render(ctx) {
      // A fishing net laid out along the way: two head ropes, the mesh between them knotted where
      // it crosses, and cork floats on one rope.
      const { color, width, spacing } = ctx.data;
      const half = width / 2;
      const mesh = Math.max(3, width * 0.55 * spacing);
      const zig = (/** @type {number} */ flip) => offsetLine(ctx, mesh, (_distance, index) => (index % 2 ? flip : -flip) * half);
      stroke(ctx, `${zig(1)}${zig(-1)}`, { "stroke-width": Math.max(0.6, width * 0.07), opacity: 0.85 });
      const ropes = offsetLine(ctx, Math.max(mesh, ctx.sampler.length / 600), () => -half) + offsetLine(ctx, Math.max(mesh, ctx.sampler.length / 600), () => half);
      stroke(ctx, ropes, { stroke: shade(color, -0.22), "stroke-width": Math.max(1.2, width * 0.18) });
      const knots = layer(ctx, { fill: shade(color, -0.12) });
      alongCurve(ctx, mesh / 2, ({ at, tangent, index }) => {
        // The crossings lie halfway between the zigzags' corners, on the middle line.
        const spot = index % 2 ? at : beside(at, tangent, (index / 2) % 2 ? half : -half);
        appendSvg(knots, "circle", { cx: spot.x.toFixed(1), cy: spot.y.toFixed(1), r: Math.max(0.6, width * 0.07).toFixed(2) });
        return null;
      });
      const floats = alongCurve(ctx, width * 4 * spacing, ({ at, tangent, angle }) => {
        const spot = beside(at, tangent, -half);
        return { name: "linkRing", x: spot.x, y: spot.y, angle, size: width * 0.9, color: "#b5562c" };
      });
      placeStamps(ctx, floats);
    },
  },
  shipsroute: {
    label: "path.style.shipsroute",
    defaults: { color: "#5b4a36", width: 3, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // A sea route on a chart: a dashed line and a little ship sailing along it every so often.
      const { color, width, spacing } = ctx.data;
      strokeCurve(ctx, { "stroke-width": Math.max(1, width * 0.6), "stroke-linecap": "butt", "stroke-dasharray": `${width * 2.2} ${width * 1.6}`, opacity: 0.85 });
      // The ships stand upright, as on a chart, their bows towards where the route goes on.
      const size = width * 8;
      const stamps = alongCurve(ctx, width * 18 * spacing, ({ at, tangent }) => ({ name: "ship", x: at.x, y: at.y - size * 0.3, angle: 0, size, mirror: tangent.x < 0, color: shade(color, -0.04) }));
      placeStamps(ctx, stamps);
    },
  },
};

/**
 * The motions (labels `path.motion.<name>`), in the core's motion groups.
 * @type {Record<string, Omit<import("@taflor/api").PathMotion, "label">>}
 */
export const MOTIONS = {
  bob: {
    scope: "any",
    group: "path-motion-move",
    order: 180,
    // Each stamp a buoy: up and down with a little roll, out of step with its neighbours.
    stamp: (ctx, index, count, { phase, cycle }) => ({ animation: "bob", ...cycle(2.6 + phase * 1.2) }),
    path(ctx, wrapper, { animate }) {
      // The whole path rides a swell: up and down, rolling a hair.
      wrapper.style.setProperty("--path-float", `${-round2(Math.max(3, ctx.data.width * 0.8))}px`);
      animate(wrapper, "bob-line", 4.4);
    },
  },
  tide: {
    scope: "any",
    group: "path-motion-along",
    order: 190,
    path(ctx, wrapper, { speed }) {
      // A lighter band of water washes up the path and back, like a tide coming in and out.
      const { data, sampler } = ctx;
      const band = clamp((data.width * 22) / Math.max(1, sampler.length), 0.08, 0.6);
      const wash = appendSvg(ctx.group, "path", {
        d: ctx.d,
        fill: "none",
        stroke: glintColor(data.color),
        "stroke-width": Math.max(4, data.width * 1.8),
        "stroke-linecap": "round",
        pathLength: 1,
        "stroke-dasharray": `${roundTo(band, 4)} 2`,
        class: "table-path-tide",
      });
      wash.style.setProperty("--tide-from", String(roundTo(band, 4)));
      play(wash, "tide", synced(clamp(sampler.length / 160, 4, 12), speed));
    },
  },
  gust: {
    scope: "stamps",
    group: "path-motion-move",
    order: 200,
    stamp(ctx, index, count, { speed }) {
      // A gust sweeps along the path: each stamp bends a moment after the one before it.
      const duration = 3.2 / speed;
      return { animation: "gust", duration, delay: ((index * 0.09) / speed) % duration - duration };
    },
  },
};

/** The end marker: an anchor. */
export const ANCHOR = {
  label: "path.marker.anchor",
  order: 60,
  /**
   * @param {PathRenderContext} ctx
   * @param {{x: number, y: number}} at
   */
  render(ctx, at) {
    // Upright, dropped where the voyage ends: its arms rest on the end of the curve.
    const size = Math.max(20, ctx.data.width * 4.4);
    placeStamps(ctx, [{ name: "anchor", x: at.x, y: at.y - size * 0.3, angle: 0, size }], ctx.group, { still: true });
  },
};
