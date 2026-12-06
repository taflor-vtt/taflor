// @ts-check
/**
 * The plugin's motions: gentle animations a path can play whatever its style (`data.motion`,
 * sped up or slowed down by `data.motion_speed`). The core plays them (`pathMotions.js`): a def's
 * `stamp` gives each stamp of a stamped style its animation, its `path` moves the whole drawing.
 *
 * - **Path motions** move the whole drawing: it draws itself, a glint runs along it, it floats.
 * - **Stamp motions** move each footprint, leaf or rune on its own: they appear step by step,
 *   wave, sway, spin or tremble. They need a style made of stamps (`stamped`).
 * - **Breathe** and **flicker** work on both; stamp styles get them per stamp, out of phase.
 * - **March** and **heartbeat** work on both too: stamps, or dashes along a line, chase like
 *   marquee lights; stamps thump together, a line beats as a whole. **Sparkle**, **ripple** and
 *   **rise** add small sparkles, rings or motes along any path.
 *
 * Everything is CSS (`paths.css`): opacity, transforms of a stamp's own wrapper,
 * `stroke-dashoffset` of a mask. No script runs per frame. Phases come from the stamp's index, so
 * every client shows the same picture; the newer motions also lock their cycle to the server
 * clock (`synced`), so a re-render or another client picks up the same beat.
 */

import { paths } from "@taflor/api";

import { clamp, round2, roundTo } from "./math.js";

const { appendSvg, glintColor, PhaseGroups, play, synced } = paths.decor;
const SVG_NS = "http://www.w3.org/2000/svg";

/** @typedef {import("@taflor/api").PathRenderContext} PathRenderContext */
/** @typedef {import("@taflor/api").PathMotion} PathMotion */


/**
 * "Draw" in DRAW_PIECES steps: a cycle has DRAW_SLOTS slots, pieces switch on in slots 0–15, the
 * drawing holds, then fades in slots 20–23 (`table-path-draw-in-*`, `table-path-draw-fade` in
 * table.css). A slot lasts DRAW_SLOT seconds, or a whole multiple of it for longer paths.
 */
const DRAW_PIECES = 16;
const DRAW_SLOTS = 24;
const DRAW_SLOT = 0.15;


/** At most this many sparkles, rings or motes on one path. */
const MAX_EXTRAS = { march: 36, sparkle: 36, ripple: 20, rise: 24 };

