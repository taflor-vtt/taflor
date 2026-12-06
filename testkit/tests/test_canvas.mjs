// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// fakeCanvas() and runEffect(): a table effect's def driven on a canvas that draws nothing.
import assert from "node:assert/strict";
import test from "node:test";

import { fileURLToPath } from "node:url";

import { coreRegistries, fakeCanvas, mountPlugin, readManifest, runEffect } from "../index.js";

test("the fake context takes any call and property, and counts the calls", () => {
  const canvas = fakeCanvas(64, 32);
  const ctx = canvas.getContext("2d");
  ctx.globalAlpha = 0.5;
  ctx.fillRect(0, 0, 1, 1);
  ctx.fillRect(0, 0, 2, 2);
  const gradient = ctx.createRadialGradient(0, 0, 0, 1, 1, 1);
  gradient.addColorStop(0, "red");
  assert.equal(ctx.globalAlpha, 0.5);
  assert.deepEqual([canvas.width, canvas.height], [64, 32]);
  assert.equal(canvas.calls.get("fillRect"), 2);
  assert.equal(canvas.calls.get("addColorStop"), 1);
  // Sprites the effects paint once are fake canvases too.
  assert.equal(typeof document.createElement("canvas").getContext("2d").drawImage, "function");
  assert.equal(new DOMMatrix().translateSelf(1, 2).scaleSelf(2).rotateSelf(30) instanceof DOMMatrix, true);
});

test("runEffect plays a def: resize, its frames, a still; a def that throws fails", () => {
  /** @type {string[]} */
  const seen = [];
  const def = {
    create: () => ({
      resize: (/** @type {any} */ view) => seen.push(`resize ${view.width}x${view.height} ${view.layer}`),
      frame: (/** @type {any} */ ctx, /** @type {number} */ time) => {
        ctx.fillRect(time, 0, 1, 1);
        seen.push("frame");
      },
      still: () => seen.push("still"),
    }),
  };
  const run = runEffect(def, { frames: 3, width: 100, height: 50, layer: "above" });
  assert.deepEqual(seen, ["resize 100x50 above", "frame", "frame", "frame", "still"]);
  assert.equal(run.frames, 3);
  assert.equal(run.calls.get("fillRect"), 3);
  assert.ok(run.avgMs >= 0 && run.maxMs >= run.avgMs);
  assert.throws(() => runEffect({ create: () => ({ resize() {}, frame() { throw new Error("no rain"); }, still() {} }) }), /no rain/);
});

test("a bundled plugin's effects run on it (sea-pack's); the core has none of its own", async () => {
  assert.deepEqual(coreRegistries().registry("tableEffects").ids(), []);
  const dir = fileURLToPath(new URL("../../server/taflor_server/plugins/sea-pack/", import.meta.url));
  const mounted = await mountPlugin(readManifest(dir), { dir, bundled: true });
  const effects = mounted.registry.registry("tableEffects");
  assert.deepEqual(effects.ids(), ["sea-pack:seagulls", "sea-pack:bioluminescence", "sea-pack:shallows", "sea-pack:tradewinds"]);
  for (const id of effects.ids()) assert.ok(runEffect(effects.get(id), { frames: 5 }).calls.size > 0, id);
  await mounted.unmount();
});
