// The declarative dice spec in the browser (diceSpec.js, SPEC §8.5): the vectors the server's
// dice_spec runs too (protocol/conformance/dice/v1.json), and the caps.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const { MAX_EXPLOSIONS, evaluate, parse, roll } = await import("../../static/table/js/diceSpec.js");

const here = dirname(fileURLToPath(import.meta.url));
const vectors = JSON.parse(readFileSync(join(here, "..", "..", "..", "..", "protocol", "conformance", "dice", "v1.json"), "utf8"));

/** A random source that gives these faces in turn, for dice of `sides`. */
function draws(faces) {
  const left = [...faces];
  const random = (/** @type {number} */ sides) => {
    const value = left.shift();
    assert.ok(value !== undefined, "the vector gives too few faces");
    return (value - 1 + 0.5) / sides;
  };
  return { left, random };
}

test("the shared vectors roll as the server's interpreter rolls them", () => {
  for (const vector of vectors.rolls) {
    if (vector.error) {
      assert.throws(() => parse(vector.spec, vector.expression), RangeError, vector.name);
      continue;
    }
    const plan = parse(vector.spec, vector.expression);
    const source = draws(vector.draws);
    const result = evaluate(vector.spec, plan, () => source.random(plan.sides));
    assert.deepEqual(source.left, [], `${vector.name}: the vector gives more faces`);
    const expected = vector.result;
    assert.equal(result.total, expected.total, vector.name);
    assert.deepEqual(result.dice.map((face) => [face.sides, face.value, face.exploded]), expected.dice, vector.name);
    assert.deepEqual(result.classes, expected.classes, vector.name);
    assert.deepEqual(result.summary, expected.summary ?? null, vector.name);
    assert.equal(result.detail.modifier, expected.modifier, vector.name);
    assert.deepEqual(result.detail.dropped, expected.dropped, vector.name);
    assert.equal(result.expression, vector.expression.trim(), vector.name);
  }
});

test("a roll draws a bounded number of faces, odd input is refused quickly", () => {
  const result = roll({ explode: true }, "100d2", () => 0.99);
  assert.equal(result?.dice.length, 100 * (MAX_EXPLOSIONS + 1));
  for (const text of ["2d6" + "+1".repeat(99), "2d6" + " ".repeat(20000) + "x", "1".repeat(20000), "@a", null, 42]) {
    const started = performance.now();
    assert.equal(roll({ rolls: { a: { expression: "@a" } } }, /** @type {any} */ (text)), null);
    assert.ok(performance.now() - started < 50);
  }
});
