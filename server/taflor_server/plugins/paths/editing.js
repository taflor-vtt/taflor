// @ts-check
/**
 * Editing a path's nodes (the pen tool and edit mode, `PathTool`): the nearest point of the curve,
 * a node inserted there, automatic handles, a whole path smooth or cornered. The curve itself
 * (its segments, a point on one) is the core's (`kinds.path`), which draws and fits paths too.
 */
import { kinds } from "@taflor/api";
import { round2 } from "./math.js";

const { cloneNode, cubicPoint, segments } = kinds.path;

/** @typedef {import("../../static/table/js/objects/pathData.js").PathNode} PathNode */
/** @typedef {{x: number, y: number}} Point */
/** @typedef {[Point, Point, Point, Point]} Cubic  start, first control, second control, end */

/** @param {Point} a @param {Point} b */
const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

/**
 * Split a cubic at `t` (de Casteljau): both halves trace exactly the original curve.
 * @param {Cubic} cubic
 * @param {number} t
 * @returns {[Cubic, Cubic]}
 */
function splitCubic([p0, p1, p2, p3], t) {
  const lerp = (/** @type {Point} */ a, /** @type {Point} */ b) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
  const a = lerp(p0, p1);
  const b = lerp(p1, p2);
  const c = lerp(p2, p3);
  const d = lerp(a, b);
  const e = lerp(b, c);
  const m = lerp(d, e);
  return [
    [p0, a, d, m],
    [m, e, c, p3],
  ];
}

/**
 * The point of the curve nearest to `point`: its segment, `t` on it and the distance.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @param {Point} point
 * @returns {{segment: number, t: number, distance: number} | null}
 */
export function nearestOnPath(nodes, closed, point) {
  /** @type {{segment: number, t: number, distance: number} | null} */
  let best = null;
  segments(nodes, closed).forEach((cubic, segment) => {
    // Coarse scan, then refine around the best sample.
    const steps = 64;
    let bestT = 0;
    let bestD = Infinity;
    for (let i = 0; i <= steps; i++) {
      const d = distance(cubicPoint(cubic, i / steps), point);
      if (d < bestD) {
        bestD = d;
        bestT = i / steps;
      }
    }
    let step = 1 / steps;
    for (let round = 0; round < 12; round++) {
      step /= 2;
      for (const t of [bestT - step, bestT + step]) {
        if (t < 0 || t > 1) continue;
        const d = distance(cubicPoint(cubic, t), point);
        if (d < bestD) {
          bestD = d;
          bestT = t;
        }
      }
    }
    if (!best || bestD < best.distance) best = { segment, t: bestT, distance: bestD };
  });
  return best;
}

/**
 * Insert a node at `t` on segment `segment`, keeping the curve's shape (de Casteljau split).
 * The new node is smooth; the neighbours' facing handles are shortened to match.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @param {number} segment
 * @param {number} t
 * @returns {{nodes: PathNode[], index: number}}  the new nodes and the inserted node's index
 */
export function insertNode(nodes, closed, segment, t) {
  const cubic = segments(nodes, closed)[segment];
  const [[p0, a, d, m], [, e, c, p3]] = splitCubic(cubic, t);
  const result = nodes.map(cloneNode);
  const before = result[segment];
  const afterIndex = (segment + 1) % nodes.length;
  const after = result[afterIndex];
  if (before.out) before.out = [a.x - p0.x, a.y - p0.y];
  if (after.in) after.in = [c.x - p3.x, c.y - p3.y];
  const straight = !before.out && !after.in;
  /** @type {PathNode} */
  const node = {
    x: m.x,
    y: m.y,
    in: straight ? null : [d.x - m.x, d.y - m.y],
    out: straight ? null : [e.x - m.x, e.y - m.y],
    type: straight ? "corner" : "smooth",
  };
  result.splice(segment + 1, 0, node);
  return { nodes: result, index: segment + 1 };
}

/**
 * Automatic handles of a smooth node, Catmull-Rom style: along the line from its previous to
 * its next neighbour, each a third of the way to that neighbour. An end node of an open path
 * has one handle, pointing at its only neighbour.
 * @param {PathNode[]} nodes
 * @param {number} index
 * @param {boolean} closed
 * @returns {{in: [number, number] | null, out: [number, number] | null}}
 */
export function autoHandles(nodes, index, closed) {
  const count = nodes.length;
  const node = nodes[index];
  const prev = index > 0 ? nodes[index - 1] : closed && count > 2 ? nodes[count - 1] : null;
  const next = index < count - 1 ? nodes[index + 1] : closed && count > 2 ? nodes[0] : null;
  const from = prev || node;
  const to = next || node;
  let dx = to.x - from.x;
  let dy = to.y - from.y;
  const length = Math.hypot(dx, dy) || 1;
  dx /= length;
  dy /= length;
  const reach = (/** @type {PathNode | null} */ other) => (other ? Math.hypot(other.x - node.x, other.y - node.y) / 3 : 0);
  const back = reach(prev);
  const ahead = reach(next);
  return {
    in: back ? [round2(-dx * back), round2(-dy * back)] : null,
    out: ahead ? [round2(dx * ahead), round2(dy * ahead)] : null,
  };
}

/**
 * Every node smooth with automatic handles (`autoHandles`).
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @returns {PathNode[]}
 */
export function smoothAll(nodes, closed) {
  return nodes.map((node, index) => ({ ...cloneNode(node), ...autoHandles(nodes, index, closed), type: "smooth" }));
}

/**
 * Every node a corner without handles: straight segments.
 * @param {PathNode[]} nodes
 * @returns {PathNode[]}
 */
export function cornerAll(nodes) {
  return nodes.map((node) => ({ x: node.x, y: node.y, in: null, out: null, type: "corner" }));
}
