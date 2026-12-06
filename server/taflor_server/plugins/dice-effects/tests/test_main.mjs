// The dice-effects plugin's own tests, through @taflor/testkit (SPEC §7.15).
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";
import { EFFECTS, GROUPS } from "../effects.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");

test("the manifest is valid and declares every effect and group it registers, and its stylesheet", () => {
  const manifest = readManifest(dir);
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.deepEqual(manifest.contributes.diceEffects, Object.keys(EFFECTS));
  assert.deepEqual(manifest.contributes.groups, GROUPS.map(([group]) => `dice-${group}`));
  assert.deepEqual(manifest.styles, ["effects.css"]);
  assert.deepEqual(GROUPS.flatMap(([, names]) => names).sort(), Object.keys(EFFECTS).sort(), "every effect is in one group");
});

test("it registers its effects and groups as dice-effects:<name>, group by group, and the groups in order", async () => {
  const mounted = await mountPlugin(readManifest(dir), { dir, bundled: true });
  const manifest = { ...readManifest(dir), bundled: true };
  assertRegisteredAsDeclared(mounted.registry, manifest);
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, manifest);
  const effects = mounted.registry.registry("diceEffects");
  const own = effects.list().filter((entry) => entry.owner === "dice-effects");
  assert.deepEqual(
    own.map((entry) => entry.id),
    GROUPS.flatMap(([, names]) => names.map((name) => `dice-effects:${name}`)),
  );
  assert.deepEqual(
    GROUPS.map(([group]) => mounted.registry.groups.get(`dice-effects:dice-${group}`)),
    GROUPS.map(([group], order) => ({ label: `dice.effectGroup.${group}`, order })),
  );
  assert.equal(mounted.registry.groups.has("dice-light"), false, "a bare group is the core's");
  for (const { id, def } of own) {
    const name = id.slice("dice-effects:".length);
    assert.equal(def.label, `dice.effect.${name}`);
    assert.equal(def.play, EFFECTS[name]);
    assert.ok(GROUPS.some(([group, names]) => def.group === `dice-effects:dice-${group}` && names.includes(name)), `${id} is in its group`);
  }
  await mounted.unmount();
  assert.equal(effects.list().filter((entry) => entry.owner === "dice-effects").length, 0);
});

test("a reduced effect falls back to a still glow", (t) => {
  const calls = [];
  const element = () => ({ style: {}, dataset: {}, animate: () => ({ finished: Promise.resolve() }), remove() {} });
  const page = globalThis.document;
  globalThis.document = /** @type {any} */ ({ createElement: element });
  t.after(() => (globalThis.document = page));
  const context = {
    event: "six",
    layer: { append() {} },
    shakeTarget: { animate: () => calls.push("shake") },
    x: 10,
    y: 10,
    size: 40,
    color: "#f2c14e",
    tinted: false,
    reduced: true,
    glowDie: (intensity, ms) => calls.push(["glow", intensity, ms]),
  };
  EFFECTS.lightning(context);
  EFFECTS.shake(context);
  assert.deepEqual(calls, [["glow", 1.2, 900], ["glow", 1.2, 900]]);
});