/** @type {Record<string, Omit<PathMotion, "group" | "label"> & {group?: string}>} the label is `path.motion.<id>` (main.js) */
export const MOTIONS = {
  trail: {
    scope: "stamps",
    group: "move",
    stamp(ctx, index, count, { speed }) {
      // One stamp after another, like someone walking the path; the last few stay visible
      // and fade behind the walker. The cycle is the whole path, so the walk loops.
      const step = 0.42 / speed;
      const visible = Math.min(1, 6 / Math.max(1, count));
      const window = [0.5, 0.25, 0.12, 0.06, 0.03].reduce((best, value) =>
        Math.abs(value - visible) < Math.abs(best - visible) ? value : best,
      );
      return { animation: `trail-${Math.round(window * 100)}`, duration: Math.max(1, count) * step, delay: index * step };
    },
  },
  draw: {
    scope: "any",
    group: "move",
    path(ctx, wrapper, { speed }) {
      // The path draws itself from start to end in DRAW_PIECES steps, holds, fades and starts
      // over (`drawPieces`). This used to be a mask whose stroke grew along the curve: every
      // frame re-rendered the mask and everything under it, by far the most expensive motion.
      // Now nothing changes between the steps, and a step repaints a stamp or a clipped line.
      // The cycle is a whole number of DRAW_SLOTS × DRAW_SLOT, locked to the server clock: every
      // drawing path, whatever its length, changes only on the same grid of instants, so the
      // frames in between have nothing to repaint.
      const slots = Math.max(1, Math.round((clamp(ctx.sampler.length / 260, 2, 9) + 1.5) / (DRAW_SLOTS * DRAW_SLOT)));
      const timing = synced(slots * DRAW_SLOTS * DRAW_SLOT, speed);
      drawPieces(ctx, wrapper, timing);
      play(wrapper, "draw-fade", timing);
    },
  },
  glint: {
    scope: "any",
    group: "light",
    path(ctx, wrapper, { animate }) {
      // A bead of light runs along the path now and then.
      const { data, sampler } = ctx;
      const bead = clamp((data.width * 4) / Math.max(1, sampler.length), 0.01, 0.3);
      const glint = appendSvg(ctx.group, "path", {
        d: ctx.d,
        fill: "none",
        // Brighter than the path, so it shows on light maps and the dark table alike.
        stroke: glintColor(data.color),
        "stroke-width": Math.max(4, data.width * 1.4),
        "stroke-linecap": "round",
        pathLength: 1,
        "stroke-dasharray": `${roundTo(bead, 4)} 2`,
        class: "table-path-glint",
      });
      glint.style.setProperty("--glint-from", String(roundTo(bead, 4)));
      animate(glint, "glint", clamp(sampler.length / 220, 1.6, 7) + 1.2);
    },
  },
  float: {
    scope: "any",
    group: "move",
    path(ctx, wrapper, { animate }) {
      // The whole path drifts up and down, as if carried on water.
      wrapper.style.setProperty("--path-float", `${-round2(Math.max(3, ctx.data.width * 0.9))}px`);
      animate(wrapper, "float", 3.6);
    },
  },
  wave: {
    scope: "stamps",
    group: "move",
    stamp(ctx, index, count, { speed }) {
      // A wave running along the path: each stamp swings a little later than the one before.
      const duration = 1.8 / speed;
      return { animation: "wave-side", duration, delay: ((index * 0.14) / speed) % duration - duration };
    },
  },
  sway: {
    scope: "stamps",
    group: "move",
    stamp: (ctx, index, count, { phase, cycle }) => ({ animation: "sway", ...cycle(2.4 + phase) }),
  },
  pulse: {
    scope: "any",
    group: "light",
    stamp: (ctx, index, count, { phase, cycle }) => ({ animation: "breathe", ...cycle(2.6 + phase * 0.8) }),
    path(ctx, wrapper, { animate }) {
      animate(wrapper, "breathe-line", 3);
    },
  },
  flicker: {
    scope: "any",
    group: "light",
    stamp: (ctx, index, count, { phase, cycle }) => ({ animation: "blink", ...cycle(1.3 + phase * 1.4) }),
    path(ctx, wrapper, { animate }) {
      animate(wrapper, "blink", 1.6);
    },
  },
  spin: {
    scope: "stamps",
    group: "move",
    stamp: (ctx, index, count, { phase, cycle }) => ({ animation: index % 2 ? "spin-back" : "spin", ...cycle(5 + phase * 3) }),
  },
  turbulence: {
    scope: "stamps",
    group: "move",
    stamp: (ctx, index, count, { phase, cycle }) => ({ animation: "turbulence", ...cycle(1.4 + phase * 0.9) }),
  },
  march: {
    scope: "any",
    group: "move",
    // Marching ants: in each run of three stamps one is bright, and the bright one jumps a
    // stamp forward every step. Stepped opacity changes nothing between the steps.
    stamp: (ctx, index, count, { speed }) => ({ animation: "march", ...synced(0.9, speed, -(index % 3) / 3), phase: index % 3 }),
    path(ctx, wrapper, { speed }) {
      extras(ctx, "march", speed);
    },
  },
  heartbeat: {
    scope: "any",
    group: "light",
    stamp: (ctx, index, count, { speed }) => ({ animation: "heartbeat", ...synced(1.5, speed) }),
    path(ctx, wrapper, { speed }) {
      // A glow behind the line swells with each beat, the line brightens: lub-dub, rest.
      const { data } = ctx;
      const aura = /** @type {SVGElement} */ (document.createElementNS(SVG_NS, "path"));
      for (const [name, value] of Object.entries({
        d: ctx.d,
        fill: "none",
        stroke: data.color,
        "stroke-width": Math.max(6, data.width * 3.2),
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
        class: "table-path-aura",
      })) aura.setAttribute(name, String(value));
      ctx.group.insertBefore(aura, wrapper);
      const beat = synced(1.5, speed);
      play(aura, "heartbeat-aura", beat);
      play(wrapper, "heartbeat-line", beat);
    },
  },
  sparkle: {
    scope: "any",
    group: "along",
    path(ctx, wrapper, { speed }) {
      extras(ctx, "sparkle", speed);
    },
  },
  ripple: {
    scope: "any",
    group: "along",
    path(ctx, wrapper, { speed }) {
      extras(ctx, "ripple", speed);
    },
  },
  rise: {
    scope: "any",
    group: "along",
    path(ctx, wrapper, { speed }) {
      extras(ctx, "rise", speed);
    },
  },
};


