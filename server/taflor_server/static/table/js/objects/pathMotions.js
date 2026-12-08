// @ts-check
import { effectEnabled } from "../effectSettings.js";
import { CORE_OWNER, registries } from "../plugins/registry.js";
import { round2, roundTo } from "../math.js";
import { serverClock } from "../ServerClock.js";
import { appendSvg, SVG_NS } from "../svg.js";

/**
 * Motions: gentle animations a path can play whatever its style (`data.motion`, sped up or
 * slowed down by `data.motion_speed`), the defs of the `pathMotions` registry. Most come with the
 * bundled `paths` plugin and sea-pack; the core has `none` and `own` (the style's own animation).
 * The server's list is `path_styles.PATH_MOTIONS`; labels are
 * `path.motion.<id>`.
 *
 * A def's `stamp(ctx, index, count, {speed, phase, cycle})` gives each stamp of a stamped style
 * its animation (a per-stamp motion); its `path(ctx, wrapper, {speed, animate})` moves the whole
 * drawing, which this module first wraps. A def without `stamp` plays on stamped styles as a
 * path motion too.
 *
 * Everything is CSS: opacity, transforms of a stamp's own wrapper, `stroke-dashoffset` of a
 * mask. No script runs per frame. Motions are off under `prefers-reduced-motion` (table.css)
 * and the table's "reduce effects" setting (not rendered), and paused while the page is hidden.
 * Phases come from the stamp's index, so every client shows the same picture; the newer
 * motions also lock their cycle to the server clock (`synced`), so a re-render or another
 * client picks up the same beat.
 */

/** @typedef {import("./pathStyles.js").PathRenderContext} PathRenderContext */
/** @typedef {import("./pathStyles.js").PathStyle} PathStyle */
/** @typedef {import("./pathData.js").PathData} PathData */

/**
 * @typedef {{animation: string, duration: number, delay: number, phase?: number}} StampAnimation
 *   a `table-path-anim--<animation>`; stamps with the same `phase` share one group
 *   (`PhaseGroups`)
 */

/**
 * @typedef {Object} PathMotion
 * @property {string} label  i18n key
 * @property {"any" | "stamps" | "own"} scope  which styles can play it
 * @property {string} [group]  the motion menu's group, a `groups` id (`path-motion-<group>`);
 *   none and own have none
 * @property {number} [order]  its place in the menu
 * @property {(ctx: PathRenderContext, index: number, count: number,
 *   timing: {speed: number, phase: number, cycle: (seconds: number, offset?: number) => {duration: number, delay: number}}) =>
 *   StampAnimation | null} [stamp]  the animation of stamp `index` of `count`
 * @property {(ctx: PathRenderContext, wrapper: SVGGElement,
 *   timing: {speed: number, animate: (target: SVGElement, name: string, seconds: number) => void}) => void} [path]
 *   moves the drawing, which is in `wrapper`
 */

/** The motion menu's groups (`groups` registry, labels `path.motionGroup.<group>`). */
export const MOTION_GROUPS = Object.freeze({ move: "path-motion-move", light: "path-motion-light", along: "path-motion-along" });

/** The speeds offered in the path bar. */
export const MOTION_SPEEDS = [0.5, 1, 2];

/** @returns {import("../plugins/registry.js").Registry<PathMotion>} */
export function pathMotionRegistry() {
  return /** @type {any} */ (registries.registry("pathMotions"));
}

/**
 * The registered motions in menu order (`order`, then registration).
 * @returns {string[]}
 */
export function pathMotionIds() {
  const entries = pathMotionRegistry().list();
  return entries
    .map((entry, index) => ({ id: entry.id, order: entry.def.order ?? Infinity, index }))
    .sort((a, b) => a.order - b.order || a.index - b.index)
    .map((entry) => entry.id);
}

/**
 * The motion for an id, or undefined.
 * @param {string | null | undefined} id
 * @returns {PathMotion | undefined}
 */
export function pathMotion(id) {
  return typeof id === "string" ? pathMotionRegistry().get(id) : undefined;
}

/**
 * Whether `style` can play the motion `id`.
 * @param {PathStyle} style
 * @param {string} id
 */
export function motionFits(style, id) {
  const motion = pathMotion(id);
  if (!motion) return false;
  if (motion.scope === "own") return style.animatable;
  if (motion.scope === "stamps") return style.stamped === true;
  return true;
}

/**
 * The motion a render plays, or null: none chosen, it doesn't fit the style, or the user
 * reduced effects.
 * @param {PathStyle} style
 * @param {PathData} data
 * @returns {{id: string, stamps: boolean} | null}
 */
export function activeMotion(style, data) {
  watchPageVisibility();
  const id = data.motion;
  if (!id || id === "none" || !motionFits(style, id) || !effectEnabled("path-motions")) return null;
  return { id, stamps: style.stamped === true && typeof pathMotion(id)?.stamp === "function" };
}

