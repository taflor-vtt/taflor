// The dice system's own data on a roll (`RollResult.ext`) and its `dice.summary` line (SPEC
// §7.10.2, §8.5): the line is plain text under the total on the tray's card and in the log,
// asked when the roll is shown (the reader's language), cut to a length; a provider that throws
// shows nothing and breaks nothing. Providers get frozen copies with the roll's ext, which
// browser rolls carry too when a system sends a valid one.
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
const { diceKinds, rolledDice, rollSummary, SUMMARY_MAX } = await import("../../static/table/js/diceResult.js");
const { hooks } = await import("../../static/table/js/plugins/hooks.js");
const { DiceTray } = await import("../../static/table/js/DiceTray.js");
const { DiceLog } = await import("../../static/table/js/DiceLog.js");
const { DEFAULT_DICE_SYSTEM, EXT_MAX_BYTES, rollExpression, rollFields } = await import("../../static/table/js/diceSystems.js");
const { registries } = await import("../../static/table/js/plugins/registry.js");

const EXT = { phasesix: { minimum: 5, can_crit: true } };
/** A `dice.rolled` as `dice.roll_message` sends it. */
const wire = (extra = {}) => ({
  type: "dice.rolled", roll_id: "a1", at: 1796480000000, roller: null, actor: null, color_user_id: 1, by_user_id: 1,
  header: "Attack", description: "", roll_string: "2d6", modifier: 0, total: 9, classes: ["success"],
  dice: [{ value: 6, sides: 6, exploded: false }, { value: 3, sides: 6, exploded: false }], ext: EXT,
  skin: "light", effects: {}, effect_tint: "event", player_color: null, ...extra,
});
/** What a PhaseSix plugin's summary would say, in the reader's language. */
let language = "en";
const successes = (/** @type {any} */ roll) => {
  const minimum = roll.ext?.phasesix?.minimum;
  if (!minimum) return null;
  const count = roll.dice.filter((/** @type {any} */ face) => face.value >= minimum).length;
  return language === "de" ? `Erfolge: ${count} (ab ${minimum})` : `Successes: ${count} (on ${minimum}+)`;
};

/** The tray's result card of `payload`, drawn into a fresh layer. */
function card(payload) {
  const layer = new Element("div");
  const tray = { layer, _rollerName: () => "", _placeCard() {} };
  DiceTray.prototype._showCard.call(tray, { payload, skin: "light" }, rolledDice(payload));
  return layer.children[0];
}

/** The log's row of `entry`. */
function logRow(entry) {
  return logWith(entry).rows.get(entry.roll_id);
}

/** A dice log with the live roll `entry`. */
function logWith(entry) {
  const log = new DiceLog({ root: new Element("div"), rolls: { page: () => new Promise(() => {}) } });
  log.setEnabled(true);
  log.addLive(entry);
  return log;
}

const summaryOf = (/** @type {any} */ node, name) => node.children.find((child) => child.classes.has(name));

test("without a provider there is no summary line", () => {
  assert.equal(rollSummary(wire()), null);
  assert.equal(summaryOf(card(wire()), "dice-card__summary"), undefined);
  assert.equal(summaryOf(logRow(wire()), "table-dice-log__summary"), undefined);
});

test("the provider's line shows under the total, in the language of the moment it is shown", (t) => {
  t.after(() => {
    hooks.dropOwner("phasesix");
    language = "en";
  });
  hooks.provide("dice.summary", successes, "phasesix");
  const shown = card(wire());
  const children = shown.children.map((child) => child.className);
  const line = summaryOf(shown, "dice-card__summary");
  assert.equal(line.textContent, "Successes: 1 (on 5+)");
  assert.ok(children.indexOf("dice-card__summary") === children.indexOf("dice-card__foot") + 1, `under the foot with the total: ${children}`);
  const row = logRow(wire({ roll_id: "b2" }));
  const rowLine = summaryOf(row, "table-dice-log__summary");
  assert.equal(rowLine.textContent, "Successes: 1 (on 5+)");
  assert.ok(row.children.indexOf(rowLine) > row.children.findIndex((child) => child.classes.has("table-dice-log__total")));
  // Another reader, another language: asked again when shown, nothing stored.
  language = "de";
  assert.equal(summaryOf(card(wire()), "dice-card__summary").textContent, "Erfolge: 1 (ab 5)");
  // A roll without the system's data has no line.
  assert.equal(summaryOf(card(wire({ ext: {} })), "dice-card__summary"), undefined);
  assert.equal(summaryOf(card(wire({ ext: null })), "dice-card__summary"), undefined, "a hidden token's roll");
});

