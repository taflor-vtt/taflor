// The order of a roll's dice on the tray's card and in the dice log (diceResult.js `sortedDice`):
// highest first, as PhaseSix's table showed them, each term of the roll on its own, an exploded
// die as a whole by its sum. The 3D dice keep the order they were thrown in.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
// The log inserts its rows in order.
Element.prototype.insertBefore ??= function insertBefore(/** @type {any} */ child, /** @type {any} */ next) {
  child.parentElement = this;
  const index = next ? this.children.indexOf(next) : -1;
  if (index < 0) this.children.push(child);
  else this.children.splice(index, 0, child);
};
globalThis.window.matchMedia ??= () => ({ matches: false, addEventListener() {} });
const { logDice, rolledDice, sortedDice } = await import("../../static/table/js/diceResult.js");
const { hooks } = await import("../../static/table/js/plugins/hooks.js");
const { DiceTray } = await import("../../static/table/js/DiceTray.js");
const { DiceLog } = await import("../../static/table/js/DiceLog.js");

/** A face as the server sends it. */
const face = (value, sides = 6, exploded = false) => ({ value, sides, exploded });
/** A `dice.rolled` with these faces, as `dice.roll_message` sends it. */
const wire = (faces, extra = {}) => ({
  type: "dice.rolled", roll_id: "a1", at: 1796480000000, roller: null, actor: null, color_user_id: 1, by_user_id: 1,
  header: "Attack", description: "", roll_string: "5d6", modifier: 0, total: 0, classes: [], dice: faces, ext: {},
  skin: "light", effects: {}, effect_tint: "event", player_color: null, ...extra,
});
const values = (/** @type {any[]} */ dice) => dice.map((die) => die.value);

/** The chips of the tray's result card of `payload`: their text and tooltip. */
function chips(payload) {
  const layer = new Element("div");
  const tray = { layer, _rollerName: () => "", _placeCard() {} };
  const thrown = rolledDice(payload);
  const before = values(thrown);
  DiceTray.prototype._showCard.call(tray, { payload, skin: "light" }, thrown);
  assert.deepEqual(values(thrown), before, "the card leaves the thrown dice in their order");
  const row = layer.children[0].children.find((/** @type {any} */ child) => child.classes.has("dice-card__dice"));
  return row.children.map((/** @type {any} */ chip) => [chip.textContent, chip.title || "", chip.className]);
}

/** The dice of the log's row of `entry`, as the row writes them. */
function logged(entry) {
  const log = new DiceLog({ root: new Element("div"), rolls: { page: () => new Promise(() => {}) } });
  log.setEnabled(true);
  log.addLive(entry);
  const row = log.rows.get(entry.roll_id);
  const detail = row.children.find((/** @type {any} */ child) => child.classes.has("table-dice-log__detail"));
  return detail.textContent.replace(/ \([^)]*\)/g, "");
}

test("highest first, an exploded die by its sum, equal values in the order thrown", () => {
  const dice = rolledDice({ dice: [face(2), face(6, 6, true), face(3), face(5), face(6, 6, true), face(6, 6, true), face(1), face(5)] });
  assert.deepEqual(dice.map((die) => die.chain), [[2], [6, 3], [5], [6, 6, 1], [5]]);
  const sorted = sortedDice(dice);
  assert.deepEqual(sorted.map((die) => die.chain), [[6, 6, 1], [6, 3], [5], [5], [2]]);
  // The two 5s keep their order: the first thrown stays first.
  assert.equal(sorted[2], dice[2]);
  assert.equal(sorted[3], dice[4]);
  assert.deepEqual(values(dice), [2, 9, 5, 13, 5], "a new list: the thrown order stays");
  assert.deepEqual(sortedDice([]), []);
});

test("each term of a mixed roll is sorted on its own, the terms keep their order", () => {
  const dice = rolledDice({ dice: [face(2), face(5), face(4), face(7, 20), face(19, 20), face(3, 8)] });
  assert.deepEqual(values(sortedDice(dice)), [5, 4, 2, 19, 7, 3]);
  // A log entry stored before the faces carried sides: one run, sorted.
  const stored = rolledDice({ dice: [{ value: 4 }, { value: 11, chain: [6, 5] }, { value: 1 }] });
  assert.deepEqual(values(sortedDice(stored)), [11, 4, 1]);
});

test("the tray's card shows the dice highest first, each with its own throws and class", (t) => {
  // A system that classes a die by its value: the class follows its die, wherever it goes.
  hooks.provide("dice.classify", (die) => (die.value >= 11 ? ["crit"] : die.value >= 5 ? ["success"] : ["fail"]), "order-test");
  t.after(() => hooks.dropOwner("order-test"));
  const payload = wire([face(2), face(6, 6, true), face(5), face(4), face(6, 6, true), face(6, 6, true), face(3)], { roll_string: "4d6!" });
  assert.deepEqual(chips(payload), [
    ["15", "6 + 6 + 3", "dice-chip is-crit"],
    ["11", "6 + 5", "dice-chip is-crit"],
    ["4", "", "dice-chip is-fail"],
    ["2", "", "dice-chip is-fail"],
  ]);
});

test("the dice log lists them in the card's order", () => {
  const entry = wire([face(1), face(4), face(6, 6, true), face(2), face(3), face(11, 20), face(17, 20)], { roll_string: "4d6!+2d20" });
  assert.equal(logged(entry), "4d6!+2d20 · 8, 4, 3, 1, 17, 11");
  assert.deepEqual(logDice(entry).map((die) => [die.text, die.chain]), [["8", "6 + 2"], ["4", ""], ["3", ""], ["1", ""], ["17", ""], ["11", ""]]);
});

test("a keep roll shows all its dice, highest first, and its total as the system counted it", () => {
  // 4d6kh3: the server drops the lowest die from the total and sends every face.
  const entry = wire([face(3), face(5), face(1), face(6)], { roll_string: "4d6kh3", total: 14 });
  assert.equal(logged(entry), "4d6kh3 · 6, 5, 3, 1");
  assert.deepEqual(chips(entry).map(([text]) => text), ["6", "5", "3", "1"]);
});
