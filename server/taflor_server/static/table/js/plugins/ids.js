// @ts-check
/**
 * The ids of registry entries (SPEC §3.6, §7.11, N1). An entry a plugin owns is stored as
 * `<plugin>:<name>`, object kinds included. A bare name always belongs to the core: its own
 * entries (`classic`, `ripple`, `arrow`, `label`, the core kinds) and the reserved values
 * (`none`, `own`, `image`).
 */

/** Between a plugin's id and its short name. */
export const ID_SEPARATOR = ":";

/**
 * The id of the plugin `plugin`'s entry `short`.
 * @param {string} plugin
 * @param {string} short
 */
export function entryId(plugin, short) {
  return `${plugin}${ID_SEPARATOR}${short}`;
}

/**
 * The short name of an id: what follows the plugin's id, or a core id as it is.
 * @param {string} id
 */
export function shortName(id) {
  const at = id.indexOf(ID_SEPARATOR);
  return at < 0 ? id : id.slice(at + 1);
}

/**
 * The plugin that owns the id, or null for a core id.
 * @param {string} id
 */
export function ownerOf(id) {
  const at = id.indexOf(ID_SEPARATOR);
  return at < 0 ? null : id.slice(0, at);
}

/**
 * The id as the core writes it into a class or a data attribute (D6): `:` becomes `--`, so a
 * selector names it without escapes (`.table-ping--pings--anchor`,
 * `[data-frame="token-frames--crystal"]`). A core id stays as it is.
 * @param {string} id
 */
export function cssId(id) {
  return id.replaceAll(ID_SEPARATOR, "--");
}
