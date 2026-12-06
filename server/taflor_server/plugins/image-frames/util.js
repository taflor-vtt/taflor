// @ts-check
/**
 * Small helpers of the core's `math.js`, `svg.js` and `ui.js`, copied: a plugin imports nothing
 * of the core but `@taflor/api`.
 */

export const SVG_NS = "http://www.w3.org/2000/svg";

/** @param {number} value */
export function round2(value) {
  return Math.round(value * 100) / 100;
}

/**
 * The FNV-1a hash of a text, 32 bits.
 * @param {string} text
 */
export function fnv1a(text) {
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 0x01000193);
  return hash >>> 0;
}

/**
 * The mulberry32 generator.
 * @param {number} seed  its 32 low bits count
 * @returns {() => number}  values in [0, 1)
 */
export function mulberry32(seed) {
  let state = seed | 0;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), state | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * An SVG element with attributes and children.
 * @param {string} tag
 * @param {Record<string, string | number>} [attributes]
 * @param {(Element | null | false)[]} [children]
 * @returns {SVGElement}
 */
export function svgElement(tag, attributes = {}, children = []) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
  for (const child of children) if (child) element.append(child);
  return element;
}

/** @param {string} className */
export function div(className) {
  const node = document.createElement("div");
  node.className = className;
  return node;
}
