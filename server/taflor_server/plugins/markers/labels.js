// @ts-check
/**
 * The plugin's labels: `ctx.plugin.t` once `activate` ran (a bundled plugin's fall back to the
 * core's, OD-22: `marker.*`, `menu.delete`), the keys themselves before.
 */

/** @type {(key: string, vars?: Record<string, unknown>) => string} */
let translate = (key) => key;

/**
 * @param {string} key
 * @param {Record<string, unknown>} [vars]
 */
export function t(key, vars) {
  return translate(key, vars);
}

/** @param {(key: string, vars?: Record<string, unknown>) => string} labels  `ctx.plugin.t` */
export function useLabels(labels) {
  translate = labels;
}
