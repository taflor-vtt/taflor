// @ts-check
import { EFFECTS_EVENT, effectEnabled, onMotionReducedChange } from "../effectSettings.js";

/**
 * The one animation loop for per-frame drawing (SPEC §7.10.3 P-2), `ctx.frame.request` for
 * plugins and the core's own animations alike:
 *
 * - All callbacks run in one `requestAnimationFrame`; the loop stops when none is left to run.
 * - A callback with an `fps` runs at most that often; it gets the frame time and the time since
 *   its own last run (0 on its first run and after a pause).
 * - A callback with a `perfKey` pauses while that switch is off or "reduce effects" covers it
 *   (`effectEnabled`); it calls its `still()` once when it pauses, so the def can leave a still
 *   picture. The whole loop pauses while the page is hidden (no still picture: nothing shows).
 * - Every run is timed. `stats()` averages the time per frame and owner (the plugin id) over the
 *   last frames it ran in; `overBudget()` lists the owners above the budget (default 2 ms), for
 *   the Performance tab and the health screen.
 * - A callback that throws is counted and reported to `onError`; the others still run. The
 *   loader's error budget (§7.4 step 6) builds on it.
 */

/**
 * @typedef {Object} FrameOptions
 * @property {number} [fps]  at most this many runs per second (default: every frame)
 * @property {string} [perfKey]  the Performance tab switch that pauses it
 * @property {() => void} [still]  draws a still picture when it pauses
 * @property {string} [owner]  the plugin id, for the statistics (default "core")
 */

/**
 * @typedef {(time: number, dt: number) => void} FrameCallback
 */

/**
 * @typedef {Object} FrameStat
 * @property {string} owner
 * @property {number} avgMs  average time per frame it ran in, over the last `sampleFrames`
 * @property {number} maxMs
 * @property {number} frames  frames in the average
 * @property {number} errors  callbacks that threw, since the start
 */

/**
 * @typedef {Object} FrameEnvironment  what the scheduler asks of the page (tests pass fakes)
 * @property {(run: (time: number) => void) => number} [request]
 * @property {(handle: number) => void} [cancel]
 * @property {() => number} [now]
 * @property {(perfKey: string) => boolean} [enabled]
 * @property {() => boolean} [hidden]
 * @property {(owner: string, error: unknown) => void} [onError]
 * @property {number} [budgetMs]
 * @property {number} [sampleFrames]
 */

/**
 * @typedef {Object} FrameEntry
 * @property {FrameCallback} callback
 * @property {number} interval  ms between runs (0: every frame)
 * @property {string | null} perfKey
 * @property {(() => void) | null} still
 * @property {string} owner
 * @property {number | null} last  time of the last run
 * @property {boolean} paused
 */

export const CORE_OWNER = "core";
/** The runtime budget per plugin and frame (§7.10.3 P-2), averaged. */
export const FRAME_BUDGET_MS = 2;
/** Up to a millisecond early counts as on time, so 30 fps on a 60 Hz screen is every other frame. */
const SLACK_MS = 1;

export class FrameScheduler {
  /** @param {FrameEnvironment} [environment] */
  constructor(environment = {}) {
    this._request = environment.request ?? ((run) => requestAnimationFrame(run));
    this._cancel = environment.cancel ?? ((handle) => cancelAnimationFrame(handle));
    this._now = environment.now ?? (() => performance.now());
    this._enabled = environment.enabled ?? effectEnabled;
    this._hidden = environment.hidden ?? (() => typeof document !== "undefined" && document.hidden);
    this._onError = environment.onError ?? ((owner, error) => console.error(`[table] frame callback of ${owner} failed`, error));
    this.budgetMs = environment.budgetMs ?? FRAME_BUDGET_MS;
    this._sampleFrames = environment.sampleFrames ?? 120;
    /** @type {Set<FrameEntry>} */
    this._entries = new Set();
    /** @type {Map<string, {samples: number[], errors: number}>} */
    this._owners = new Map();
    /** @type {number | null} */
    this._handle = null;
    this._tick = this._tick.bind(this);
  }

