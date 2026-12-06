// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// The perf probe: the frame scheduler's statistics on simulated frames, against the budget.
import assert from "node:assert/strict";
import test from "node:test";

import { perfProbe } from "../index.js";

/** Busy-waits `ms` (a callback that costs time). */
function spend(ms) {
  const until = performance.now() + ms;
  while (performance.now() < until);
}

test("a cheap callback is within the budget; a slow one is not", () => {
  const probe = perfProbe();
  let runs = 0;
  probe.scheduler.request(() => (runs += 1), { owner: "cheap" });
  // Real time on a busy machine: over 120 frames, even a 100 ms pause (GC, a loaded scheduler)
  // keeps a trivial callback's average under 1 ms.
  probe.run(120);
  assert.equal(runs, 120);
  assert.equal(probe.stat("cheap")?.frames, 120);
  probe.scheduler.request(() => spend(5), { owner: "slow" });
  probe.run(5);
  probe.assertWithinBudget("cheap");
  assert.throws(() => probe.assertWithinBudget("slow"), /slow takes \d+\.\d+ ms per frame on average .* over the budget of 2 ms/);
  assert.throws(() => probe.assertWithinBudget("idle"), /idle ran no frame callback/);
});

test("frames come at 60 per second; fps caps a callback", () => {
  const probe = perfProbe();
  const times = [];
  probe.scheduler.request((time) => times.push(Math.round(time)), { owner: "capped", fps: 30 });
  probe.run(7);
  assert.deepEqual(times, [0, 33, 67, 100]);
});

test("a throwing callback fails the budget check; a switched-off perf key pauses", () => {
  const probe = perfProbe();
  probe.scheduler.request(() => {
    throw new Error("boom");
  }, { owner: "broken" });
  probe.run(3);
  assert.throws(() => probe.assertWithinBudget("broken"), /broken: 3 frame callbacks threw, first: Error: boom/);

  let runs = 0;
  let stills = 0;
  probe.off.add("table-effect");
  probe.scheduler.request(() => (runs += 1), { owner: "effect", perfKey: "table-effect", still: () => (stills += 1) });
  probe.run(5);
  assert.deepEqual([runs, stills], [0, 1]);
});
