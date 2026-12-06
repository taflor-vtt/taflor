// cloth-patterns, the first content plugin (SPEC §7.2, §7.16 row 2): the loader registers its
// data without running code (§7.4 step 2), each tile as the plugin's URL with its asset version,
// and the core's readers (clothPatterns.js) find the patterns in the registry.
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);
const NAMES = ["grain", "linen", "marble", "planks", "flagstones", "cobbles", "hex", "argyle", "scales", "damask", "stars", "topo", "circuit"];
const IDS = NAMES.map((name) => `cloth-patterns:${name}`);

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { IMAGE_PATTERN, patternDef, patternKeys, patternUrl } = await import("../../../static/table/js/clothPatterns.js");

test("the manifest is a valid content plugin naming its data file", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "content");
  assert.equal(manifest.entry, undefined, "a content plugin runs no code");
  assert.deepEqual(manifest.contributes.clothPatterns.names, NAMES);
});

test("the loader registers the 13 patterns without code, each tile with the asset version", async () => {
  // The page's registries, which the core's readers use.
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assert.equal(mounted.state, "active");
    const patterns = registries.registry("clothPatterns");
    assert.deepEqual(patterns.ids(), IDS, "ids under the plugin's name, a base plugin's too");
    const bundled = { ...manifest, bundled: true };
    assertRegisteredAsDeclared(registries, bundled);
    assertOwnNamespace({ registries, calls: mounted.sync.calls }, bundled);
    for (const name of NAMES) {
      const def = patterns.get(`cloth-patterns:${name}`);
      assert.equal(patterns.owner(`cloth-patterns:${name}`), "cloth-patterns");
      assert.equal(def.label, `pattern.${name}`);
      // ctx.plugin.assetUrl: the plugin's folder, the file, ?v=<asset version>.
      assert.equal(def.tile, mounted.ctx.plugin.assetUrl(`tiles/${name}.svg`));
      assert.match(def.tile, new RegExp(`/tiles/${name}\\.svg\\?v=${manifest.version.replaceAll(".", "\\.")}$`));
      assert.ok(existsSync(fileURLToPath(def.tile.split("?")[0])), def.tile);
      assert.equal(def.size.length, 2);
    }
    // The core reads the registry: keys in order, defs, tile URLs; the cloth image is no def.
    assert.deepEqual(patternKeys(), IDS);
    assert.equal(patternUrl("cloth-patterns:linen"), patterns.get("cloth-patterns:linen").tile);
    assert.deepEqual(patternDef("cloth-patterns:topo").size, [320, 320]);
    assert.equal(patternDef("cloth-patterns:topo").noise, 256);
    assert.equal(patternDef("topo"), null, "a bare name is the core's, and the core has no topo");
    assert.equal(patternDef(IMAGE_PATTERN), null);
    assert.equal(patternDef("nope"), null);
    // The default of an unknown id (R-2) is the plugin's linen.
    assert.equal(patterns.resolve("gone")?.id, "cloth-patterns:linen");
  } finally {
    await mounted.unmount();
  }
  assert.deepEqual(patternKeys(), [], "unmounted: the registry is empty again");
});
