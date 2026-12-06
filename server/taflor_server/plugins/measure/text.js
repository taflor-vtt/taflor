// @ts-check
/**
 * The plugin's labels and a rounding helper. A bundled base plugin speaks with the core's labels
 * (OD-22: `measure.*`, `menu.delete`); `setT` hands over `ctx.plugin.t` when the plugin starts.
 */

/** @type {(key: string, vars?: Record<string, unknown>) => string} */
let translate = (key) => key;

/** @param {(key: string, vars?: Record<string, unknown>) => string} fn */
export function setT(fn) {
  translate = fn;
}

/**
 * @param {string} key
 * @param {Record<string, unknown>} [vars]
 */
export function t(key, vars) {
  return translate(key, vars);
}

/**
 * Rounded to 2 decimals, as the server keeps coordinates (the core's `math.round2`).
 * @param {number} value
 */
export function round2(value) {
  return Math.round(value * 100) / 100;
}
