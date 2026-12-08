// The builders the panels share (ui.js, storedFlag.js, i18n.js tOr, diceSystems.js rollExpression):
// what used to differ between the panels' own copies is a parameter now, and behaves as each did.
import assert from "node:assert/strict";
import test from "node:test";

/** As much of an element as the builders touch. */
class FakeElement {
  constructor(tag) {
    this.tagName = tag;
    this.attributes = {};
    this.children = [];
    this.listeners = {};
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  append(...nodes) { this.children.push(...nodes); }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  get classList() { return { add: () => {} }; }
}
const storage = new Map();
globalThis.document = {
  activeElement: null,
  createElement: (tag) => new FakeElement(tag),
  createElementNS: (_ns, tag) => new FakeElement(tag),
  documentElement: { lang: "en" },
};
globalThis.window = {
  localStorage: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: (key) => storage.delete(key),
  },
};

const { button, element, field, iconButton, initials, setValue } = await import("../../static/table/js/ui.js");
const { readStoredFlag, writeStoredFlag } = await import("../../static/table/js/storedFlag.js");
const { tOr } = await import("../../static/table/js/i18n.js");
const { rollExpression, rollFields } = await import("../../static/table/js/diceSystems.js");

test("elements get a class, text, a title and an accessible name only when one is given", () => {
  assert.equal("className" in element("p"), false);
  assert.deepEqual([element("p", "a b").className, element("p", "a", "").textContent], ["a b", ""]);
  assert.equal(field("Name", element("input"), "").className, "table-panel__field");
  assert.equal(field("Name", element("input"), "is-wide").className, "table-panel__field is-wide");

  let clicks = 0;
  const plain = button("Save", () => clicks++);
  plain.listeners.click();
  assert.deepEqual([plain.type, plain.textContent, "className" in plain, "title" in plain, plain.attributes, clicks], ["button", "Save", false, false, {}, 1]);
  const sign = button("×", () => {}, "close", "Close");
  assert.deepEqual([sign.className, sign.title, sign.attributes], ["close", "Close", { "aria-label": "Close" }]);
  const icon = iconButton("cross", "Close", () => {}, "table-hud__icon");
  assert.deepEqual([icon.className, icon.title, icon.attributes["aria-label"], icon.children.length], ["table-hud__icon", "Close", "Close", 1]);
});

test("initials take two words and fall back for an empty name", () => {
  assert.deepEqual(
    [initials("Sir Aldric of Vane"), initials("  mara "), initials(""), initials(null), initials("   "), initials("", "★"), initials("Wren", "★")],
    ["SA", "M", "?", "?", "?", "★", "W"],
  );
});

test("initials leave out the owner in brackets and characters before a word's first letter", () => {
  assert.deepEqual(
    [
      initials("Späher (Petra-Janine von Hochenstolzen)"),
      initials("Stadtauto (Tilda"),
      initials('Piotr "Vlad" Vladimsolov'),
      initials("(Unbekannt)"),
      initials("- 7th Legion"),
      initials("(…)"),
    ],
    ["S", "S", "PV", "U", "7L", "?"],
  );
});

test("a control the user is editing keeps its value, except a select where asked", () => {
  const control = { type: "text", value: "old" };
  setValue(control, 5);
  assert.equal(control.value, "5");
  document.activeElement = control;
  setValue(control, "new");
  setValue(control, "new", true);
  assert.equal(control.value, "5");
  const choice = { type: "select-one", value: "a" };
  document.activeElement = choice;
  setValue(choice, "b");
  assert.equal(choice.value, "a");
  setValue(choice, "b", true);
  assert.equal(choice.value, "b");
  document.activeElement = null;
});

test("a stored switch keeps only what differs from its default", () => {
  // On by default (cursor sharing, add hidden, GM infos shown): off is "0".
  assert.equal(readStoredFlag("on", true), true);
  writeStoredFlag("on", false, true);
  assert.deepEqual([storage.get("on"), readStoredFlag("on", true)], ["0", false]);
  writeStoredFlag("on", true, true);
  assert.deepEqual([storage.has("on"), readStoredFlag("on", true)], [false, true]);
  // Off by default (the Inspector's sheet): on is "1", and an old "0" still reads as off.
  assert.equal(readStoredFlag("off", false), false);
  writeStoredFlag("off", true, false);
  assert.deepEqual([storage.get("off"), readStoredFlag("off", false)], ["1", true]);
  storage.set("off", "0");
  assert.equal(readStoredFlag("off", false), false);
  // Without storage the default is read and writing does not throw.
  const { localStorage } = window;
  window.localStorage = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() { throw new Error("denied"); } };
  writeStoredFlag("on", false, true);
  assert.deepEqual([readStoredFlag("on", true), readStoredFlag("off", false)], [true, false]);
  window.localStorage = localStorage;
});

test("a label built from data falls back when the key has none", () => {
  assert.deepEqual([tOr("dice.skin.no-such-skin", "No such skin"), tOr("status.offline", "?")], ["No such skin", "Offline"]);
});

test("without a dice system the browser rolls by the plain spec, as the server's standard does", () => {
  const faces = [0.999, 0, 0.5];
  const random = () => /** @type {number} */ (faces.shift());
  const result = rollExpression("3d6+2", random);
  assert.deepEqual(result, {
    expression: "3d6+2",
    dice: [{ sides: 6, value: 6, exploded: false }, { sides: 6, value: 1, exploded: false }, { sides: 6, value: 4, exploded: false }],
    total: 13,
    classes: [],
    detail: { modifier: 2 },
    ext: {},
    summary: null,
  });
  // The message fields are those of `dice.roll_message`.
  assert.deepEqual(rollFields(/** @type {any} */ (result)), {
    roll_string: "3d6+2",
    modifier: 2,
    total: 13,
    classes: [],
    dice: [{ value: 6, sides: 6, exploded: false }, { value: 1, sides: 6, exploded: false }, { value: 4, sides: 6, exploded: false }],
    ext: {},
    summary: null,
  });
  for (const bad of ["", "0d6", "101d6", "d1", "2d6+1d4"]) assert.equal(rollExpression(bad), null, bad);
});
