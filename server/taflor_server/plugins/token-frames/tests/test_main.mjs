// The bundled plugin token-frames through @taflor/testkit (SPEC §7.15).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
// A bundled base plugin: its ids are `token-frames:<name>` like any plugin's.
const plugin = { ...manifest, bundled: true };
// After the kit: it resolves `@taflor/api` for the plugin's modules.
const { BUILDERS, parkMiller } = await import("../frames.js");
const core = await import("../../../static/table/js/math.js");

/** A token's outline as the core hands it to a builder (`frames.token` Outline), round. */
const OUTLINE = {
  shape: "round",
  radius: (d) => 50 + d,
  length: (d) => 2 * Math.PI * (50 + d),
  path: (d) => `M50 ${-d}A${50 + d} ${50 + d} 0 1 1 50 ${100 + d}A${50 + d} ${50 + d} 0 1 1 50 ${-d}Z`,
  at(t, d) {
    const angle = -90 + 360 * (((t % 1) + 1) % 1);
    const rad = (angle * Math.PI) / 180;
    return { x: 50 + (50 + d) * Math.cos(rad), y: 50 + (50 + d) * Math.sin(rad), a: angle + 90 };
  },
  spots(count, d, phase = 0) {
    return Array.from({ length: count }, (_, index) => this.at((index + phase) / count, d));
  },
  count(gap, d, min = 4) {
    return Math.max(min, Math.round(this.length(d) / gap));
  },
};

test("the manifest is valid and declares every frame it draws, and its stylesheet colours each", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.deepEqual(manifest.contributes.tokenFrames, Object.keys(BUILDERS));
  assert.deepEqual(manifest.styles, ["frames.css"]);
  const css = readFileSync(new URL("../frames.css", import.meta.url), "utf8");
  // A token's data-frame carries the id through cssId: `token-frames--<name>`.
  for (const name of manifest.contributes.tokenFrames) assert.ok(css.includes(`.table-token[data-frame="token-frames--${name}"] {`), name);
  assert.ok(!/data-frame="(?!token-frames--)[^"<]/.test(css), "no bare or raw id in a data-frame");
});

test("it registers its frames as token-frames:<name>, animated under the token-frames switch, and takes them back", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  assertRegisteredAsDeclared(mounted.registry, plugin);
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, plugin);
  const frames = mounted.registry.registry("tokenFrames");
  // The core's classic ring and seafaring frames come first.
  assert.equal(frames.list()[0].id, "classic");
  for (const name of manifest.contributes.tokenFrames) {
    const id = `token-frames:${name}`;
    const def = frames.get(id);
    assert.equal(frames.owner(id), "token-frames", id);
    assert.equal(frames.has(name), false, `${name}: a bare name is the core's`);
    assert.equal(def.label, `frame.${name}`, id);
    assert.equal(def.animated, true, id);
    // The switch is the core's, so its key stays bare.
    assert.equal(def.perfKey, "token-frames", id);
    const markup = def.build(OUTLINE);
    assert.ok(markup.base.length > 0 && typeof markup.anim === "string" && typeof markup.motion === "string", id);
  }
  await mounted.unmount();
  assert.equal(frames.list().filter((entry) => entry.owner === "token-frames").length, 0);
});

test("its copy of the core's Park–Miller generator draws the same numbers", () => {
  for (const seed of [3, 5, 7, 11]) {
    const [mine, theirs] = [parkMiller(seed), core.parkMiller(seed)];
    assert.deepEqual([mine(), mine(), mine()], [theirs(), theirs(), theirs()], String(seed));
  }
});
