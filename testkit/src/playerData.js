// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check

/**
 * @typedef {{kind: string, key: string, writable_by?: string, visible_to?: string, hidden_by?: string,
 *   when?: Record<string, unknown>}} DataPolicy
 */

/** What a policy's `when` may test (the server's `host.WHEN_FIELDS`). */
const WHEN_FIELDS = {
  "source.provider": (/** @type {any} */ source) => source?.provider ?? null,
  "source.kind": (/** @type {any} */ source) => source?.kind ?? null,
};

/** @param {DataPolicy} policy  @param {{kind: string, source?: any}} object */
function applies(policy, object) {
  if (policy.kind !== object.kind) return false;
  return Object.entries(policy.when ?? {}).every(([path, wanted]) => {
    const read = WHEN_FIELDS[/** @type {keyof typeof WHEN_FIELDS} */ (path)];
    if (!read) throw new Error(`dataPolicies: unknown when field ${JSON.stringify(path)}`);
    return read(object.source) === wanted;
  });
}

/**
 * The `data` of an object as a player's client gets it: the plugin's own part under
 * `data.ext.<id>` without the keys its manifest's `dataPolicies` keep for the game master (SPEC §5.3).
 * It does what the server does for a plugin the game loads. Other plugins' parts and the kind's own
 * keys stay as they are, because their rules aren't in this manifest.
 * @param {{id: string, dataPolicies?: DataPolicy[]}} manifest
 * @param {{kind: string, source?: any, data?: Record<string, any>}} object
 * @returns {Record<string, any>} a copy
 */
export function playerData(manifest, object) {
  const data = structuredClone(object.data ?? {});
  const part = data.ext?.[manifest.id];
  if (part === undefined) return data;
  /** @type {Map<string, DataPolicy>} the first one that applies, per key */
  const policies = new Map();
  for (const policy of manifest.dataPolicies ?? []) {
    if (applies(policy, object) && !policies.has(policy.key)) policies.set(policy.key, policy);
  }
  for (const { hidden_by: key } of [...policies.values()]) {
    // A switch without an entry of its own is the game master's.
    if (key !== undefined && !policies.has(key)) policies.set(key, { kind: object.kind, key, visible_to: "gm" });
  }
  const drop = () => {
    delete data.ext[manifest.id];
    if (!Object.keys(data.ext).length) delete data.ext;
    return data;
  };
  if (part === null || typeof part !== "object" || Array.isArray(part)) {
    return [...policies.values()].some((policy) => policy.visible_to === "gm" || policy.hidden_by) ? drop() : data;
  }
  const keys = Object.keys(part);
  const hidden = keys.filter((key) => {
    const policy = policies.get(key);
    if (!policy) return false;
    if (policy.visible_to === "gm") return true;
    const value = policy.hidden_by === undefined ? false : part[policy.hidden_by];
    return value !== undefined && value !== null && value !== false;
  });
  for (const key of hidden) delete part[key];
  return keys.length && hidden.length === keys.length ? drop() : data;
}
