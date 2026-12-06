// A roll (protocol v2 `dice.rolled`, a RollResult) is shown as its dice system sent it: its faces
// are grouped by their `exploded` flags, never rebuilt as d6, and the system's `classes` class the
// roll. The core has no d6 rules (crit at 11, megacrit at 17, the minimum roll; D13), and the
// tray's events follow what was sent (diceResult.js, DiceTray._landed).
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ addEventListener() {}, removeEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) });
const { diceKinds, logDice, rolledDice, rollRank } = await import("../../static/table/js/diceResult.js");
const { DiceTray } = await import("../../static/table/js/DiceTray.js");

/** A `dice.rolled` as `dice.roll_message` sends it. */
const wire = (dice, extra = {}) => ({
  type: "dice.rolled", roll_id: "a1", roller: null, actor: null, by_user_id: 1, header: "", description: "",
  roll_string: "1d20", modifier: 0, total: dice.reduce((sum, face) => sum + face.value, 0), classes: [], dice,
  effects: { one: "glow", six: "glow", explode: "burst", crit: "glow", megacrit: "flash" }, ...extra,
});
const face = (value, sides = 20, exploded = false) => ({ value, sides, exploded });

test("a d20 showing 17 is one die of 17, not a d6 chain, and no megacrit", () => {
  const roll = wire([face(17)]);
  assert.deepEqual(rolledDice(roll), [{ value: 17, chain: [17], sides: 20 }]);
  assert.deepEqual(logDice(roll), [{ text: "17", kind: "plain", chain: "" }]);
  assert.equal(rollRank(roll), "plain");
});

test("exploded faces form one die with its chain, as the system sent them", () => {
  const roll = wire([face(6, 6, true), face(6, 6, true), face(2, 6), face(4, 6)], { roll_string: "2d6", classes: ["crit"] });
  assert.deepEqual(rolledDice(roll), [{ value: 14, chain: [6, 6, 2], sides: 6 }, { value: 4, chain: [4], sides: 6 }]);
  assert.deepEqual(logDice(roll).map(({ text, chain }) => [text, chain]), [["14", "6 + 6 + 2"], ["4", ""]]);
  // A trailing exploded face (a capped explosion) still closes its die.
  assert.deepEqual(rolledDice(wire([face(10, 10, true)])), [{ value: 10, chain: [10], sides: 10 }]);
});

test("the system's classes class the roll; its dice are plain", () => {
  const dice = (roll) => rolledDice(roll);
  for (const [classes, rank] of [[["megacrit", "crit"], "megacrit"], [["success", "crit"], "crit"], [["success"], "success"], [["fail"], "fail"], [["hit"], "plain"], [[], "plain"]]) {
    const roll = wire([face(11, 12), face(3, 12)], { classes });
    assert.equal(rollRank(roll), rank, classes.join());
    assert.deepEqual(diceKinds(roll, dice(roll)), ["plain", "plain"]);
  }
});

test("no d6 rules are left: a 6 + 6 + 5 without classes is plain, a 1 no fail", () => {
  const roll = wire([face(6, 6, true), face(6, 6, true), face(5, 6), face(1, 6)], { roll_string: "2d6" });
  assert.deepEqual(diceKinds(roll, rolledDice(roll)), ["plain", "plain"]);
  assert.equal(rollRank(roll), "plain");
  // An old entry's minimum roll or crit switch changes nothing.
  assert.equal(rollRank({ ...roll, minimum_roll: 5, can_crit: true }), "plain");
  // A face without flags is a die of its own, never split into a d6 chain.
  assert.deepEqual(rolledDice({ dice: [{ value: 9 }] }), [{ value: 9, chain: [9] }]);
  // A stored entry that names its chain keeps it, when the chain adds up.
  assert.deepEqual(rolledDice({ dice: [{ value: 11, chain: [6, 5] }, { value: 9, chain: [6, 5] }] }), [
    { value: 11, chain: [6, 5] },
    { value: 9, chain: [9] },
  ]);
});

/** What `_landed` plays and writes for a die of `payload` at `stage`. */
function landed(payload, stage) {
  const [rolled] = rolledDice(payload);
  const calls = [];
  const tray = {
    _effect: (_roll, _die, at, event) => calls.push(["effect", at, event]),
    _glow: () => {},
    _badge: (_roll, _die, text) => calls.push(["badge", text]),
  };
  const mesh = { userData: {} };
  const die = { rolled, meshes: rolled.chain.map(() => mesh), poses: [], badge: null };
  DiceTray.prototype._landed.call(tray, { payload }, die, stage);
  return calls;
}

test("the tray plays the events from what was sent, with no d6 crit, and badges a die that is no d6", () => {
  assert.deepEqual(landed(wire([face(17)]), 0), [["badge", "17"]]);
  assert.deepEqual(landed(wire([face(4)]), 0), [["badge", "4"]]);
  // A d6 of 6 + 5 is no crit by itself; the explosion glows and plays `six`.
  const d6 = wire([face(6, 6, true), face(5, 6)], { roll_string: "1d6" });
  assert.deepEqual(landed(d6, 0), [["effect", 0, "six"], ["badge", "6 + …"]]);
  assert.deepEqual(landed(d6, 1), [["badge", "6 + 5 = 11"]]);
  // Any face the system marks exploded plays `six`, a d10's 10 as well as a d20's 3.
  assert.deepEqual(landed(wire([face(10, 10, true), face(4, 10)]), 0), [["effect", 0, "six"], ["badge", "10 + …"]]);
  assert.deepEqual(landed(wire([face(3, 20, true), face(4, 20)]), 0), [["effect", 0, "six"], ["badge", "3 + …"]]);
  // A 6 that did not explode is no event; a first face of 1 is `one`, a later 1 is not.
  assert.deepEqual(landed(wire([face(6, 6)]), 0), []);
  assert.deepEqual(landed(wire([face(1, 6)]), 0), [["effect", 0, "one"]]);
  assert.deepEqual(landed(wire([face(6, 6, true), face(1, 6)]), 1), [["badge", "6 + 1 = 7"]]);
});
