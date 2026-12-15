// The sea-patterns example's own tests, as a plugin repository has them (docs/extending/content-plugins.md).
// Run with `node --test tests/*.mjs`; server/taflor_server/tests/js/test_docs_examples.mjs runs them
// in Taflor's checks.
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

// In a plugin repository of its own: from "@taflor/testkit".
import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);

test("the manifest is valid, and every file it names is there", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.entry, undefined, "a content plugin runs no code");
});

test("it registers both patterns, each tile as a URL of the plugin", async () => {
  const mounted = await mountPlugin(manifest, { dir });
  try {
    assertRegisteredAsDeclared(mounted.registry, manifest);
    assertOwnNamespace(mounted, manifest);
    const patterns = mounted.registry.registry("clothPatterns");
    for (const name of ["waves", "dots"]) {
      const def = patterns.get(`sea-patterns:${name}`);
      assert.equal(def.label, `pattern.${name}`);
      assert.equal(def.tile, mounted.ctx.plugin.assetUrl(`tiles/${name}.svg`));
      assert.ok(existsSync(fileURLToPath(def.tile.split("?")[0])), def.tile);
    }
  } finally {
    await mounted.unmount();
  }
});
