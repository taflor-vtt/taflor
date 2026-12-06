// @ts-check
import { distance, round2 } from "../math.js";

/**
 * Geometry of a path object: a chain of cubic Bézier segments through `nodes`, all in the
 * object's box-local px (origin top left of the unrotated box). A node's `in`/`out` handles are
 * offsets from the node; a missing handle makes that end of the segment straight.
 */

/** @typedef {import("./pathData.js").PathNode} PathNode */
/** @typedef {{x: number, y: number}} Point */
/** @typedef {[Point, Point, Point, Point]} Cubic  start, first control, second control, end */

/**
 * The curve's segments; a closed path has one more, from the last node back to the first.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @returns {Cubic[]}
 */
export function segments(nodes, closed) {
  /** @type {Cubic[]} */
  const result = [];
  const count = closed && nodes.length > 2 ? nodes.length : nodes.length - 1;
  for (let i = 0; i < count; i++) {
    const a = nodes[i];
    const b = nodes[(i + 1) % nodes.length];
    result.push([
      { x: a.x, y: a.y },
      a.out ? { x: a.x + a.out[0], y: a.y + a.out[1] } : { x: a.x, y: a.y },
      b.in ? { x: b.x + b.in[0], y: b.y + b.in[1] } : { x: b.x, y: b.y },
      { x: b.x, y: b.y },
    ]);
  }
  return result;
}

/**
 * The SVG path data of the curve.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 */
export function pathD(nodes, closed) {
  if (!nodes.length) return "";
  const parts = [`M${round2(nodes[0].x)} ${round2(nodes[0].y)}`];
  for (const [, c1, c2, end] of segments(nodes, closed)) {
    parts.push(`C${round2(c1.x)} ${round2(c1.y)} ${round2(c2.x)} ${round2(c2.y)} ${round2(end.x)} ${round2(end.y)}`);
  }
  if (closed && nodes.length > 2) parts.push("Z");
  return parts.join("");
}

/**
 * @param {Cubic} cubic
 * @param {number} t  0…1
 * @returns {Point}
 */
export function cubicPoint([p0, p1, p2, p3], t) {
  const u = 1 - t;
  const a = u * u * u;
  const b = 3 * u * u * t;
  const c = 3 * u * t * t;
  const d = t * t * t;
  return { x: a * p0.x + b * p1.x + c * p2.x + d * p3.x, y: a * p0.y + b * p1.y + c * p2.y + d * p3.y };
}

/**
 * Samples the curve by arc length, for stamps, labels and markers. The curve is flattened
 * into short chords; `pointAt`/`tangentAt` interpolate along them.
 */
export class PathSampler {
  /**
   * @param {PathNode[]} nodes
   * @param {boolean} closed
   */
  constructor(nodes, closed) {
    /** @type {Point[]} */
    this.points = [];
    /** Cumulative length at each point. */
    /** @type {number[]} */
    this.lengths = [];
    let total = 0;
    for (const cubic of segments(nodes, closed)) {
      const [p0, p1, p2, p3] = cubic;
      const rough = distance(p0, p1) + distance(p1, p2) + distance(p2, p3);
      const steps = Math.max(4, Math.min(256, Math.ceil(rough / 4)));
      for (let i = this.points.length ? 1 : 0; i <= steps; i++) {
        const point = cubicPoint(cubic, i / steps);
        if (this.points.length) total += distance(this.points[this.points.length - 1], point);
        this.points.push(point);
        this.lengths.push(total);
      }
    }
    if (!this.points.length && nodes.length) {
      this.points.push({ x: nodes[0].x, y: nodes[0].y });
      this.lengths.push(0);
    }
    /** Total arc length in box-local px. */
    this.length = total;
  }

  /**
   * Index of the chord that contains `length`.
   * @param {number} length
   */
  _chord(length) {
    const lengths = this.lengths;
    let low = 0;
    let high = lengths.length - 1;
    while (high - low > 1) {
      const mid = (low + high) >> 1;
      if (lengths[mid] <= length) low = mid;
      else high = mid;
    }
    return low;
  }

  /**
   * The point at arc length `length` (clamped to the curve).
   * @param {number} length
   * @returns {Point}
   */
  pointAt(length) {
    const points = this.points;
    if (points.length < 2) return points[0] || { x: 0, y: 0 };
    const at = Math.min(this.length, Math.max(0, length));
    const i = this._chord(at);
    const span = this.lengths[i + 1] - this.lengths[i] || 1;
    const t = (at - this.lengths[i]) / span;
    return { x: points[i].x + (points[i + 1].x - points[i].x) * t, y: points[i].y + (points[i + 1].y - points[i].y) * t };
  }

  /**
   * The unit direction of travel at arc length `length`.
   * @param {number} length
   * @returns {Point}
   */
  tangentAt(length) {
    const points = this.points;
    if (points.length < 2) return { x: 1, y: 0 };
    const at = Math.min(this.length, Math.max(0, length));
    let i = this._chord(at);
    // Skip zero-length chords (coincident points) to find a direction.
    let a = points[i];
    let b = points[Math.min(i + 1, points.length - 1)];
    while (distance(a, b) < 1e-9 && i + 2 < points.length) {
      i++;
      b = points[i + 1];
    }
    while (distance(a, b) < 1e-9 && i > 0) {
      i--;
      a = points[i];
    }
    const length2 = distance(a, b) || 1;
    return { x: (b.x - a.x) / length2, y: (b.y - a.y) / length2 };
  }
}

