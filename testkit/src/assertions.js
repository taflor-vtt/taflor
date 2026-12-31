// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
import { declaredNames, persistedId, REGISTRY_NAMES } from "./client.js";

/**
 * A manifest, or what the loader knows of the plugin: `bundled` for a bundled base plugin (its
 * ids are `<plugin>:<name>` like every plugin's, N1); `performance` the manifest's list or its
 * keys.
 * @typedef {Omit<import("../../server/taflor_server/static/table/js/plugins/registry.js").PluginInfo, "performance">
 *   & {performance?: ({key: string} | string)[]}} PluginInfo
 */

/** @typedef {import("./client.js").Registries} Registries */

/**
 * What `persistedId` reads of a plugin.
 * @param {PluginInfo} plugin
 */
const idOf = (plugin) => ({ id: plugin.id, bundled: plugin.bundled });

/**
 * The ids `plugin` owns in each registry, `performance` included.
 * @param {Registries} registries
 * @param {string} owner
 * @returns {Map<string, string[]>}  registry name → ids, only registries with any
 */
export function ownedIds(registries, owner) {
  /** @type {Map<string, string[]>} */
  const owned = new Map();
  for (const [name, registry] of registries.byName) {
    const ids = registry.list().filter((entry) => entry.owner === owner).map((entry) => entry.id);
    if (ids.length) owned.set(name, ids);
  }
  return owned;
}

/**
 * The ids the manifest says the plugin registers: every declared short name under its namespace
 * (§7.11), and its `performance` keys.
 * @param {PluginInfo} plugin
 * @returns {Map<string, Set<string>>}
 */
export function declaredIds(plugin) {
  /** @type {Map<string, Set<string>>} */
  const declared = new Map();
  for (const name of REGISTRY_NAMES) {
    const names = declaredNames(plugin.contributes?.[name], name);
    if (names.size) declared.set(name, new Set([...names].map((short) => persistedId(idOf(plugin), name, short))));
  }
  const keys = (plugin.performance ?? []).map((entry) => (typeof entry === "string" ? entry : entry.key));
  if (keys.length) declared.set("performance", new Set(keys.map((key) => persistedId(idOf(plugin), "performance", key))));
  return declared;
}

/**
 * Throws unless the plugin registered exactly what its manifest declares (§7.6 R-1): every
 * declared name, and nothing else. A contribution with a data file (`{data}`) may bring more
 * names than it lists; the loader registers those.
 * @param {Registries} registries
 * @param {PluginInfo} plugin
 */
export function assertRegisteredAsDeclared(registries, plugin) {
  const owned = ownedIds(registries, plugin.id);
  const declared = declaredIds(plugin);
  const problems = [];
  for (const name of new Set([...owned.keys(), ...declared.keys()])) {
    const have = new Set(owned.get(name) ?? []);
    const want = declared.get(name) ?? new Set();
    const missing = [...want].filter((id) => !have.has(id));
    const withData = typeof (/** @type {any} */ (plugin.contributes?.[name]))?.data === "string";
    const extra = withData ? [] : [...have].filter((id) => !want.has(id));
    if (missing.length) problems.push(`${name}: declared but not registered: ${missing.join(", ")}`);
    if (extra.length) problems.push(`${name}: registered but not declared: ${extra.join(", ")}`);
  }
  if (problems.length) throw new Error(`${plugin.id} does not register what its manifest declares:\n  ${problems.join("\n  ")}`);
}

/**
 * Whether `id` lies in the plugin's namespace in that registry (§7.11): `<id>:<name>`, object
 * kinds too. A bare id is the core's, never a plugin's.
 * @param {PluginInfo} plugin
 * @param {string} registry
 * @param {string} id
 */
function ownsId(plugin, registry, id) {
  const short = id.slice(id.indexOf(":") + 1);
  return persistedId(idOf(plugin), registry, short) === id;
}

/**
 * Throws if the plugin wrote outside its own namespace (§7.11):
 * - a registry entry it owns under another id than its own (`registries`)
 * - an object write that touches another plugin's `ext` (`calls`, as a `memorySync` records
 *   them: `create` or `update` with `data.ext.<other>`), or replaces another plugin's value on
 *   the table (`setTableExt`)
 * @param {{registries?: Registries, calls?: [string, ...any[]][]}} written
 * @param {PluginInfo} plugin
 */
export function assertOwnNamespace({ registries, calls = [] }, plugin) {
  const problems = [];
  if (registries) {
    for (const [name, ids] of ownedIds(registries, plugin.id)) {
      for (const id of ids) if (!ownsId(plugin, name, id)) problems.push(`${name}: ${id} is outside its namespace`);
    }
  }
  for (const [method, ...args] of calls) {
    /** @type {any} */
    let fields = null;
    if (method === "create" || method === "update") fields = args[1];
    if (method === "setTableExt" && args[0] !== plugin.id) problems.push(`${method}: table.ext.${args[0]} is another plugin's`);
    const ext = fields?.data?.ext;
    if (ext && typeof ext === "object") {
      for (const key of Object.keys(ext)) {
        if (key !== plugin.id) problems.push(`${method}: data.ext.${key} is another plugin's`);
      }
    }
  }
  if (problems.length) throw new Error(`${plugin.id} writes outside its namespace:\n  ${problems.join("\n  ")}`);
}
