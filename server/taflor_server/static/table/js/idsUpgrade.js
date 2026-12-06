// @ts-check
/**
 * The one conversion of browser-local data to the ids of N1 (`<plugin>:<name>`, D3): what this
 * browser kept from before (the remembered looks, the old device trail) names entries by their
 * bare or sea id. The server's data is migrated (`0003_plugin_ids`), localStorage can't be, so
 * the client maps it once through the same frozen table (`idsUpgrade.json`, generated from that
 * migration and held equal to it by its test). Goes in 0.7.0.
 */

/**
 * Per registry: an old id and the id it is now. Core values and ids that are already prefixed
 * aren't in it.
 * @typedef {Record<string, Record<string, string>>} IdsUpgrade
 */

/** @type {Promise<IdsUpgrade> | null} */
let loaded = null;

/**
 * The frozen table, fetched once per page and only when old data needs it.
 * @returns {Promise<IdsUpgrade>}
 */
export function loadIdsUpgrade() {
  loaded ??= fetch(new URL("./idsUpgrade.json", import.meta.url)).then((response) => {
    if (!response.ok) throw new Error(`idsUpgrade.json: ${response.status}`);
    return response.json();
  });
  return loaded;
}

/**
 * The id `value` of `registry` is now: the table's, or `value` as it is (a core value, a
 * prefixed id, an unknown one).
 * @template T
 * @param {IdsUpgrade} table
 * @param {string} registry
 * @param {T} value
 * @returns {T | string}
 */
export function upgradeId(table, registry, value) {
  const column = table[registry];
  return typeof value === "string" && column && Object.hasOwn(column, value) ? column[value] : value;
}