  /**
   * Run `callback` every animation frame (or at `fps`) until the returned function is called.
   * @param {FrameCallback} callback
   * @param {FrameOptions} [options]
   * @returns {() => void}  cancels it
   */
  request(callback, { fps, perfKey, still, owner = CORE_OWNER } = {}) {
    if (typeof callback !== "function") throw new TypeError("frame.request needs a callback");
    /** @type {FrameEntry} */
    const entry = {
      callback,
      interval: fps && fps > 0 ? 1000 / fps : 0,
      perfKey: perfKey ?? null,
      still: still ?? null,
      owner,
      last: null,
      paused: false,
    };
    this._entries.add(entry);
    this.wake();
    return () => {
      this._entries.delete(entry);
      if (!this._entries.size) this._stop();
    };
  }

  /**
   * Look again whether anything runs: after the page became visible, or a Performance switch or
   * "reduce effects" changed. A callback whose switch went off pauses (and draws its still
   * picture) at once, not only at the next frame.
   */
  wake() {
    if (this._hidden()) {
      this._stop();
      return;
    }
    let running = false;
    for (const entry of this._entries) running = this._active(entry) || running;
    if (running) this._start();
    else this._stop();
  }

  /** @returns {FrameStat[]}  per owner, most expensive first */
  stats() {
    const stats = [];
    for (const [owner, { samples, errors }] of this._owners) {
      const total = samples.reduce((sum, ms) => sum + ms, 0);
      stats.push({
        owner,
        avgMs: samples.length ? total / samples.length : 0,
        maxMs: samples.length ? Math.max(...samples) : 0,
        frames: samples.length,
        errors,
      });
    }
    return stats.sort((a, b) => b.avgMs - a.avgMs);
  }

  /** @returns {FrameStat[]}  the owners above the budget */
  overBudget() {
    return this.stats().filter((stat) => stat.avgMs > this.budgetMs);
  }

  /** Whether a frame is requested. */
  get running() {
    return this._handle !== null;
  }

  /**
   * Whether the entry may run now; pauses it (with its still picture) or wakes it up.
   * @param {FrameEntry} entry
   */
  _active(entry) {
    const on = entry.perfKey === null || this._enabled(entry.perfKey);
    if (!on && !entry.paused) {
      entry.paused = true;
      entry.last = null;
      if (entry.still) this._guard(entry.owner, entry.still);
    } else if (on && entry.paused) {
      entry.paused = false;
    }
    return on;
  }

  /** @param {number} time */
  _tick(time) {
    this._handle = null;
    if (this._hidden()) return;
    /** @type {Map<string, number>} */
    const spent = new Map();
    let running = false;
    for (const entry of [...this._entries]) {
      if (!this._entries.has(entry) || !this._active(entry)) continue;
      running = true;
      if (entry.last !== null && entry.interval && time - entry.last < entry.interval - SLACK_MS) continue;
      const dt = entry.last === null ? 0 : time - entry.last;
      entry.last = time;
      const start = this._now();
      this._guard(entry.owner, () => entry.callback(time, dt));
      spent.set(entry.owner, (spent.get(entry.owner) ?? 0) + (this._now() - start));
    }
    for (const [owner, ms] of spent) {
      const record = this._record(owner);
      record.samples.push(ms);
      if (record.samples.length > this._sampleFrames) record.samples.shift();
    }
    if (running) this._start();
  }

  /**
   * @param {string} owner
   * @param {() => void} run
   */
  _guard(owner, run) {
    try {
      run();
    } catch (error) {
      this._record(owner).errors += 1;
      this._onError(owner, error);
    }
  }

  /** @param {string} owner */
  _record(owner) {
    let record = this._owners.get(owner);
    if (!record) {
      record = { samples: [], errors: 0 };
      this._owners.set(owner, record);
    }
    return record;
  }

  _start() {
    if (this._handle === null) this._handle = this._request(this._tick);
  }

  _stop() {
    if (this._handle === null) return;
    this._cancel(this._handle);
    this._handle = null;
  }
}

/** @type {FrameScheduler | null} */
let pageScheduler = null;

/**
 * The page's scheduler, made on first use; it wakes up when the page becomes visible again and
 * when a Performance switch or the system's motion setting changes (here or in another tab).
 */
export function frameScheduler() {
  if (!pageScheduler) {
    const scheduler = new FrameScheduler();
    const wake = () => scheduler.wake();
    document.addEventListener("visibilitychange", wake);
    window.addEventListener(EFFECTS_EVENT, wake);
    window.addEventListener("storage", wake);
    onMotionReducedChange(wake);
    pageScheduler = scheduler;
  }
  return pageScheduler;
}