/**
 * The tight bounding box of the curve (not of its handles), in box-local px.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @returns {{x: number, y: number, width: number, height: number}}
 */
function curveBounds(nodes, closed) {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  const take = (/** @type {Point} */ p) => {
    minX = Math.min(minX, p.x);
    minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x);
    maxY = Math.max(maxY, p.y);
  };
  nodes.forEach(take);
  for (const cubic of segments(nodes, closed)) {
    for (const axis of /** @type {const} */ (["x", "y"])) {
      for (const t of extrema(cubic[0][axis], cubic[1][axis], cubic[2][axis], cubic[3][axis])) take(cubicPoint(cubic, t));
    }
  }
  if (!Number.isFinite(minX)) return { x: 0, y: 0, width: 0, height: 0 };
  return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
}

/**
 * Parameters in (0, 1) where one coordinate of a cubic has a turning point.
 * @param {number} p0
 * @param {number} p1
 * @param {number} p2
 * @param {number} p3
 * @returns {number[]}
 */
function extrema(p0, p1, p2, p3) {
  // Derivative / 3: a t² + b t + c
  const a = -p0 + 3 * p1 - 3 * p2 + p3;
  const b = 2 * (p0 - 2 * p1 + p2);
  const c = p1 - p0;
  /** @type {number[]} */
  const roots = [];
  if (Math.abs(a) < 1e-12) {
    if (Math.abs(b) > 1e-12) roots.push(-c / b);
  } else {
    const disc = b * b - 4 * a * c;
    if (disc >= 0) {
      const sqrt = Math.sqrt(disc);
      roots.push((-b + sqrt) / (2 * a), (-b - sqrt) / (2 * a));
    }
  }
  return roots.filter((t) => t > 0 && t < 1);
}

/** Smallest box side: a straight horizontal or vertical path still has a box. */
const MIN_BOX_SIDE = 1;

/**
 * Re-fit an object box to its nodes: the box becomes the curve's bounding box and the nodes are
 * rebased into it, without moving the curve on the table (rotation included).
 * @param {{x: number, y: number, width: number, height: number, rotation: number}} box
 * @param {PathNode[]} nodes  in the old box's local px
 * @param {boolean} closed
 * @returns {{box: {x: number, y: number, width: number, height: number}, nodes: PathNode[]}}
 */
export function fitBox(box, nodes, closed) {
  const bounds = curveBounds(nodes, closed);
  const width = Math.max(MIN_BOX_SIDE, bounds.width);
  const height = Math.max(MIN_BOX_SIDE, bounds.height);
  // Centre the curve in a box that had to be widened to the minimum side.
  const offsetX = bounds.x - (width - bounds.width) / 2;
  const offsetY = bounds.y - (height - bounds.height) / 2;
  // The new centre in the old local frame, turned by the rotation into world space.
  const angle = ((box.rotation || 0) * Math.PI) / 180;
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  const dx = offsetX + width / 2 - box.width / 2;
  const dy = offsetY + height / 2 - box.height / 2;
  const centreX = box.x + box.width / 2 + dx * cos - dy * sin;
  const centreY = box.y + box.height / 2 + dx * sin + dy * cos;
  return {
    box: { x: centreX - width / 2, y: centreY - height / 2, width, height },
    nodes: nodes.map((node) => ({ ...cloneNode(node), x: node.x - offsetX, y: node.y - offsetY })),
  };
}

/**
 * Scale nodes and handles, as when the box is resized.
 * @param {PathNode[]} nodes
 * @param {number} sx
 * @param {number} sy
 * @returns {PathNode[]}
 */
export function scaleNodes(nodes, sx, sy) {
  return nodes.map((node) => ({
    x: node.x * sx,
    y: node.y * sy,
    in: node.in ? [node.in[0] * sx, node.in[1] * sy] : null,
    out: node.out ? [node.out[0] * sx, node.out[1] * sy] : null,
    type: node.type,
  }));
}

/**
 * Nodes rounded to 2 decimals, as the server stores them.
 * @param {PathNode[]} nodes
 * @returns {PathNode[]}
 */
export function roundNodes(nodes) {
  return nodes.map((node) => ({
    x: round2(node.x),
    y: round2(node.y),
    in: node.in ? [round2(node.in[0]), round2(node.in[1])] : null,
    out: node.out ? [round2(node.out[0]), round2(node.out[1])] : null,
    type: node.type,
  }));
}

/**
 * @param {PathNode} node
 * @returns {PathNode}
 */
export function cloneNode(node) {
  return {
    x: node.x,
    y: node.y,
    in: node.in ? [node.in[0], node.in[1]] : null,
    out: node.out ? [node.out[0], node.out[1]] : null,
    type: node.type,
  };
}

/**
 * Arc-length sampler of the curve (see `PathSampler`).
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 */
export function createSampler(nodes, closed) {
  return new PathSampler(nodes, closed);
}

/**
 * Arc lengths for stamps every `step` px along a curve of `length`, starting at `start`. The
 * step is widened so that there are at most `max` stamps.
 * @param {number} length
 * @param {number} step
 * @param {{max?: number, start?: number}} [options]
 * @returns {number[]}
 */
export function stampOffsets(length, step, { max = 600, start } = {}) {
  if (!(length > 0) || !(step > 0)) return [];
  const spacing = Math.max(step, length / max);
  /** @type {number[]} */
  const offsets = [];
  for (let at = start ?? spacing / 2; at <= length && offsets.length < max; at += spacing) offsets.push(at);
  return offsets;
}