/**
 * Marching dashes, sparkles, ripple rings or rising motes along the curve, on top of the drawing.
 * Each sits in a placed wrapper so its animation can transform it about its own centre: small
 * moving elements cost far less than an animated dash offset along a long stroke. With an HTML
 * layer (`ctx.html`) the wrapper of a sparkle, ring or mote is a small `<svg>` of its own, so
 * its transform runs on the compositor rather than repainting the path every frame.
 * @param {PathRenderContext} ctx
 * @param {"march" | "sparkle" | "ripple" | "rise"} id
 * @param {number} speed
 */
function extras(ctx, id, speed) {
  const { data, sampler } = ctx;
  const width = data.width;
  const step = { march: Math.max(30, width * 6), sparkle: Math.max(34, width * 6), ripple: Math.max(70, width * 12), rise: Math.max(40, width * 7) }[id];
  const count = Math.min(MAX_EXTRAS[id], Math.max(1, Math.floor(sampler.length / step)));
  const gap = sampler.length / count;
  const color = glintColor(data.color);
  const className = `table-path-extras table-path-extras--${id}`;
  // Sparkles, rings and motes move by transform: in the HTML layer each is a small SVG of its
  // own, whose animation runs on the compositor. Marching dashes only switch their opacity.
  const html = id !== "march" && ctx.html ? ctx.html.appendChild(Object.assign(document.createElement("div"), { className })) : null;
  const layer = html ? null : appendSvg(ctx.group, "g", { class: className });
  const marching = layer && id === "march" ? new PhaseGroups(layer) : null;
  /**
   * The place of one extra: draw it around 0 0 into `parent`; `target`, when given, takes the
   * animation instead of the shape.
   * @param {number} x  @param {number} y  @param {number} extent  how far the shape reaches
   * @returns {{parent: Element, target: SVGElement | null}}
   */
  const place = (x, y, extent) => {
    if (!html) return { parent: appendSvg(/** @type {SVGElement} */ (layer), "g", { transform: `translate(${round2(x)} ${round2(y)})` }), target: null };
    const box = /** @type {SVGSVGElement} */ (document.createElementNS(SVG_NS, "svg"));
    const size = round2(extent * 2);
    box.setAttribute("class", "table-path-extra");
    box.setAttribute("viewBox", `${-round2(extent)} ${-round2(extent)} ${size} ${size}`);
    box.style.left = `${round2(x - extent)}px`;
    box.style.top = `${round2(y - extent)}px`;
    box.style.width = box.style.height = `${size}px`;
    html.append(box);
    return { parent: box, target: box };
  };
  for (let index = 0; index < count; index++) {
    const distance = gap * (index + 0.5);
    const at = sampler.pointAt(distance);
    const tangent = sampler.tangentAt(distance);
    // A spread that looks random but is the same on every client.
    const scatter = (index * 0.618034) % 1;
    const side = (index % 2 ? 1 : -1) * (width * 0.7 + 3 + scatter * (width * 0.8 + 4));
    const onCurve = id === "ripple" || id === "march";
    const x = onCurve ? at.x : at.x - tangent.y * side;
    const y = onCurve ? at.y : at.y + tangent.x * side;
    if (marching) {
      // A dash along the tangent; like the stamps, one in three is bright, and the bright one
      // jumps forward every step. Dashes of one phase share their group's animation.
      const angle = round2((Math.atan2(tangent.y, tangent.x) * 180) / Math.PI);
      const length = round2(Math.min(gap * 0.6, Math.max(8, width * 2.6)));
      const strokeWidth = round2(Math.max(1.5, width * 0.55));
      const box = { x, y, angle, hx: (length + strokeWidth) / 2, hy: strokeWidth / 2 };
      const group = marching.group(box, { animation: "march", ...synced(0.9, speed, -(index % 3) / 3), phase: index % 3 });
      const place = appendSvg(group, "g", { transform: `translate(${round2(x)} ${round2(y)})` });
      appendSvg(place, "path", {
        d: `M${-length / 2} 0H${length / 2}`,
        transform: `rotate(${angle})`,
        stroke: color,
        "stroke-width": strokeWidth,
        "stroke-linecap": "round",
      });
      continue;
    }
    if (id === "sparkle") {
      const r = Math.max(3, width * 0.9) * (0.7 + scatter * 0.6);
      const rim = round2(Math.max(0.6, r * 0.12));
      const { parent, target } = place(x, y, r + rim);
      // Pale with a thin rim in the path's colour, so it shows on parchment and the dark table.
      const star = appendSvg(parent, "path", { d: sparklePath(r), fill: color, stroke: data.color, "stroke-width": rim, "stroke-linejoin": "round" });
      play(target || star, "sparkle", synced(2.6, speed, scatter));
    } else if (id === "ripple") {
      // The rings run from the start of the path to its end, a wave of drops.
      const r = round2(width * 1.6 + 8);
      const line = round2(Math.max(1.2, width * 0.3));
      const { parent, target } = place(x, y, r + line);
      const ring = appendSvg(parent, "circle", { r, fill: "none", stroke: color, "stroke-width": line });
      play(target || ring, "ripple", synced(2.8, speed, -index * 0.11));
    } else {
      const r = round2(Math.max(1.4, width * 0.35) * (0.7 + scatter * 0.6));
      const { parent, target } = place(x, y, r);
      const mote = appendSvg(parent, "circle", { r, fill: color });
      (target || mote).style.setProperty("--path-rise", `${-round2(width * 3 + 18 + scatter * 14)}px`);
      play(target || mote, "rise", synced(3.4, speed, scatter));
    }
  }
}

