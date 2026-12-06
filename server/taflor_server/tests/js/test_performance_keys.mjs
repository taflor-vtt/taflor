// The Performance tab's switches are the `performance` registry: the core's own keys keep their
// measured order and labels, and a plugin's keys join by cost.
import assert from "node:assert/strict";
import test from "node:test";

import { effectEnabled, effectsByCost, PERFORMANCE_EFFECTS, RANK } from "../../static/table/js/effectSettings.js";
import { t } from "../../static/table/js/i18n.js";
import { registries } from "../../static/table/js/plugins/registry.js";

const CORE_KEYS = PERFORMANCE_EFFECTS.map((effect) => effect.key);

test("the core registers its switches, each with labels and a rank per engine", () => {
  assert.deepEqual(
    registries.performance.ids().filter((key) => CORE_KEYS.includes(key)),
    CORE_KEYS,
  );
  for (const engine of ["blink", "gecko"]) assert.deepEqual([...RANK[engine]].sort(), [...CORE_KEYS].sort(), engine);
  for (const key of CORE_KEYS) {
    // t() answers the key itself when there is no label (i18n.js ENGLISH = labels.py, test_labels).
    assert.notEqual(t(/** @type {any} */ (`perf.${key}`)), `perf.${key}`, key);
    assert.notEqual(t(/** @type {any} */ (`perf.${key}.hint`)), `perf.${key}.hint`, key);
  }
  for (const cost of ["high", "medium", "low"]) assert.notEqual(t(/** @type {any} */ (`perf.cost.${cost}`)), `perf.cost.${cost}`);
});

test("most expensive first: the core's measured order per engine", () => {
  for (const engine of ["blink", "gecko"]) {
    assert.deepEqual(
      effectsByCost(engine).map((effect) => effect.key),
      RANK[engine],
      engine,
    );
  }
});

test("a plugin's switch joins by its cost, after the core's of the same cost", () => {
  const off = registries.performance.register("seagulls", { cost: { blink: "medium", gecko: "low" }, reduced: true }, "sea-pack");
  try {
    for (const engine of ["blink", "gecko"]) {
      const keys = effectsByCost(engine).map((effect) => effect.key);
      const costs = effectsByCost(engine).map((effect) => effect.cost[engine]);
      const at = keys.indexOf("seagulls");
      const cost = costs[at];
      assert.equal(costs.lastIndexOf(cost), at, `${engine}: last of its cost`);
    }
  } finally {
    off();
  }
});

test("a switch nobody registered is on unless switched off", () => {
  assert.equal(effectEnabled("never-registered"), true);
});