/**
 * Whether the style should play its own animation in this render.
 * @param {PathRenderContext} ctx
 */
export function ownMotion(ctx) {
  return ctx.motion?.id === "own";
}

/**
 * Animation durations divide by this.
 * @param {PathRenderContext} ctx
 */
export function motionSpeed(ctx) {
  const speed = ctx.data.motion_speed;
  return typeof speed === "number" && speed > 0 ? speed : 1;
}

/**
 * Duration and delay of a cycle locked to the server clock: every client (and every re-render)
 * is at the same point of it. `offset` shifts this element's phase by a fraction of the cycle.
 * @param {number} seconds  cycle length at normal speed
 * @param {number} speed
 * @param {number} [offset]
 */
export function synced(seconds, speed, offset = 0) {
  const duration = seconds / speed;
  const phase = (serverClock.now() / 1000 / duration + offset) % 1;
  return { duration, delay: -phase * duration };
}

/**
 * The animation of stamp `index` of `count` for a per-stamp motion, or null. Stamps with the
 * same `phase` play the same opacity animation in step: `placeStamps` gives them one shared
 * group (`PhaseGroups`) instead of an animation each.
 * @param {PathRenderContext} ctx
 * @param {number} index
 * @param {number} count
 * @returns {{animation: string, delay: number, duration: number, phase?: number} | null}
 */

/**
 * The animation of stamp `index` of `count` for a per-stamp motion, or null. Stamps with the
 * same `phase` play the same opacity animation in step: `placeStamps` gives them one shared
 * group (`PhaseGroups`) instead of an animation each.
 * @param {PathRenderContext} ctx
 * @param {number} index
 * @param {number} count
 * @returns {StampAnimation | null}
 */
export function stampMotion(ctx, index, count) {
  const motion = ctx.motion;
  if (!motion || !motion.stamps) return null;
  const stamp = pathMotion(motion.id)?.stamp;
  if (!stamp) return null;
  const speed = motionSpeed(ctx);
  // A spread of phases that looks random but is the same on every client.
  const phase = (index * 0.618034) % 1;
  /** @param {number} seconds  @param {number} [offset] fraction of the cycle */
  const cycle = (seconds, offset = phase) => {
    const duration = seconds / speed;
    return { duration, delay: -offset * duration };
  };
  return stamp(ctx, index, count, { speed, phase, cycle }) ?? null;
}

/**
 * Apply a path motion to what the style drew: everything in `ctx.group` so far moves into a
 * wrapper that carries the motion. Called after the style rendered, before markers and label,
 * which stay still. Per-stamp motions were applied while stamping (`placeStamps`).
 * @param {PathRenderContext} ctx
 */
export function applyPathMotion(ctx) {
  const motion = ctx.motion;
  if (!motion || motion.stamps || motion.id === "own" || !ctx.group.firstChild) return;
  const speed = motionSpeed(ctx);
  const wrapper = /** @type {SVGGElement} */ (document.createElementNS(SVG_NS, "g"));
  wrapper.append(...ctx.group.childNodes);
  ctx.group.append(wrapper);
  /** @param {SVGElement} target  @param {string} name  @param {number} seconds */
  const animate = (target, name, seconds) => {
    target.classList.add("table-path-anim", `table-path-anim--${name}`);
    target.style.animationDuration = `${round2(seconds / speed)}s`;
  };
  pathMotion(motion.id)?.path?.(ctx, wrapper, { speed, animate });
}


/**
 * Give `target` a motion's animation with a server-clock-locked timing.
 * @param {SVGElement} target
 * @param {string} name
 * @param {{duration: number, delay: number}} timing
 */
export function play(target, name, timing) {
  target.classList.add("table-path-anim", `table-path-anim--${name}`);
  target.style.animationDuration = `${roundTo(timing.duration, 3)}s`;
  target.style.animationDelay = `${roundTo(timing.delay, 3)}s`;
}

/**
 * A rectangle a group member covers: centre, turn in degrees, half width and half height.
 * @typedef {{x: number, y: number, angle: number, hx: number, hy: number}} PhaseBox
 */

/** Room between two members of a band, so that not even their anti-aliased edges touch. */
const PHASE_MARGIN = 1;
/** Cell size (px) of the grid that finds the members of a band near a new one. */
const PHASE_CELL = 64;

/**
 * Shared groups for elements that play the same opacity animation in step ("march": one in
 * three stamps or dashes is bright). Chrome gives every animated SVG element a compositing
 * layer of its own and restyles it every frame, so a long marching path of hundreds of stamps
 * cost hundreds of layers; one animated group per phase costs one.
 *
 * A group's opacity looks like its members' own only where they don't overlap, and grouping
 * moves members of one phase ahead of the others. So the members form bands: an element that
 * would overlap a member of the current band starts a new band, with new groups after the old
 * ones. Overlapping elements keep their order and their own opacity; the picture is the same.
 */
