// The shared frame scheduler (SPEC §7.10.3 P-2): one loop, fps caps, pauses with a still picture,
// a hidden page, timing per owner and guarded callbacks.
import assert from "node:assert/strict";
import test from "node:test";

import { FrameScheduler } from "../../static/table/js/plugins/frame.js";

/** A scheduler on a fake clock: `frame(t)` runs one animation frame at time `t`. */
function harness({ budgetMs, sampleFrames } = {}) {
  const env = {
    pending: null,
    requests: 0,
    cancels: 0,
    clock: 0,
    off: new Set(),
    hidden: false,
    errors: [],
  };
  const scheduler = new FrameScheduler({
    request: (run) => {
      env.requests += 1;
      env.pending = run;
      return env.requests;
    },
    cancel: () => {
      env.cancels += 1;
      env.pending = null;
    },
    now: () => env.clock,
    enabled: (key) => !env.off.has(key),
    hidden: () => env.hidden,
    onError: (owner, error) => env.errors.push([owner, error.message]),
    budgetMs,
    sampleFrames,
  });
  env.frame = (time) => {
    const run = env.pending;
    env.pending = null;
    if (run) run(time);
    return Boolean(run);
  };
  return { scheduler, env };
}

test("one loop runs every callback, each with its own dt", () => {
  const { scheduler, env } = harness();
  const calls = [];
  const stopA = scheduler.request((time, dt) => calls.push(["a", time, dt]));
  scheduler.request((time, dt) => calls.push(["b", time, dt]));
  assert.equal(env.requests, 1, "one animation frame for both");
  env.frame(100);
  env.frame(116);
  stopA();
  env.frame(132);
  assert.deepEqual(calls, [
    ["a", 100, 0],
    ["b", 100, 0],
    ["a", 116, 16],
    ["b", 116, 16],
    ["b", 132, 16],
  ]);
  assert.equal(env.requests, 4);
});

test("the loop stops when nothing is left", () => {
  const { scheduler, env } = harness();
  const stop = scheduler.request(() => {});
  assert.ok(scheduler.running);
  stop();
  assert.equal(scheduler.running, false);
  assert.equal(env.cancels, 1);
  assert.equal(env.frame(10), false);
});

test("fps caps a callback; a frame a little early still counts", () => {
  const { scheduler, env } = harness();
  const runs = [];
  scheduler.request((time) => runs.push(time), { fps: 30 });
  for (let frame = 0; frame <= 6; frame += 1) env.frame(frame * 16.7);
  assert.deepEqual(
    runs.map((time) => Math.round(time)),
    [0, 33, 67, 100],
  );
});

test("a switched-off perf key pauses with one still picture, and wakes up", () => {
  const { scheduler, env } = harness();
  const runs = [];
  let stills = 0;
  scheduler.request((time, dt) => runs.push([time, dt]), { perfKey: "table-effect", still: () => (stills += 1) });
  env.frame(0);
  env.frame(16);
  env.off.add("table-effect");
  scheduler.wake();
  assert.equal(stills, 1, "the still picture comes at once");
  assert.equal(scheduler.running, false, "nothing left to run");
  scheduler.wake();
  assert.equal(stills, 1, "once per pause");
  env.off.delete("table-effect");
  scheduler.wake();
  env.frame(500);
  assert.deepEqual(runs, [
    [0, 0],
    [16, 16],
    [500, 0],
  ]);
  // Switched off between two frames: the next frame pauses it.
  env.off.add("table-effect");
  env.frame(516);
  assert.equal(stills, 2);
  assert.equal(runs.length, 3);
});

test("others keep running while one is paused", () => {
  const { scheduler, env } = harness();
  const runs = [];
  scheduler.request(() => runs.push("fog"), { perfKey: "fog-styles" });
  scheduler.request(() => runs.push("rain"), { perfKey: "table-effect" });
  env.off.add("fog-styles");
  env.frame(0);
  env.frame(16);
  assert.deepEqual(runs, ["rain", "rain"]);
  assert.ok(scheduler.running);
});

test("a hidden page runs nothing until it is visible again", () => {
  const { scheduler, env } = harness();
  const runs = [];
  let stills = 0;
  scheduler.request((time) => runs.push(time), { perfKey: "table-effect", still: () => (stills += 1) });
  env.frame(0);
  env.hidden = true;
  env.frame(16);
  assert.equal(scheduler.running, false);
  env.hidden = false;
  scheduler.wake();
  env.frame(1000);
  assert.deepEqual(runs, [0, 1000]);
  assert.equal(stills, 0, "nothing shows on a hidden page");
});

test("time per frame and owner, and who is over the budget", () => {
  const { scheduler, env } = harness({ budgetMs: 2, sampleFrames: 2 });
  const spend = (ms) => () => (env.clock += ms);
  scheduler.request(spend(1), { owner: "effects-sea" });
  scheduler.request(spend(2), { owner: "effects-sea" });
  scheduler.request(spend(0.5), { owner: "cursors" });
  env.frame(0);
  env.frame(16);
  env.frame(32);
  const stats = scheduler.stats();
  assert.deepEqual(
    stats.map(({ owner, avgMs, maxMs, frames }) => [owner, avgMs, maxMs, frames]),
    [
      ["effects-sea", 3, 3, 2],
      ["cursors", 0.5, 0.5, 2],
    ],
  );
  assert.deepEqual(
    scheduler.overBudget().map((stat) => stat.owner),
    ["effects-sea"],
  );
});

test("a callback that throws is counted and reported; the others run", () => {
  const { scheduler, env } = harness();
  const runs = [];
  scheduler.request(
    () => {
      throw new Error("boom");
    },
    { owner: "broken" },
  );
  scheduler.request(() => runs.push("ok"));
  scheduler.request(() => {}, {
    owner: "still-broken",
    perfKey: "x",
    still: () => {
      throw new Error("still boom");
    },
  });
  env.off.add("x");
  env.frame(0);
  env.frame(16);
  assert.deepEqual(runs, ["ok", "ok"]);
  assert.deepEqual(env.errors, [
    ["broken", "boom"],
    ["still-broken", "still boom"],
    ["broken", "boom"],
  ]);
  assert.equal(scheduler.stats().find((stat) => stat.owner === "broken")?.errors, 2);
  assert.throws(() => scheduler.request(/** @type {any} */ (null)), TypeError);
});
