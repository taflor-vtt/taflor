// The map-places example's own tests, as a plugin repository has them (docs/extending/testing.md).
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

// In a plugin repository of its own: from "@taflor/testkit".
import { imageOverlayBench, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);

test("the manifest is valid, and every file it names is there", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
});

test("it names the places of a map it knows, and leaves other maps alone", async () => {
  const bench = imageOverlayBench({ object: { name: "Somewhere else" } });
  const mounted = await mountPlugin(manifest, { dir, mounts: bench.mounts });
  bench.settle();
  assert.equal(bench.elements().length, 0);
  bench.change({ name: "Kesterby" });
  const [element] = bench.elements();
  assert.equal(element.textContent, "The old lighthouseKesterby harbour");
  await mounted.unmount();
  assert.equal(bench.elements().length, 0);
});

test("a map renamed to another one it knows shows that map's places", async () => {
  const bench = imageOverlayBench({ object: { name: "Kesterby" } });
  const mounted = await mountPlugin(manifest, { dir, mounts: bench.mounts });
  bench.settle();
  const [element] = bench.elements();
  bench.change({ name: "Kesterby caves" });
  assert.equal(element.textContent, "Smugglers' stairsThe flooded grotto");
  assert.deepEqual(bench.elements(), [element]);
  // The old map's places are gone for the pointer as well.
  assert.equal(bench.click(0.61, 0.7), false);
  assert.equal(bench.click(0.55, 0.6), true);
  assert.deepEqual(mounted.notices.at(-1), ["The flooded grotto is one of the places on this map.", "info"]);
  bench.change({ name: "Kesterby" });
  assert.equal(element.textContent, "The old lighthouseKesterby harbour");
  await mounted.unmount();
});

test("a click on a place or its name tells about it, at every zoom", async () => {
  const bench = imageOverlayBench({ object: { name: "Kesterby" } });
  const mounted = await mountPlugin(manifest, { dir, mounts: bench.mounts });
  bench.settle();
  try {
    for (const scale of [0.5, 1, 4]) {
      bench.look({ scale });
      // 100 px right of the place on the screen lies its name.
      const right = 100 / scale / 1000;
      assert.equal(bench.click(0.61, 0.7), true);
      assert.equal(bench.click(0.61 + right, 0.7), true, `the name at scale ${scale}`);
      assert.equal(bench.click(0.61 - right, 0.7), false);
    }
    assert.deepEqual(mounted.notices.at(-1), ["Kesterby harbour is one of the places on this map.", "info"]);
  } finally {
    await mounted.unmount();
  }
});

test("a player can't click a place in the fog of war", async () => {
  const bench = imageOverlayBench({ object: { name: "Kesterby" }, role: "player", explored: (x) => x < 0.5 });
  const mounted = await mountPlugin(manifest, { dir, mounts: bench.mounts });
  bench.settle();
  assert.equal(bench.click(0.22, 0.18), true);
  assert.equal(bench.click(0.61, 0.7), false);
  await mounted.unmount();
});
