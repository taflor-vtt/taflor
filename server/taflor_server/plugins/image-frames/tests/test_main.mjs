// The bundled plugin image-frames through @taflor/testkit (SPEC §7.15).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
// A bundled base plugin: its ids are `image-frames:<name>` like any plugin's.
const plugin = { ...manifest, bundled: true };
// After the kit: it resolves `@taflor/api` for the plugin's modules.
const { FRAMES } = await import("../main.js");

test("the manifest is valid and declares every frame it draws, and its stylesheet styles each", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.deepEqual(manifest.contributes.imageFrames, FRAMES.map((frame) => frame.name));
  assert.deepEqual(manifest.styles, ["frames.css"]);
  const css = readFileSync(new URL("../frames.css", import.meta.url), "utf8");
  // The core writes the frame's class through cssId: `if-image-frames--<name>`.
  for (const name of manifest.contributes.imageFrames) assert.ok(new RegExp(`\\.if-image-frames--${name}[\\s.{_]`).test(css), name);
  assert.ok(!css.includes("\\:"), "no escaped colons");
});

test("it registers its frames as image-frames:<name>, the animated ones under the image-frames switch, and takes them back", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  assertRegisteredAsDeclared(mounted.registry, plugin);
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, plugin);
  const frames = mounted.registry.registry("imageFrames");
  // The core has none of its own (the seafaring ones are sea-pack's).
  assert.equal(frames.list()[0].id, `image-frames:${FRAMES[0].name}`);
  for (const { name, placement, animated, render } of FRAMES) {
    const def = frames.get(`image-frames:${name}`);
    assert.equal(frames.owner(`image-frames:${name}`), "image-frames", name);
    assert.equal(frames.has(name), false, `${name}: a bare name is the core's`);
    assert.equal(def.label, `imageFrame.${name}`, name);
    assert.ok(placement === "inner" || placement === "outer", name);
    assert.equal(def.placement, placement, name);
    assert.equal(def.animated, animated, name);
    // The switch is the core's, so its key stays bare.
    assert.equal(def.perfKey, animated ? "image-frames" : undefined, name);
    assert.equal(def.render, render, name);
  }
  await mounted.unmount();
  assert.equal(frames.list().filter((entry) => entry.owner === "image-frames").length, 0);
});
