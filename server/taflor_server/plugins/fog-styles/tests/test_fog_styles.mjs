// fog-styles, the bundled fog painters (SPEC §7.16 row 4): ten styles as `fog-styles:<name>`, the
// core's fog engine paints with them, and a fog whose style is not registered still hides the
// map with the core's own plain fog.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);
const NAMES = ["plain", "fog", "clouds", "darkness", "stars", "parchment", "ink", "frost", "arcane", "static"];
const id = (/** @type {string} */ name) => `fog-styles:${name}`;

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { fogStyle, fogStyles } = await import("../../../static/table/js/objects/fogStyles/index.js");
const { readFog } = await import("../../../static/table/js/objects/fog.js");
const { sharedTiles } = await import("../../../tests/js/fog_tiles.mjs");

test("the manifest is valid and declares the ten styles", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.deepEqual(manifest.contributes.fogStyles, NAMES);
});

test("the styles register as fog-styles:<name> and paint for the core", async () => {
  // Without the plugin: no styles, anything paints the fallback, and the default is the plugin's plain.
  assert.deepEqual(fogStyles().ids(), []);
  const fallback = fogStyle(id("clouds"));
  assert.equal(typeof fallback.paint, "function");
  assert.equal(readFog({ fog: { style: id("clouds") } }).style, id("plain"));

  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    const bundled = { ...manifest, bundled: true };
    assertRegisteredAsDeclared(registries, bundled);
    assertOwnNamespace({ registries, calls: mounted.sync.calls }, bundled);
    assert.deepEqual(fogStyles().ids(), NAMES.map(id));
    for (const name of NAMES) {
      const style = fogStyle(id(name));
      assert.notEqual(style, fallback, name);
      assert.equal(style.label, `fog.style.${name}`);
      assert.equal(typeof style.paint, "function", name);
      assert.equal(fogStyles().owner(id(name)), "fog-styles");
    }
    assert.equal(readFog({ fog: { style: id("clouds") } }).style, id("clouds"));
    // An unknown style reads as the default, and paints as it. A bare name is the core's, and the
    // core has no fog style of its own.
    assert.equal(readFog({ fog: { style: "nebula" } }).style, id("plain"));
    assert.equal(readFog({ fog: { style: "clouds" } }).style, id("plain"));
    assert.equal(fogStyle("nebula"), fogStyle(id("plain")));
  } finally {
    await mounted.unmount();
  }
  assert.deepEqual(fogStyles().ids(), []);
  assert.equal(fogStyle(id("clouds")), fallback);
});

test("a layer's tile is the one its style's base painted: generated once, not once per cache", async (t) => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  t.after(() => mounted.unmount());
  const registered = Object.fromEntries(NAMES.map((name) => [name, fogStyle(id(name))]));
  const originals = Object.fromEntries(await Promise.all(NAMES.map(async (name) => [name, (await import(`../styles/${name}.js`)).default])));
  // Every key a base and a layer share is one picture (fog-mist-2 and the rest have their own).
  assert.deepEqual(await sharedTiles(registered, originals), ["fog-mist-1", "darkness-smoke-1"]);
});
