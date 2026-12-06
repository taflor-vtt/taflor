// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
import { FRAME_BUDGET_MS, FrameScheduler } from "./client.js";

/**
 * @typedef {Object} PerfProbe
 * @property {FrameScheduler} scheduler  the plugin's `ctx.frame` runs on it
 * @property {(frames?: number, options?: {fps?: number}) => void} run  run that many animation frames now
 * @property {(owner: string) => import("../../server/taflor_server/static/table/js/plugins/frame.js").FrameStat | null} stat  an owner's statistics
 * @property {(owner: string) => void} assertWithinBudget  throws when the owner's average time
 *   per frame is above the budget, or a callback of it threw
 * @property {boolean} hidden  a hidden page runs nothing
 * @property {Set<string>} off  perf keys switched off (the Performance tab)
 */

/**
 * A perf probe for animated contributions (§7.15), a first cut: a `FrameScheduler` (the
 * scheduler of `ctx.frame`, §7.10.3 P-2) on simulated animation frames whose callbacks are timed
 * for real. `run(frames)` delivers frames at once, 60 per second of frame time; the statistics
 * are the scheduler's own (`stats()`), checked against its budget (2 ms per frame and owner).
 * Node's timings are not a browser's: the probe catches a callback that is far too slow or
 * throws, the browser gate (T24) measures the rest.
 * @param {{budgetMs?: number}} [options]
 * @returns {PerfProbe}
 */
export function perfProbe({ budgetMs = FRAME_BUDGET_MS } = {}) {
  /** @type {((time: number) => void) | null} */
  let pending = null;
  let clock = 0;
  /** @type {[string, unknown][]} */
  const errors = [];
  /** @type {PerfProbe} */
  const probe = {
    hidden: false,
    off: new Set(),
    scheduler: new FrameScheduler({
      request: (run) => {
        pending = run;
        return 1;
      },
      cancel: () => {
        pending = null;
      },
      now: () => performance.now(),
      enabled: (key) => !probe.off.has(key),
      hidden: () => probe.hidden,
      onError: (owner, error) => errors.push([owner, error]),
      budgetMs,
    }),
    run(frames = 60, { fps = 60 } = {}) {
      for (let frame = 0; frame < frames; frame += 1) {
        const run = pending;
        pending = null;
        if (!run) return;
        run(clock);
        clock += 1000 / fps;
      }
    },
    stat(owner) {
      return probe.scheduler.stats().find((stat) => stat.owner === owner) ?? null;
    },
    assertWithinBudget(owner) {
      const stat = probe.stat(owner);
      if (!stat) throw new Error(`${owner} ran no frame callback`);
      const failures = errors.filter(([who]) => who === owner);
      if (failures.length) throw new Error(`${owner}: ${failures.length} frame callbacks threw, first: ${failures[0][1]}`);
      if (stat.avgMs > budgetMs) {
        throw new Error(`${owner} takes ${stat.avgMs.toFixed(2)} ms per frame on average (max ${stat.maxMs.toFixed(2)} ms), over the budget of ${budgetMs} ms`);
      }
    },
  };
  return probe;
}
