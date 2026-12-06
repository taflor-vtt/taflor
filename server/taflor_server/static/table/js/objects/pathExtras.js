// @ts-check
import { CORE_OWNER, registries } from "../plugins/registry.js";
import { appendSvg } from "../svg.js";
import { pathD } from "./pathGeometry.js";

/**
 * What `PathObject` draws on top of a path's style: the start and end markers and the label
 * along the curve (`renderPathExtras`). The markers are the defs of the `pathMarkers` registry:
 * they come with the bundled `paths` plugin and sea-pack, the core has `none`. The
 * server's list is `path_styles.PATH_MARKERS`; labels are `path.marker.<id>`.
 */

/** @typedef {import("./pathStyles.js").PathRenderContext} PathRenderContext */
/** @typedef {import("./pathData.js").PathNode} PathNode */
/** @typedef {{x: number, y: number}} Point */

/**
 * @typedef {Object} PathMarker
 * @property {string} label  i18n key
 * @property {number} [order]  its place in the menu
 * @property {((ctx: PathRenderContext, at: Point, direction: Point) => void) | null} render
 *   draws the marker at `at`, pointing along `direction` (a unit vector away from the curve)
 */

/**
 * @param {string | null | undefined} id
 * @returns {PathMarker | undefined}
 */
function registered(id) {
  return typeof id === "string" ? /** @type {PathMarker | undefined} */ (registries.registry("pathMarkers").get(id)) : undefined;
}

/**
 * The registered end markers in menu order (`order`, then registration).
 * @returns {string[]}
 */
export function pathMarkerIds() {
  return registries
    .registry("pathMarkers")
    .list()
    .map((entry, index) => ({ id: entry.id, order: entry.def.order ?? Infinity, index }))
    .sort((a, b) => a.order - b.order || a.index - b.index)
    .map((entry) => entry.id);
}

/**
 * The marker for an id; unknown ids draw nothing (R-2: `none`).
 * @param {string} id
 * @returns {PathMarker}
 */
export function pathMarker(id) {
  return registered(id) ?? registered("none") ?? NONE;
}

/** @type {PathMarker} */
const NONE = { label: "path.marker.none", render: null };

// The core's marker: none. The others come with plugins (`paths`, sea-pack).
registries.registry("pathMarkers").register("none", { ...NONE, order: 10 }, CORE_OWNER);

/**
 * Draw the markers and the label of a path.
 * @param {PathRenderContext} ctx
 */
export function renderPathExtras(ctx) {
  const { sampler, data } = ctx;
  if (sampler.length > 0) {
    const start = pathMarker(data.start).render;
    if (start) {
      const tangent = sampler.tangentAt(0);
      start(ctx, sampler.pointAt(0), { x: -tangent.x, y: -tangent.y });
    }
    const end = pathMarker(data.end).render;
    if (end) end(ctx, sampler.pointAt(sampler.length), sampler.tangentAt(sampler.length));
  }
  if (data.label && sampler.length > 0) renderLabel(ctx);
}

/**
 * The label along the curve, centred on it and kept upright: when the curve runs from right to
 * left under the label, the text follows the reversed curve instead of standing on its head.
 * @param {PathRenderContext} ctx
 */
function renderLabel(ctx) {
  const { sampler, data } = ctx;
  const middle = sampler.tangentAt(sampler.length / 2);
  const reversed = middle.x < 0;
  const defs = appendSvg(ctx.group, "defs");
  const id = `${ctx.id}-label`;
  appendSvg(defs, "path", { id, d: reversed ? pathD(reversedNodes(data.nodes), data.closed) : ctx.d });
  const size = Math.max(14, data.width * 2);
  // Clear of decorations that spread beside the curve (prints, leaves): about two widths.
  const clearance = data.width * 2 + size * 0.3;
  const text = appendSvg(ctx.group, "text", {
    class: "table-path__label",
    "font-size": size,
    dy: data.label_side === "below" ? clearance + size * 0.7 : -clearance,
  });
  const textPath = appendSvg(text, "textPath", { href: `#${id}`, startOffset: "50%", "text-anchor": "middle" });
  textPath.textContent = data.label;
}

/**
 * The same nodes in the opposite direction, handles swapped.
 * @param {PathNode[]} nodes
 * @returns {PathNode[]}
 */
function reversedNodes(nodes) {
  return nodes
    .slice()
    .reverse()
    .map((node) => ({ ...node, in: node.out, out: node.in }));
}
