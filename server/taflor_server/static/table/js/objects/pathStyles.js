// @ts-check

/**
 * The styles a `path` object can be drawn in: the defs of the `pathStyles` registry. `PathObject`
 * looks the style up by `data.style` and calls its `render(ctx)` whenever the path's data or size
 * changes, never per camera frame.
 *
 * The styles come with plugins: the bundled `paths` plugin (`plugins/paths/styles.js`) and
 * sea-pack (its sea styles, in its own group). The server's list is `path_styles.PATH_STYLES`
 * (the bundled plugins' ids); labels are `path.style.<name>`.
 */

import { appendSvg } from "../svg.js";
import { CORE_OWNER, registries } from "../plugins/registry.js";

/** @typedef {import("./pathData.js").PathData} PathData */
/** @typedef {import("./pathGeometry.js").PathSampler} PathSampler */

/**
 * @typedef {Object} PathRenderContext
 * @property {SVGGElement} group  draw into this group (box-local px, 1 px = 1 world px)
 * @property {string} d  the curve as SVG path data
 * @property {PathSampler} sampler  `length`, `pointAt(len)`, `tangentAt(len)` by arc length
 * @property {PathData} data  complete, with the style's defaults filled in
 * @property {() => number} random  deterministic in [0, 1), seeded with the object id
 * @property {number} scale  settled camera scale at render time
 * @property {string} id  unique per render, a prefix for ids in `<defs>`
 * @property {{id: string, stamps: boolean} | null} [motion]  the motion this render plays
 *   (`pathMotions.activeMotion`); none when missing
 * @property {HTMLElement} [html]  an HTML layer over `group` in the same px, for parts whose
 *   motion must run on the compositor (`pathMotions.extras`); without it they go into `group`
 */

/** @typedef {string} PathStyleGroup  a `groups` id, `path-<group>` (`PATH_STYLE_GROUPS`) */

/**
 * @typedef {Object} PathStyle
 * @property {string} label  i18n key
 * @property {PathStyleGroup} group
 * @property {number} [order]  its place in the picker
 * @property {{color: string, width: number, spacing: number}} defaults
 * @property {boolean} animatable  has its own motion, so the motion "own" fits it
 * @property {boolean} [stamped]  drawn as stamps, so per-stamp motions (step by step, wave, …)
 *   fit it
 * @property {boolean} [spaced]  false when `data.spacing` changes nothing (the bar hides it)
 * @property {(ctx: PathRenderContext) => void} render
 */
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


/** The style picker's groups, in order (`groups` registry, labels `path.group.<group>`). */
export const PATH_STYLE_GROUPS = Object.freeze(
  ["lines", "tracks", "nature", "magic", "directional", "map"].map((group) => `path-${group}`),
);

/** The style an unknown id draws as (R-2), when it is registered. */
const FALLBACK = "paths:solid";

/**
 * What an unknown id draws as without the paths plugin (safe mode, a plugin that failed): a
 * plain line like its solid. Not registered, so no menu offers it.
 * @type {PathStyle}
 */
const PLAIN = Object.freeze({
  label: "path.style.solid",
  group: "path-lines",
  defaults: Object.freeze({ color: "#e8b04a", width: 6, spacing: 1 }),
  animatable: false,
  spaced: false,
  render(/** @type {PathRenderContext} */ ctx) {
    strokeCurve(ctx);
  },
});

/** @returns {import("../plugins/registry.js").Registry<PathStyle>} */
export function pathStyleRegistry() {
  return /** @type {any} */ (registries.registry("pathStyles"));
}

/**
 * The registered styles in picker order (`order`, then registration).
 * @returns {string[]}
 */
export function pathStyleIds() {
  return pathStyleRegistry()
    .list()
    .map((entry, index) => ({ id: entry.id, order: entry.def.order ?? Infinity, index }))
    .sort((a, b) => a.order - b.order || a.index - b.index)
    .map((entry) => entry.id);
}

/**
 * The style for an id; unknown ids (a style from a newer client, a plugin that is off) draw as
 * solid, or as a plain line like it without the plugin.
 * @param {string} id
 * @returns {PathStyle}
 */
export function pathStyle(id) {
  const styles = pathStyleRegistry();
  return styles.get(id) ?? styles.get(FALLBACK) ?? PLAIN;
}

PATH_STYLE_GROUPS.forEach((id, index) => {
  registries.groups.register(id, { label: `path.group.${id.slice("path-".length)}`, order: (index + 1) * 10 }, CORE_OWNER);
});
