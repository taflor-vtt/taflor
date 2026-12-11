// The lantern example's own tests, as a plugin repository has them (docs/extending/testing.md).
// Run with `node --test tests/*.mjs`; server/taflor_server/tests/js/test_docs_examples.mjs runs them
// in Taflor's checks.
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

// In a plugin repository of its own: from "@taflor/testkit".
import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest, runEffect } from "../../../../../testkit/index.js";

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);

test("the manifest is valid, and every file it names is there", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
});

test("it starts, registers what it declares and writes only its own names", async () => {
  const mounted = await mountPlugin(manifest, { dir });
  try {
    assertRegisteredAsDeclared(mounted.registry, manifest);
    assertOwnNamespace(mounted, manifest);
  } finally {
    await mounted.unmount();
  }
});

test("the glow draws and stays well within the frame budget", async () => {
  const mounted = await mountPlugin(manifest, { dir });
  try {
    const glow = mounted.registry.registry("tableEffects").get("lantern:glow");
    const run = runEffect(glow, { frames: 120 });
    assert.ok(run.calls.get("fillRect") > 0);
    assert.ok(run.avgMs < 2, `${run.avgMs.toFixed(3)} ms per frame`);
  } finally {
    await mounted.unmount();
  }
});