/**
 * A four-pointed sparkle of radius `r` around 0 0.
 * @param {number} r
 */
function sparklePath(r) {
  const n = round2(r * 0.22);
  return `M0 ${-round2(r)}L${n} ${-n}L${round2(r)} 0L${n} ${n}L0 ${round2(r)}L${-n} ${n}L${-round2(r)} 0L${-n} ${-n}Z`;
}

/**
 * Reveal `target` in DRAW_PIECES steps from the start of the curve to its end. Stamps switch
 * on one by one by their order along the curve (`table-path-anim--draw-in-<k>` on each), which
 * repaints only the stamp itself. Everything else (lines, a vine's stem) is clipped to corridors
 * along the curve, `coverWidth` wide, each switched on at its step; the first and last reach a
 * little past the ends, so caps there are covered too.
 * @param {PathRenderContext} ctx
 * @param {SVGElement} target
 * @param {{duration: number, delay: number}} timing
 */
function drawPieces(ctx, target, timing) {
  /** @type {Element[]} */
  const stamps = [];
  /** @type {Element[][]} runs of neighbouring non-stamp children (lines, a stem, runes), in order */
  const runs = [];
  let run = null;
  for (const child of target.children) {
    if (child.tagName === "defs") continue;
    // A stamp is a `use`, or the wrapper of one (stamps with a transform animation).
    const isStamp = child.tagName === "use" || (child.tagName === "g" && child.children.length === 1 && child.firstElementChild?.tagName === "use");
    if (isStamp) {
      stamps.push(child);
      run = null;
    } else {
      if (!run) runs.push((run = []));
      run.push(child);
    }
  }
  // Each stamp shows at its place along the curve, so styles that stamp in several passes
  // (shadows then stones, dust then stars) still draw from start to end, once. Neighbouring
  // stamps of the same step share one animated group (one compositing layer, not one each);
  // only neighbours, so the stacking order stays as drawn.
  const along = curvePlace(ctx.sampler);
  /** @type {{step: number, group: SVGGElement} | null} */
  let current = null;
  stamps.forEach((stamp, index) => {
    const fraction = along(stamp) ?? index / stamps.length;
    const step = Math.min(DRAW_PIECES - 1, Math.floor(fraction * DRAW_PIECES));
    if (!current || current.step !== step || stamp.previousElementSibling !== current.group) {
      const group = /** @type {SVGGElement} */ (document.createElementNS(SVG_NS, "g"));
      target.insertBefore(group, stamp);
      play(group, `draw-in-${step}`, timing);
      current = { step, group };
    }
    current.group.append(stamp);
  });
  if (!runs.length) return;

  const { sampler } = ctx;
  const length = sampler.length;
  const half = coverWidth(ctx) / 2;
  const start = sampler.pointAt(0);
  const startTangent = sampler.tangentAt(0);
  const end = sampler.pointAt(length);
  const endTangent = sampler.tangentAt(length);
  /** The point at arc length `s`, continued straight beyond the ends. @param {number} s */
  const at = (s) => {
    if (s < 0) return { point: { x: start.x + startTangent.x * s, y: start.y + startTangent.y * s }, tangent: startTangent };
    if (s > length) return { point: { x: end.x + endTangent.x * (s - length), y: end.y + endTangent.y * (s - length) }, tangent: endTangent };
    return { point: sampler.pointAt(s), tangent: sampler.tangentAt(s) };
  };
  const defs = appendSvg(ctx.group, "defs");
  const id = `${ctx.id}-draw`;
  const clip = appendSvg(defs, "clipPath", { id, clipPathUnits: "userSpaceOnUse" });
  for (let piece = 0; piece < DRAW_PIECES; piece++) {
    // Pieces overlap by a pixel, so no seam shows between them.
    const from = piece ? (piece * length) / DRAW_PIECES - 1 : -half;
    const to = piece < DRAW_PIECES - 1 ? ((piece + 1) * length) / DRAW_PIECES + 1 : length + half;
    const samples = Math.max(2, Math.ceil((to - from) / 6));
    const left = [];
    const right = [];
    for (let index = 0; index <= samples; index++) {
      const { point, tangent } = at(from + ((to - from) * index) / samples);
      left.push(`${round2(point.x - tangent.y * half)} ${round2(point.y + tangent.x * half)}`);
      right.push(`${round2(point.x + tangent.y * half)} ${round2(point.y - tangent.x * half)}`);
    }
    const corridor = appendSvg(clip, "path", { d: `M${left.join("L")}L${right.reverse().join("L")}Z` });
    play(corridor, `draw-in-${piece}`, timing);
  }
  // Each run gets its own clipped group where it was, so the stacking order stays as drawn.
  for (const members of runs) {
    const group = /** @type {SVGGElement} */ (document.createElementNS(SVG_NS, "g"));
    target.insertBefore(group, members[0]);
    group.append(...members);
    group.setAttribute("clip-path", `url(#${id})`);
  }
}

