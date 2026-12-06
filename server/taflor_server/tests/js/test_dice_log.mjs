// How the dice log writes a roll's dice (diceResult.js logDice): one number per die, an exploded
// die as its sum like the roll list of the character page, its single throws kept for the tooltip.
// A die is plain unless the system's plugin classes it through `dice.classify` (D13).
import assert from "node:assert/strict";
import test from "node:test";

import { diceKinds, dieClasses, logDice, rolledDice, rollRank } from "../../static/table/js/diceResult.js";
import { hooks } from "../../static/table/js/plugins/hooks.js";

/** A face as the server sends it (`RollResult.dice`). */
const face = (value, exploded = false, sides = 6) => ({ value, sides, exploded });
/** The faces of one die that exploded into `chain`. */
const die = (...chain) => chain.map((value, index) => face(value, index < chain.length - 1));
/** A dice log entry (`dice.roll_entry`) with these faces, as the server sends them. */
const entry = (faces, extra = {}) => ({
  roll_id: 1, at: 0, roller: "Nimriel", pet: null, header: "Bow", description: "", roll_string: "3d6",
  modifier: 0, total: faces.reduce((sum, one) => sum + one.value, 0), classes: [], dice: faces, ...extra,
});
const shown = (roll) => logDice(roll).map(({ text, kind, chain }) => [text, kind, chain]);

test("plain dice are their values; without a classify provider they stay plain", () => {
  assert.deepEqual(shown(entry([...die(5), ...die(4), ...die(1)])), [["5", "plain", ""], ["4", "plain", ""], ["1", "plain", ""]]);
});

test("a die that exploded is its sum, with its throws for the tooltip", () => {
  assert.deepEqual(shown(entry(die(6, 2))), [["8", "plain", "6 + 2"]]);
  assert.deepEqual(shown(entry(die(6, 6, 5))), [["17", "plain", "6 + 6 + 5"]]);
  // A d10 that exploded on its 10, as a system may send it.
  assert.deepEqual(shown(entry([face(10, true, 10), face(3, false, 10)], { roll_string: "1d10" })), [["13", "plain", "10 + 3"]]);
});

test("mixed rolls keep the dice in the server's order, a modifier stays out of the dice", () => {
  const roll = entry([...die(6, 6, 5), ...die(6, 2), ...die(5), ...die(3), ...die(1)], { roll_string: "5d6+2", modifier: 2 });
  assert.deepEqual(logDice(roll).map((one) => one.text), ["17", "8", "5", "3", "1"]);
});

test("the system's dice.classify provider classes each die, the best class wins", () => {
  const seen = [];
  // What a PhaseSix plugin would provide: its d6 rules, in the plugin.
  const off = hooks.provide(
    "dice.classify",
    (one, roll) => {
      seen.push([one.value, one.chain.length, roll.roll_id]);
      if (one.value >= 17) return ["megacrit", "crit", "success"];
      if (one.value >= 11) return ["crit", "success"];
      return one.value >= 5 ? ["success"] : ["fail", "glitch"];
    },
    "phasesix",
  );
  try {
    const roll = entry([...die(6, 6, 5), ...die(6, 5), ...die(5), ...die(1)]);
    assert.deepEqual(logDice(roll).map((one) => one.kind), ["megacrit", "crit", "success", "fail"]);
    assert.deepEqual(seen, [[17, 3, 1], [11, 2, 1], [5, 1, 1], [1, 1, 1]]);
    // A provider that answers no list leaves the die plain.
    off();
    hooks.provide("dice.classify", () => "crit", "phasesix");
    assert.deepEqual(logDice(entry(die(4))).map((one) => one.kind), ["plain"]);
  } finally {
    hooks.dropOwner("phasesix");
  }
  assert.deepEqual(logDice(entry(die(6, 5))).map((one) => one.kind), ["plain"]);
});

test("a dice.classify provider can't change the roll: it gets frozen copies, only its classes count", () => {
  const roll = entry([...die(6, 5), ...die(3)], { classes: ["success"] });
  const before = structuredClone(roll);
  const attempts = [];
  hooks.provide(
    "dice.classify",
    (one, given) => {
      for (const write of [
        () => (given.total = 999),
        () => given.classes.push("megacrit"),
        () => given.dice.sort((a, b) => a.value - b.value),
        () => (given.dice[0].value = 20),
        () => one.chain.push(6),
        () => (one.value = 99),
      ]) {
        try {
          write();
          attempts.push("written");
        } catch {
          attempts.push("refused");
        }
      }
      return ["crit"];
    },
    "phasesix",
  );
  try {
    assert.deepEqual(logDice(roll).map((one) => [one.text, one.kind, one.chain]), [["11", "crit", "6 + 5"], ["3", "crit", ""]]);
    assert.deepEqual(diceKinds(roll, rolledDice(roll)), ["crit", "crit"]);
    assert.deepEqual(dieClasses(rolledDice(roll)[0], roll), ["crit"]);
  } finally {
    hooks.dropOwner("phasesix");
  }
  assert.ok(attempts.length && attempts.every((one) => one === "refused"), attempts.join());
  // The entry, its total, classes and dice are as they were, and so is the roll's rank.
  assert.deepEqual(roll, before);
  assert.equal(rollRank(roll), "success");
});

test("a roll for a hidden token reads the same for players, and a roll without dice shows none", () => {
  const gm = entry([...die(6, 3), ...die(2)]);
  // The players' copy of `dice.rolled` drops only what would point at the hidden token.
  const players = { ...gm, type: "dice.rolled", actor: null, foe_token_id: null };
  assert.deepEqual(shown(players), shown(gm));
  assert.deepEqual(shown(entry([], { roll_string: "-1d6" })), []);
});

test("an old entry's dice with a chain keep it; without one they are never split into a d6 chain", () => {
  assert.deepEqual(shown(entry([{ value: 11, chain: [6, 5] }, { value: 9 }])), [["11", "plain", "6 + 5"], ["9", "plain", ""]]);
  assert.deepEqual(shown(entry([{ value: 10, chain: [10] }], { roll_string: "1d10" })), [["10", "plain", ""]]);
});
