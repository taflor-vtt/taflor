// @ts-check
import { kinds } from "@taflor/api";

/** @typedef {import("../../static/table/js/types.js").ObjectData} ObjectData */
/** @typedef {import("../../static/table/js/types.js").ObjectPatch} ObjectPatch */

/** The keys of a path's data (`protocol.PATH_DATA_KEYS`) and the plugins' `ext`. */
const DATA_KEYS = ["nodes", "closed", "style", "color", "width", "spacing", "opacity", "start", "end", "label", "label_side", "motion", "motion_speed", "ext"];
const NODE_KEYS = ["x", "y", "in", "out", "type"];
/** `protocol.PATH_DEFAULTS`: color, width and spacing default to the style's on the client. */
const DEFAULTS = { closed: false, style: "paths:solid", opacity: 1, start: "none", end: "none", label: "", label_side: "above", motion: "none", motion_speed: 1 };
/** `protocol.PATH_RANGES`. */
const RANGES = { width: [1, 80], spacing: [0.25, 4], opacity: [0.1, 1], motion_speed: [0.25, 4] };
/** `protocol.MAX_COORDINATE`. */
const MAX_COORDINATE = 1_000_000;

/** A refusal of the data, with the server's message. */
class Invalid extends Error {}

/** @param {number} value */
const round2 = (value) => Math.round(value * 100) / 100;

/** @param {string} field @param {unknown} value */
function number(field, value) {
  if (typeof value !== "number" || !Number.isFinite(value) || Math.abs(value) > MAX_COORDINATE) throw new Invalid(`${field} must be a number`);
  return value;
}

/** @param {string} field @param {unknown} value @param {readonly string[]} choices */
function choice(field, value, choices) {
  if (typeof value !== "string" || !choices.includes(value)) throw new Invalid(`unknown ${field}`);
  return value;
}

/**
 * Like `protocol.path_nodes`: 2..200 nodes, numbers rounded to 2 decimals, missing handles null.
 * @param {unknown} nodes
 */
function nodesOf(nodes) {
  const { minNodes, maxNodes } = kinds.path.limits;
  if (!Array.isArray(nodes)) throw new Invalid("nodes must be a list");
  if (nodes.length < minNodes || nodes.length > maxNodes) throw new Invalid(`a path has ${minNodes} to ${maxNodes} nodes`);
  return nodes.map((node) => {
    if (!node || typeof node !== "object" || Array.isArray(node) || Object.keys(node).some((key) => !NODE_KEYS.includes(key))) throw new Invalid("invalid path node");
    /** @type {Record<string, any>} */
    const point = { x: round2(number("x", node.x)), y: round2(number("y", node.y)) };
    for (const side of ["in", "out"]) {
      const handle = node[side] ?? null;
      if (handle !== null && (!Array.isArray(handle) || handle.length !== 2)) throw new Invalid("invalid path node");
      point[side] = handle && handle.map((/** @type {unknown} */ value) => round2(number(side, value)));
    }
    point.type = choice("type", "type" in node ? node.type : "corner", ["smooth", "corner"]);
    return point;
  });
}

/**
 * A path's whole data after `patch`, checked and completed like `protocol.path_data`; the styles,
 * motions and markers are the registered ones (the server's are the bundled plugins').
 * @param {Record<string, any> | null} current
 * @param {unknown} patch
 * @returns {Record<string, any>}
 */
export function pathData(current, patch) {
  if (!patch || typeof patch !== "object" || Array.isArray(patch)) throw new Invalid("data must be an object");
  const unknown = Object.keys(patch).filter((key) => !DATA_KEYS.includes(key)).sort();
  if (unknown.length) throw new Invalid(`unknown path data ${unknown.join(", ")}`);
  /** @type {Record<string, any>} */
  const data = { ...DEFAULTS, ...(current ?? {}), ...patch };
  if (!("nodes" in data)) throw new Invalid("a path needs nodes");
  data.nodes = nodesOf(data.nodes);
  if ("closed" in data && typeof data.closed !== "boolean") throw new Invalid("closed must be true or false");
  const markers = kinds.path.markerIds();
  data.motion = choice("motion", data.motion, kinds.path.motionIds());
  data.style = choice("style", data.style, kinds.path.styleIds());
  data.start = choice("start", data.start, markers);
  data.end = choice("end", data.end, markers);
  data.label_side = choice("label_side", data.label_side, ["above", "below"]);
  if ("color" in data && !(typeof data.color === "string" && /^#[0-9a-fA-F]{6}$/.test(data.color))) throw new Invalid("color must be a colour like #1a2b3c");
  for (const [field, [low, high]] of Object.entries(RANGES)) {
    if (!(field in data)) continue;
    const value = data[field];
    if (typeof value !== "number") throw new Invalid(`${field} must be a number`);
    if (!Number.isFinite(value) || value < low || value > high) throw new Invalid(`${field} is out of range`);
  }
  if (typeof data.label !== "string") throw new Invalid("label must be text");
  data.label = data.label.slice(0, kinds.path.limits.maxLabel);
  return data;
}

/**
 * The server's message for `data`, or null when it holds.
 * @param {Record<string, any> | null} current
 * @param {unknown} patch
 */
function refusalOf(current, patch) {
  try {
    pathData(current, patch);
    return null;
  } catch (error) {
    if (error instanceof Invalid) return error.message;
    throw error;
  }
}

/**
 * How `OfflineSync` (dev harness, sandbox, demo) checks and completes a path's data like the
 * server (`protocol.path_data`, §7.7 `KindOffline`).
 * @type {import("../../static/table/js/objects/kind.js").KindOffline}
 */
export const offline = {
  create(props) {
    const message = refusalOf(null, props.data ?? {});
    if (message) return { refused: { message, code: "payload.invalid" } };
    return { ...props, data: pathData(null, props.data ?? {}) };
  },
  refuse(object, patch) {
    return patch.data === undefined ? null : refusalOf(object.data, patch.data);
  },
  update(object, patch) {
    if (patch.data !== undefined) object.data = pathData(null, object.data);
  },
};