test("the line is plain text, one line, cut to its length", (t) => {
  t.after(() => hooks.dropOwner("phasesix"));
  let text = "";
  hooks.provide("dice.summary", () => text, "phasesix");
  text = "<img src=x onerror=alert(1)> <b>bold</b>";
  const line = summaryOf(card(wire()), "dice-card__summary");
  assert.equal(line.textContent, text, "as text");
  assert.equal(line.children.length, 0, "no elements");
  text = "  two\n  lines \t here ";
  assert.equal(rollSummary(wire()), "two lines here");
  text = "x".repeat(SUMMARY_MAX + 50);
  const cut = rollSummary(wire());
  assert.equal([...(cut ?? "")].length, SUMMARY_MAX);
  assert.ok(cut?.endsWith("…"));
  text = "😀".repeat(SUMMARY_MAX + 1);
  assert.equal([...(rollSummary(wire()) ?? "")].length, SUMMARY_MAX, "by characters, not code units");
  for (const nothing of ["", "   ", null, undefined, 5, { text: "x" }]) {
    text = /** @type {any} */ (nothing);
    assert.equal(rollSummary(wire()), null, String(nothing));
  }
});

test("a provider that throws shows nothing and is reported; the card and the row still show", (t) => {
  /** @type {unknown[]} */
  const reported = [];
  const report = hooks.report;
  hooks.report = (error, where) => reported.push([String(error), where.hook, where.owner]);
  t.after(() => {
    hooks.report = report;
    hooks.dropOwner("phasesix");
  });
  hooks.provide("dice.summary", () => { throw new Error("broken"); }, "phasesix");
  hooks.provide("dice.classify", () => { throw new Error("broken too"); }, "phasesix");
  const shown = card(wire());
  assert.equal(summaryOf(shown, "dice-card__summary"), undefined);
  assert.ok(summaryOf(shown, "dice-card__foot"), "the card is there");
  assert.deepEqual(diceKinds(wire(), rolledDice(wire())), ["plain", "plain"], "dice stay plain");
  assert.ok(logRow(wire({ roll_id: "c3" })));
  assert.ok(reported.some((one) => JSON.stringify(one) === JSON.stringify(["Error: broken", "dice.summary", "phasesix"])), JSON.stringify(reported));
  assert.ok(reported.some(([, hook]) => hook === "dice.classify"));
});

test("providers get a frozen copy of the roll with its ext", (t) => {
  t.after(() => hooks.dropOwner("phasesix"));
  const roll = wire();
  const before = structuredClone(roll);
  /** @type {string[]} */
  const writes = [];
  const tryWrite = (/** @type {() => void} */ write) => {
    try {
      write();
      writes.push("written");
    } catch {
      writes.push("refused");
    }
  };
  hooks.provide("dice.summary", (/** @type {any} */ given) => {
    tryWrite(() => (given.ext.phasesix.minimum = 1));
    tryWrite(() => (given.ext.other = {}));
    tryWrite(() => (given.total = 0));
    return `${given.ext.phasesix.minimum}`;
  }, "phasesix");
  hooks.provide("dice.classify", (/** @type {any} */ _die, /** @type {any} */ given) => {
    tryWrite(() => (given.ext.phasesix.can_crit = false));
    return given.ext.phasesix.can_crit ? ["crit"] : [];
  }, "phasesix");
  assert.equal(rollSummary(roll), "5");
  assert.deepEqual(diceKinds(roll, rolledDice(roll)), ["crit", "crit"]);
  assert.deepEqual(writes, ["refused", "refused", "refused", "refused", "refused"]);
  assert.deepEqual(roll, before);
});

