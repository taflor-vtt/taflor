// The table effect's engine (TableEffects.js) on the tableEffects registry and the frame scheduler.
import assert from "node:assert/strict";
import test from "node:test";

// A canvas that draws nothing, `document.createElement("canvas")` and `DOMMatrix` for Node.
import "../../../../testkit/src/canvas.js";
import { FrameScheduler } from "../../static/table/js/plugins/frame.js";
import { Registries } from "../../static/table/js/plugins/registry.js";
import { effectDef, isEffectKind, knownEffect, readEffect, TABLE_EFFECTS, TableEffects } from "../../static/table/js/TableEffects.js";

/** A scheduler whose frames the test runs (`run(ms)`). */
function manualScheduler() {
  /** @type {((time: number) => void) | null} */
  let pending = null;
  let now = 0;
  const scheduler = new FrameScheduler({
    request: (run) => ((pending = run), 1),
    cancel: () => (pending = null),
    now: () => now,
    enabled: () => true,
    hidden: () => false,
  });
  return Object.assign(scheduler, {
    /** @param {number} [ms] */
    run(ms = 1000 / 60) {
      now += ms;
      const run = pending;
      pending = null;
      run?.(now);
    },
  });
}

/** Registries with the core's switch and one effect `drizzle` of a plugin `effects-test`. */
function registriesWithDrizzle() {
  const registries = new Registries();
  registries.performance.register("table-effect", { cost: { blink: "low", gecko: "high" }, reduced: true });
  /** @type {string[]} */
  const drawn = [];
  const def = {
    label: "effect.rain",
    group: "effect-weather",
    perfKey: "table-effect",
    create: () => ({
      resize() {},
      frame: () => drawn.push("frame"),
      still: () => drawn.push("still"),
    }),
  };
  const effects = registries.registry("tableEffects");
  return { registries, effects, def, drawn, off: effects.register("drizzle", def, "effects-test") };
}

function engine(/** @type {any} */ effects, /** @type {any} */ frame) {
  /** @type {any[]} */
  const children = [];
  const world = { nextSibling: null };
  const viewport = {
    insertBefore: (/** @type {any} */ node) => children.push(node),
    getBoundingClientRect: () => ({ width: 800, height: 600 }),
  };
  return new TableEffects({ viewport: /** @type {any} */ (viewport), world: /** @type {any} */ (world), camera: { x: 0, y: 0 }, frame, effects });
}

test("a setting reads complete; ids stay as stored for the registry to judge", () => {
  assert.deepEqual(readEffect(null), { kind: "none", layer: "below", intensity: 0.6 });
  assert.deepEqual(readEffect({ kind: "effects-water:ocean-storm", layer: "above", intensity: 3 }), { kind: "effects-water:ocean-storm", layer: "above", intensity: 1 });
  // R-2: the reader keeps what is stored; what nothing registered is no effect.
  assert.equal(readEffect({ kind: "volcano" }).kind, "volcano");
  assert.equal(effectDef("volcano"), null);
  assert.equal(effectDef("none"), null);
  assert.equal(knownEffect({ kind: "volcano", layer: "above" }).kind, "none");
  assert.equal(knownEffect({ kind: "volcano", layer: "above" }).layer, "above");
  // The core has no effects of its own, only the groups the plugins share. An old id is kept as
  // it is too: the migration renamed what was stored (N1), the reader has no aliases.
  assert.deepEqual(TABLE_EFFECTS.ids(), []);
  assert.equal(readEffect({ kind: "ocean_storm" }).kind, "ocean_storm");
  assert.equal(readEffect({ kind: "seagulls" }).kind, "seagulls");
  assert.equal(isEffectKind("none"), true);
  assert.equal(isEffectKind("rain"), false, "a plugin's, not loaded here");
});

test("the effect runs in the scheduler, counted for its plugin; an unknown id shows nothing", () => {
  const { effects, drawn } = registriesWithDrizzle();
  const frame = manualScheduler();
  const table = engine(effects, frame);

  table.apply({ kind: "volcano" });
  assert.equal(table.canvas.hidden, true);
  assert.equal(frame.running, false);

  table.apply({ kind: "drizzle", intensity: 0.8 });
  assert.equal(table.canvas.hidden, false);
  assert.equal(table.owner, "effects-test");
  for (let index = 0; index < 3; index++) frame.run();
  assert.deepEqual(drawn, ["frame", "frame", "frame"]);
  assert.equal(table.stats.frames, 3);
  assert.deepEqual(frame.stats().map((stat) => [stat.owner, stat.frames]), [["effects-test", 3]]);

  table.apply({ kind: "none" });
  assert.equal(frame.running, false);
  assert.equal(table.canvas.hidden, true);
});

test("a plugin that registers the effect later shows it; one that is stopped takes it away", () => {
  const registries = new Registries();
  registries.performance.register("table-effect", { cost: { blink: "low", gecko: "high" }, reduced: true });
  const effects = registries.registry("tableEffects");
  const frame = manualScheduler();
  const table = engine(effects, frame);
  table.apply({ kind: "drizzle" });
  assert.equal(table.effect, null);

  const { def } = registriesWithDrizzle();
  effects.register("drizzle", def, "effects-test");
  assert.notEqual(table.effect, null);
  assert.equal(frame.running, true);

  effects.dropOwner("effects-test");
  assert.equal(table.effect, null);
  assert.equal(table.canvas.hidden, true);
  assert.equal(frame.running, false);
});

test("while its switch is off the effect draws one still frame instead", () => {
  const { effects, drawn } = registriesWithDrizzle();
  let on = false;
  const frame = new FrameScheduler({ request: () => 1, cancel: () => {}, now: () => 0, enabled: () => on, hidden: () => false });
  const table = engine(effects, frame);
  table.apply({ kind: "drizzle" });
  assert.deepEqual(drawn, ["still"]);
  assert.equal(frame.running, false);
  on = true;
  frame.wake();
  assert.equal(frame.running, true);
});
