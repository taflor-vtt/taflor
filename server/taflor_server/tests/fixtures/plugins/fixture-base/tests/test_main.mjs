// The fixture plugins' own tests, through @taflor/testkit like a bundled plugin's (SPEC §7.15).
// A plugin's own tests are not served (bundled.UNSERVED). They need the testkit's node packages
// (npm ci in testkit/), which scripts/check.sh's client unit installs.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  assertOwnNamespace,
  assertRegisteredAsDeclared,
  declaredIds,
  manifestProblems,
  mountPlugin,
  readManifest,
} from "../../../../../../../testkit/index.js";

const plugins = join(dirname(fileURLToPath(import.meta.url)), "..", "..");

test("the fixture plugins' manifests are valid, with every file they name", () => {
  for (const id of ["fixture-base", "fixture-content", "fixture-skin"]) {
    const dir = join(plugins, id);
    assert.equal(readManifest(dir).id, id);
    assert.deepEqual(manifestProblems(readManifest(dir), { dir }), []);
  }
});

test("fixture-base declares an effect and an object kind, under its prefix like every plugin's", () => {
  const manifest = readManifest(join(plugins, "fixture-base"));
  assert.deepEqual(declaredIds({ ...manifest, bundled: true }), new Map([
    ["tableEffects", new Set(["fixture-base:calm"])],
    ["objectKinds", new Set(["fixture-base:lantern"])],
  ]));
});

test("fixture-base starts as a bundled plugin and registers its kind", async () => {
  const dir = join(plugins, "fixture-base");
  const mounted = await mountPlugin(readManifest(dir), { dir, bundled: true });
  // What the assertions compare: a bundled plugin's ids are `<plugin>:<name>` too (N1).
  const manifest = { ...readManifest(dir), bundled: true };
  assert.equal(mounted.state, "active");
  assert.equal(mounted.registry.registry("objectKinds").owner("fixture-base:lantern"), "fixture-base");
  assert.equal(mounted.registry.registry("objectKinds").has("lantern"), false, "a bare kind is the core's");
  assertRegisteredAsDeclared(mounted.registry, { ...manifest, contributes: { objectKinds: manifest.contributes.objectKinds } });
  // Its effect is declared only (the loader's tests use the fixture with bare registries, which
  // have no Performance switch an effect could name): the kit's check catches that.
  assert.throws(() => assertRegisteredAsDeclared(mounted.registry, manifest), /tableEffects: declared but not registered: fixture-base:calm/);
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, manifest);
  await mounted.unmount();
  assert.equal(mounted.registry.registry("objectKinds").has("fixture-base:lantern"), false);
});

test("fixture-skin, a skin without code, brings a table skin from its data file", async () => {
  const dir = join(plugins, "fixture-skin");
  const manifest = readManifest(dir);
  assert.equal(manifest.entry, undefined);
  const mounted = await mountPlugin(manifest, { dir });
  assert.equal(mounted.state, "active");
  const harbour = mounted.registry.registry("skins").get("fixture-skin:harbour");
  assert.equal(harbour.tokens["--table-accent"], "#2f8f9d");
  assert.equal(harbour.tokens["--table-heading-font"], '"IM Fell English", Georgia, serif');
  assert.deepEqual(harbour.defaults, { frame: "classic", pattern: "cloth-patterns:linen" });
  // The stylesheet is a file of the plugin, as an asset URL.
  assert.match(harbour.stylesheet, /\/fixture-skin\/harbour\.css\?v=2\.0\.0$/);
  assert.ok(Object.isFrozen(harbour.tokens));
  assertRegisteredAsDeclared(mounted.registry, manifest);
  await mounted.unmount();
  assert.equal(mounted.registry.registry("skins").has("fixture-skin:harbour"), false);
});
