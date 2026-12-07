// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// The install pipeline checks a content plugin's data files against content/v1/<registry>.json of
// @taflor/protocol (SPEC §10.2), the table against its registries' own checks, after the loader
// made the file fields asset URLs (`ASSET_FIELDS`, `pluginFileUrl`). Both read the protocol's
// fixtures here: every valid file registers, and every invalid one is refused, so the schemas and
// the client can't drift apart.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

await import("./dom.mjs");
const { registries, SHORT_NAME_RE, DATA_DEF_REGISTRIES } = await import("../../static/table/js/plugins/registry.js");
const { ASSET_FIELDS } = await import("../../static/table/js/plugins/loader.js");
const { pluginFileUrl } = await import("../../static/table/js/plugins/context.js");
await import("../../static/table/js/objects/markerStyles.js");
await import("../../static/table/js/objects/noteStyles.js");
await import("../../static/table/js/clothPatterns.js");
await import("../../static/table/js/userTrails.js");

const fixtures = JSON.parse(readFileSync(new URL("../../../../protocol/tests/fixtures/content.json", import.meta.url), "utf8"));

let owner = 0;
/**
 * Register every def of a data file under a fresh owner, as the loader does; the first refusal.
 * @param {string} name @param {Record<string, unknown>} data
 */
function registerFile(name, data) {
  const registry = registries.registry(name);
  const by = `content-test-${++owner}`;
  try {
    for (const [short, def] of Object.entries(data)) {
      if (!SHORT_NAME_RE.test(short)) throw new Error(`${short} is not a short name`);
      registry.register(`${by}:${short}`, withAssetUrls(name, def), by);
    }
    return null;
  } catch (error) {
    return /** @type {Error} */ (error);
  } finally {
    registry.dropOwner(by);
  }
}

/**
 * The def with its file fields as the loader makes them (`withAssetUrls`): a plugin file's URL, or
 * a TypeError for a path outside the plugin.
 * @param {string} name @param {any} def
 */
function withAssetUrls(name, def) {
  const fields = /** @type {Record<string, readonly string[]>} */ (ASSET_FIELDS)[name] ?? [];
  if (!def || typeof def !== "object" || Array.isArray(def)) return def;
  const resolved = { ...def };
  for (const field of fields) {
    if (field in resolved) resolved[field] = pluginFileUrl("content-test", "/plugins/content-test/1.0.0/", resolved[field], "1.0.0");
  }
  return resolved;
}

test("the fixtures cover every data registry", () => {
  const covered = fixtures.map((/** @type {{schema: string}} */ entry) => entry.schema.match(/^content\/v1\/(\w+)\.json$/)?.[1]);
  assert.deepEqual([...covered].sort(), [...DATA_DEF_REGISTRIES].sort());
});

for (const { schema, valid, invalid } of fixtures) {
  const name = schema.match(/^content\/v1\/(\w+)\.json$/)[1];
  test(`${name}: the client takes what the schema takes and refuses the rest`, () => {
    for (const [index, data] of valid.entries()) assert.equal(registerFile(name, data), null, `valid ${index}`);
    for (const { why, data } of invalid) assert.ok(registerFile(name, data), `invalid: ${why}`);
  });
}