test("the log keeps a live roll's ext; browser rolls carry a system's valid ext", (t) => {
  const log = logWith(wire({ roll_id: "e5", skin: "dark" }));
  const [kept] = log.entries.values();
  assert.deepEqual(kept.ext, EXT);
  assert.equal("skin" in kept, false, "only the log's fields");

  // The browser rolls with its `standard` system: here one that sends ext.
  t.after(() => registries.registry("diceSystems").dropOwner("phasesix"));
  /** @type {unknown} */
  let ext = EXT;
  registries.registry("diceSystems").register(DEFAULT_DICE_SYSTEM, {
    label: "PhaseSix",
    parse: (/** @type {string} */ expression) => expression,
    evaluate: () => ({ expression: "2d6", dice: [{ sides: 6, value: 4, exploded: false }], total: 4, classes: [], ext }),
  }, "phasesix");
  const roll = () => rollExpression("2d6");
  assert.deepEqual(rollFields(/** @type {any} */ (roll())).ext, EXT);
  /** `levels` objects and lists, the outer one first (as `test_dice.test_ext_nests_at_most_sixteen_levels`). */
  const nested = (/** @type {number} */ levels) => {
    /** @type {unknown} */
    let value = 1;
    for (let level = 0; level < levels - 1; level += 1) value = level % 2 ? [value] : { k: value };
    return { s: value };
  };
  ext = nested(16);
  assert.deepEqual(rollFields(/** @type {any} */ (roll())).ext, nested(16));
  const circular = { s: /** @type {unknown[]} */ ([]) };
  circular.s.push(circular);
  for (const bad of [
    null, [], "x", { PhaseSix: 1 }, { phasesix: { big: "x".repeat(EXT_MAX_BYTES) } },
    // What JSON.stringify would quietly change and the server refuses.
    { s: Number.NaN }, { s: Infinity }, { s: undefined }, { s: [1, undefined] }, { s: () => 1 }, { s: new Date(0) },
    { s: new (class Thing {})() }, { s: [1, , 3] }, { s: 10n }, nested(17), nested(5000), circular,
  ]) {
    ext = bad;
    assert.deepEqual(rollFields(/** @type {any} */ (roll())).ext, {}, String(Object.values(bad ?? {})[0]).slice(0, 40));
  }
});

test("a declarative system's class label is the line, in the page's language, unless a provider has one (SPEC §8.5)", async (t) => {
  const { readFileSync } = await import("node:fs");
  const { evaluate, parse } = await import("../../static/table/js/diceSpec.js");
  // The PbtA example system: 2d6, a miss up to 6, a weak hit 7 to 9, a strong hit from 10.
  const manifest = JSON.parse(readFileSync(new URL("../../../../docs/examples/plugins/pbta-system/table-plugin.json", import.meta.url), "utf8"));
  const roll = (/** @type {number[]} */ faces) => {
    const draws = faces.map((face) => (face - 1) / 6);
    const result = /** @type {any} */ (evaluate(manifest.dice, parse(manifest.dice, "2d6"), () => /** @type {number} */ (draws.shift())));
    return wire({ roll_id: faces.join("-"), total: result.total, classes: result.classes, summary: result.summary, ext: {} });
  };
  const lang = document.documentElement.lang;
  t.after(() => {
    document.documentElement.lang = lang;
    hooks.dropOwner("pbta");
  });
  document.documentElement.lang = "en";
  const lines = [[1, 2], [3, 4], [6, 6]].map((faces) => {
    const payload = roll(faces);
    return [summaryOf(card(payload), "dice-card__summary")?.textContent, summaryOf(logRow(payload), "table-dice-log__summary")?.textContent];
  });
  assert.deepEqual(lines, [["Miss", "Miss"], ["Weak hit, at a cost", "Weak hit, at a cost"], ["Strong hit", "Strong hit"]]);
  document.documentElement.lang = "de-AT";
  assert.equal(rollSummary(roll([5, 5])), "Voller Erfolg", "the base language");
  document.documentElement.lang = "fr";
  assert.equal(rollSummary(roll([1, 1])), "Miss", "else English");
  // A system plugin's provider still has the say; with nothing to say, the label shows.
  let own = /** @type {string | null} */ ("Mark XP");
  hooks.provide("dice.summary", () => own, "pbta");
  assert.equal(rollSummary(roll([1, 1])), "Mark XP");
  own = null;
  assert.equal(rollSummary(roll([1, 1])), "Miss");
  // Rolls from older servers and host systems have none.
  hooks.dropOwner("pbta");
  assert.equal(rollSummary(wire({ summary: undefined })), null);
  assert.equal(rollSummary(wire({ summary: { de: "nur Deutsch" } })), null);
});

test("a blank label text breaks no browser roll: the others stay, none without English", async () => {
  const { summary } = await import("../../static/table/js/diceSpec.js");
  const spec = (/** @type {Record<string, unknown>} */ label) => ({ classes: [{ name: "hit", total: { min: 2 }, label }] });
  assert.deepEqual(summary(spec({ en: "Hit", de: "  ", "Not a language": "x" }), 5), { en: "Hit" });
  assert.equal(summary(spec({ en: " \n ", de: "Treffer" }), 5), null);
  assert.equal(summary(spec({ en: "Hit" }), 1), null, "no class holds");
});
