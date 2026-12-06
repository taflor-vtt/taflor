// @ts-check
/** Small number helpers, as the core's `math.js` has them (not part of `@taflor/api`). */

/** @param {number} value @param {number} min @param {number} max */
export function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/** @param {number} value */
export function round2(value) {
  return Math.round(value * 100) / 100;
}

/** @param {number} value @param {number} digits */
export function roundTo(value, digits) {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}