export class PhaseGroups {
  /** @param {Element} parent  where the groups go, in order */
  constructor(parent) {
    this.parent = parent;
    // Set by `close`, here and at each new band.
    /** @type {Map<number, SVGElement>} */
    this.groups;
    /** @type {Map<string, PhaseBox[]>} */
    this.cells;
    this.close();
  }

  /**
   * The group that an element covering `box` joins to play `motion`.
   * @param {PhaseBox} box
   * @param {{animation: string, duration: number, delay: number, phase: number}} motion
   */
  group(box, motion) {
    const keys = cellKeys(box);
    if (keys.some((key) => this.cells.get(key)?.some((other) => boxesOverlap(box, other)))) this.close();
    for (const key of keys) {
      const cell = this.cells.get(key);
      if (cell) cell.push(box);
      else this.cells.set(key, [box]);
    }
    let group = this.groups.get(motion.phase);
    if (!group) {
      group = appendSvg(this.parent, "g");
      play(group, motion.animation, motion);
      this.groups.set(motion.phase, group);
    }
    return group;
  }

  /** End the band: what follows goes into new groups after everything placed so far. */
  close() {
    /** @type {Map<number, SVGElement>} the current band's group per phase */
    this.groups = new Map();
    /** @type {Map<string, PhaseBox[]>} the current band's members by grid cell */
    this.cells = new Map();
  }
}

/**
 * The grid cells a box (with its margin) touches.
 * @param {PhaseBox} box
 */
function cellKeys(box) {
  const turn = (box.angle * Math.PI) / 180;
  const cos = Math.abs(Math.cos(turn));
  const sin = Math.abs(Math.sin(turn));
  const ex = box.hx * cos + box.hy * sin + PHASE_MARGIN;
  const ey = box.hx * sin + box.hy * cos + PHASE_MARGIN;
  const keys = [];
  for (let cx = Math.floor((box.x - ex) / PHASE_CELL); cx <= Math.floor((box.x + ex) / PHASE_CELL); cx++) {
    for (let cy = Math.floor((box.y - ey) / PHASE_CELL); cy <= Math.floor((box.y + ey) / PHASE_CELL); cy++) keys.push(`${cx},${cy}`);
  }
  return keys;
}

/**
 * Whether two turned rectangles come closer than PHASE_MARGIN (separating axis test).
 * @param {PhaseBox} a
 * @param {PhaseBox} b
 */
function boxesOverlap(a, b) {
  for (const box of [a, b]) {
    const turn = (box.angle * Math.PI) / 180;
    for (const [ax, ay] of [
      [Math.cos(turn), Math.sin(turn)],
      [-Math.sin(turn), Math.cos(turn)],
    ]) {
      const gap = Math.abs((b.x - a.x) * ax + (b.y - a.y) * ay) - reach(a, ax, ay) - reach(b, ax, ay);
      if (gap > PHASE_MARGIN) return false;
    }
  }
  return true;
}

/**
 * Half the length of a box's shadow on the unit axis `ax` `ay`.
 * @param {PhaseBox} box
 * @param {number} ax
 * @param {number} ay
 */
function reach(box, ax, ay) {
  const turn = (box.angle * Math.PI) / 180;
  const cos = Math.cos(turn);
  const sin = Math.sin(turn);
  return box.hx * Math.abs(cos * ax + sin * ay) + box.hy * Math.abs(-sin * ax + cos * ay);
}

let watchingVisibility = false;

/** Pause path animations while the page is hidden (`.is-page-hidden` on the root element). */
function watchPageVisibility() {
  if (watchingVisibility || typeof document === "undefined") return;
  watchingVisibility = true;
  const update = () => document.documentElement.classList.toggle("is-page-hidden", document.hidden);
  document.addEventListener("visibilitychange", update);
  update();
}

/**
 * The path colour mixed two thirds of the way to white.
 * @param {string} hex
 */
export function glintColor(hex) {
  const value = /^#[0-9a-f]{6}$/i.test(hex) ? parseInt(hex.slice(1), 16) : 0xffffff;
  const mix = (/** @type {number} */ channel) => Math.round(channel + (255 - channel) * 0.66).toString(16).padStart(2, "0");
  return `#${mix((value >> 16) & 255)}${mix((value >> 8) & 255)}${mix(value & 255)}`;
}

// The core's motions: none and the style's own.
/** @type {Record<string, Omit<PathMotion, "label">>} */
const CORE_MOTIONS = {
  none: { scope: "any", order: 10 },
  own: { scope: "own", order: 20 },
};

for (const [group, id] of Object.entries(MOTION_GROUPS)) {
  registries.groups.register(id, { label: `path.motionGroup.${group}`, order: (Object.keys(MOTION_GROUPS).indexOf(group) + 1) * 10 }, CORE_OWNER);
}
for (const [id, def] of Object.entries(CORE_MOTIONS)) {
  pathMotionRegistry().register(id, { label: `path.motion.${id}`, ...def }, CORE_OWNER);
}
