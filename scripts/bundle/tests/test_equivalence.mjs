// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// Each bundled code plugin behaves the same from its sources and from its bundle: started by the
// testkit both ways (mountPlugin, and with `bundle`), it registers the same entries in every
// registry (its Performance switches included), the same mounts, tools and hooks, `activate`
// returns the same, it sends and logs the same, and its unmount leaves the same behind (SPEC §7.15). The bundles are built into a temporary folder (bundle-plugins.mjs --out), so the
// checkout keeps no _bundle/.
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

import { buildPlugin, codePlugins, PLUGINS_DIR, writeBundle } from "../bundle-plugins.mjs";
import { mountPlugin } from "../../../testkit/index.js";
import { Hooks } from "../../../server/taflor_server/static/table/js/plugins/hooks.js";
import { Mounts } from "../../../server/taflor_server/static/table/js/plugins/mounts.js";
import { Tools } from "../../../server/taflor_server/static/table/js/tools.js";

const out = mkdtempSync(join(tmpdir(), "taflor-bundle-equivalence-"));
after(() => rmSync(out, { recursive: true, force: true }));

/** How deep `shape` follows a def; deeper objects are only named. */
const DEPTH = 5;

/**
 * A def as comparable data: functions and classes by kind, name (keepNames keeps it) and arity,
 * not by what they return; objects by their class and own keys, Maps and Sets by their entries.
 * @param {unknown} value
 * @param {number} [depth]
 * @param {Set<unknown>} [path]  the objects above, so a cycle ends
 * @returns {unknown}
 */
function shape(value, depth = 0, path = new Set()) {
  if (typeof value === "function") return `${/^class\b/.test(Function.prototype.toString.call(value)) ? "class" : "function"} ${value.name}/${value.length}`;
  if (typeof value === "symbol") return String(value);
  if (typeof value === "number" && !Number.isFinite(value)) return String(value);
  if (value === undefined) return "undefined";
  if (value === null || typeof value !== "object") return value;
  const kind = Object.getPrototypeOf(value)?.constructor?.name ?? "null";
  if (path.has(value)) return `[cycle ${kind}]`;
  if (depth >= DEPTH) return `[${kind}]`;
  const inner = new Set(path).add(value);
  const deeper = (/** @type {unknown} */ item) => shape(item, depth + 1, inner);
  if (Array.isArray(value)) return value.map(deeper);
  /** @type {Record<string, unknown>} */
  const result = { "@": kind };
  if (value instanceof Map) result["@entries"] = [...value].map(([key, item]) => [deeper(key), deeper(item)]);
  if (value instanceof Set) result["@entries"] = [...value].map(deeper);
  for (const key of Object.keys(value).sort()) result[key] = deeper(/** @type {any} */ (value)[key]);
  return result;
}

/**
 * The entries `owner` holds in each registry, `{registry: {id: shape(def)}}`.
 * @param {Iterable<[string, any]>} registries
 * @param {string} owner
 */
function owned(registries, owner) {
  /** @type {Record<string, Record<string, unknown>>} */
  const result = {};
  for (const [name, registry] of registries) {
    const entries = registry.list().filter((/** @type {any} */ entry) => entry.owner === owner);
    if (entries.length) result[name] = Object.fromEntries(entries.map((/** @type {any} */ entry) => [entry.id, shape(entry.def)]));
  }
  return result;
}

/**
 * What a started (or stopped) plugin left on the page.
 * @param {any} mounted  mountPlugin's result
 * @param {{mounts: Mounts, tools: Tools, hooks: Hooks}} page
 * @param {string} id
 */
function snapshot(mounted, page, id) {
  return {
    state: mounted.state,
    reason: mounted.reason,
    activated: shape(mounted.activated),
    registries: owned(mounted.registry.byName, id),
    mounts: owned(page.mounts.registries.map((registry) => [registry.name, registry]), id),
    tools: owned([["tools", page.tools.registry]], id),
    hooks: shape(Object.fromEntries([...page.hooks._handlers].map(([name, handlers]) => [name, handlers.filter((handler) => handler.owner === id)]).filter(([, handlers]) => handlers.length))),
    providers: shape(Object.fromEntries([...page.hooks._providers].filter(([, provider]) => provider.owner === id))),
    messages: shape(mounted.messages),
    notices: mounted.notices,
    logged: mounted.logged.map((line) => line.map(String)),
    reports: shape(mounted.reports),
  };
}

/**
 * Starts the plugin `id` with fresh page services, takes a snapshot, stops it and takes another.
 * @param {string} id
 * @param {boolean | string} bundle
 */
async function run(id, bundle) {
  const dir = join(PLUGINS_DIR, id);
  const manifest = JSON.parse(readFileSync(join(dir, "table-plugin.json"), "utf8"));
  const page = { mounts: new Mounts(), tools: new Tools(), hooks: new Hooks() };
  const mounted = await mountPlugin(manifest, {
    dir,
    bundle,
    bundled: true,
    ...page,
  });
  const started = snapshot(mounted, page, id);
  await mounted.unmount();
  return { started, stopped: snapshot(mounted, page, id) };
}

for (const id of codePlugins().keys()) {
  test(`${id}: the same from its sources and from its bundle`, async () => {
    const bundleDir = join(out, id, "_bundle");
    writeBundle(bundleDir, await buildPlugin(id));
    const fromSources = await run(id, false);
    const fromBundle = await run(id, bundleDir);
    assert.equal(fromSources.started.state, "active", `${id} starts from its sources`);
    assert.ok(Object.keys(fromSources.started.registries).length + Object.keys(fromSources.started.mounts).length + Object.keys(fromSources.started.tools).length > 0, `${id} registers something`);
    assert.deepEqual(fromBundle, fromSources);
  });
}

test("the comparison sees one character changed in a registered def", async () => {
  const files = await buildPlugin("pings");
  const code = files.get("main.js")?.toString("utf8") ?? "";
  // The label key of every pingStyles def.
  const tampered = code.replace("label: `ping.style.${id}`", "label: `ping.styles.${id}`");
  assert.notEqual(tampered, code, "pings' bundle has its label keys");
  files.set("main.js", Buffer.from(tampered));
  const bundleDir = join(out, "tampered", "_bundle");
  writeBundle(bundleDir, files);
  assert.notDeepEqual((await run("pings", bundleDir)).started, (await run("pings", false)).started);
});
