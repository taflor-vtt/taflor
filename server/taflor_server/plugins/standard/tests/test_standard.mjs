// standard, the standard dice system (SPEC §7.16 row 7, §8.5): a system plugin of one manifest, no
// code. Its `dice` is the plain declarative spec, so the browser rolls `NdS±M` with the suffixes a
// roll names, as the server's dice_spec does, with no classes and no initiative of its own.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);
const vectors = JSON.parse(readFileSync(join(dir, "..", "..", "..", "..", "protocol", "conformance", "dice", "v1.json"), "utf8"));

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { DEFAULT_DICE_SYSTEM, diceSystem, initiativeSpec, rollExpression } = await import("../../../static/table/js/diceSystems.js");

/** A random source that gives the faces `[sides, value, exploded]` in turn. */
function draws(/** @type {[number, number, boolean][]} */ faces) {
  const left = [...faces];
  const random = () => {
    const face = left.shift();
    assert.ok(face !== undefined, "the vector gives too few faces");
    return (face[1] - 0.5) / face[0];
  };
  return { left, random };
}

test("the manifest is a valid system with the plain dice spec and no code", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "system");
  assert.equal(manifest.entry, undefined, "the standard system runs no code");
  assert.equal(manifest.frames, undefined, "and has no sheet pages");
  assert.deepEqual(manifest.dice, {}, "no classes, named rolls, explode or success for every roll");
  assert.equal(manifest.contributes, undefined);
});

test("mounted, it registers nothing, and the browser rolls by its spec as the server does", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assert.equal(mounted.state, "active");
    const bundled = { ...manifest, bundled: true };
    assertRegisteredAsDeclared(registries, bundled);
    assertOwnNamespace({ registries, calls: mounted.sync.calls }, bundled);
    // No code registers `standard:standard`, so the browser reads the declarative spec.
    assert.equal(DEFAULT_DICE_SYSTEM, `${manifest.id}:standard`);
    assert.equal(diceSystem(), null);
    // The shared vectors of the plain spec: sums, modifiers, `!`, `kh`/`kl`, `>=`, and what is
    // no roll.
    const plain = vectors.rolls.filter((/** @type {any} */ vector) => JSON.stringify(vector.spec) === "{}");
    assert.ok(plain.length >= 20);
    for (const vector of plain) {
      if (vector.error) {
        assert.equal(rollExpression(vector.expression, Math.random, manifest.dice), null, vector.name);
        continue;
      }
      const source = draws(vector.result.dice);
      const result = rollExpression(vector.expression, source.random, manifest.dice);
      assert.deepEqual(source.left, [], `${vector.name}: the vector gives more faces`);
      assert.equal(result?.total, vector.result.total, vector.name);
      assert.deepEqual(result?.dice.map((face) => [face.sides, face.value, face.exploded]), vector.result.dice, vector.name);
      assert.deepEqual(result?.classes, [], `${vector.name}: no classes`);
      assert.equal(result?.summary, null, vector.name);
      assert.deepEqual(result?.detail.dropped, vector.result.dropped, vector.name);
    }
    // Initiative is entered by hand, unless a token's record brings its own.
    assert.equal(initiativeSpec(null), null);
    assert.equal(initiativeSpec(/** @type {any} */ ({ name: "Hob" })), null);
  } finally {
    await mounted.unmount();
  }
});