/** Points per path the stamps are matched against (`curvePlace`), and how far behind and
 * ahead of the previous match a stamp is looked for first. */
const ALONG_SAMPLES = 160;
const ALONG_BACK = 4;
const ALONG_AHEAD = 32;

/**
 * Where a stamp sits along the curve, 0 at the start to 1 at the end: its placement point (the
 * `translate` its transform begins with) matched to one of ALONG_SAMPLES points on the curve.
 * Undefined for an element without one. Stamps come in curve order within a pass, so each one is
 * first matched just ahead of the previous match; the nearest point overall wins only when it is
 * clearly closer (a new pass starting over). That keeps closed ends, crossings and tight bends
 * in order.
 * @param {PathRenderContext["sampler"]} sampler
 * @returns {(stamp: Element) => number | undefined}
 */
function curvePlace(sampler) {
  const points = Array.from({ length: ALONG_SAMPLES + 1 }, (_, index) => sampler.pointAt((index / ALONG_SAMPLES) * sampler.length));
  let previous = 0;
  return (stamp) => {
    const match = /^\s*translate\(\s*(-?[\d.]+)[\s,]+(-?[\d.]+)\s*\)/.exec(stamp.getAttribute("transform") || "");
    if (!match) return undefined;
    const x = Number(match[1]);
    const y = Number(match[2]);
    /** The nearest sample in `from`..`to`. @param {number} from @param {number} to */
    const nearest = (from, to) => {
      let best = from;
      let bestDistance = Infinity;
      for (let index = from; index <= to; index++) {
        const distance = (points[index].x - x) ** 2 + (points[index].y - y) ** 2;
        if (distance < bestDistance) {
          bestDistance = distance;
          best = index;
        }
      }
      return { index: best, distance: bestDistance };
    };
    const ahead = nearest(Math.max(0, previous - ALONG_BACK), Math.min(ALONG_SAMPLES, previous + ALONG_AHEAD));
    const anywhere = nearest(0, ALONG_SAMPLES);
    // Squared distances: "clearly closer" is less than half the distance.
    previous = anywhere.distance * 4 < ahead.distance ? anywhere.index : ahead.index;
    return previous / ALONG_SAMPLES;
  };
}

/**
 * Wide enough to cover what a style spreads beside its curve (leaves, river banks).
 * @param {PathRenderContext} ctx
 */
function coverWidth(ctx) {
  return Math.max(80, ctx.data.width * 14);
}
