// trails, the movement trails as a bundled skin plugin (SPEC §7.16 row 4): the loader registers
// its data without running code (it has no entry), the core's readers (userTrails.js,
// tokenMotion.js) find the trails in the registry, and the core's check refuses a def that is not
// data the renderer can use.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);
const TRAILS = JSON.parse(readFileSync(join(dir, "trails.json"), "utf8"));

test("the manifest is valid: a skin with the trails' data and stylesheet, no code", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "skin");
  assert.equal(manifest.entry, undefined);
  assert.deepEqual(manifest.contributes.trails, { names: Object.keys(TRAILS), data: "trails.json" });
  const css = readFileSync(join(dir, "trails.css"), "utf8");
  // The core's class carries a trail's id through cssId: `table-token-trail--trails--<name>`.
  for (const name of Object.keys(TRAILS)) assert.ok(new RegExp(`\\n\\.table-token-trail--trails--${name}(::before|::after)?[ ,{]`).test(css), name);
  assert.ok(!/\.table-token-trail--(?!trails--)[a-z]/.test(css), "no bare trail class is left");
  assert.ok(!css.includes("\\:"), "no escaped colons");
});

test("the loader registers the data as trails:<name>, and takes it back", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  assertRegisteredAsDeclared(mounted.registry, { ...manifest, bundled: true });
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, { ...manifest, bundled: true });
  const trails = mounted.registry.registry("trails");
  // The core registers none (the wake is sea-pack's).
  assert.equal(trails.list()[0].id, `trails:${Object.keys(TRAILS)[0]}`);
  for (const [name, def] of Object.entries(TRAILS)) {
    const id = `trails:${name}`;
    assert.equal(trails.owner(id), "trails", id);
    assert.deepEqual({ ...trails.get(id) }, def, id);
    assert.equal(trails.has(name), false, `${name}: a bare name is the core's`);
  }
  assert.equal(trails.get("trails:rainbow").hue, true);
  // The default of an unknown id (R-2) is the plugin's steps.
  assert.equal(trails.resolve("gone")?.id, "trails:steps");
  await mounted.unmount();
  assert.equal(trails.has("trails:steps"), false);
  assert.deepEqual(trails.ids(), []);
});
