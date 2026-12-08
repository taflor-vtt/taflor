// @ts-check
/**
 * The plugin's labels: `ctx.plugin.t` once `activate` ran (a bundled plugin's fall back to the
 * core's, OD-22), the keys themselves before.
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

/**
 * The label `key`, or `fallback` where there is none.
 * @param {string} key
 * @param {string} fallback
 */
export function tOr(key, fallback) {
  const text = t(key);
  return text === key ? fallback : text;
}

/** @type {Record<string, {label(id: string, fallback?: string): string}> | null} */
let registries = null;

/**
 * The text of a registry entry's label as pickers show it: read in its owner's labels, else the
 * core's, else as it is (`ctx.registry.<name>.label`), so an installed plugin's keys show its own
 * texts; before `activate`, the label key through `t`.
 * @param {string} name  the registry
 * @param {string} id
 * @param {string} [fallback]  a core label key for an entry without a label
 */
export function registryLabel(name, id, fallback) {
  const registry = registries?.[name];
  return registry ? registry.label(id, fallback) : t(fallback ?? id);
}

/**
 * @param {(key: string, vars?: Record<string, unknown>) => string} labels  `ctx.plugin.t`
 * @param {any} [registry]  `ctx.registry`, for `registryLabel`
 */
export function useLabels(labels, registry) {
  translate = labels;
  registries = registry ?? null;
}
