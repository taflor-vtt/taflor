// The dice log's roll field (DR-1 to DR-3, SPEC §8.5, since 0.12.0): reading "2d6+1 Go aggro",
// checking it as the server reads rolls, the game's named rolls, the last ten rolls per game,
// rolling for the selected token, real dice, and the log that builds the field when it opens.
import assert from "node:assert/strict";
import test from "node:test";

/** Just enough DOM: elements with children, attributes and listeners that tests can fire. */
class Element {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.parent = null;
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.value = "";
    this._text = "";
    this.attributes = {};
    this.listeners = {};
    this.focused = false;
    this.classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => this.classes.add(name)),
      remove: (...names) => names.forEach((name) => this.classes.delete(name)),
      toggle: (name, on) => (on ? this.classes.add(name) : this.classes.delete(name)),
      contains: (name) => this.classes.has(name),
    };
    this.style = { setProperty() {} };
  }
  set className(value) { this.classes = new Set(String(value).split(" ").filter(Boolean)); }
  get className() { return [...this.classes].join(" "); }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  append(...children) {
    for (const child of children) {
      const node = typeof child === "string" ? { textContent: child } : child;
      node.parent = this;
      this.children.push(node);
    }
  }
  replaceChildren(...children) { this.children = []; this._text = ""; this.append(...children); }
  remove() { this.parent?.children.splice(this.parent.children.indexOf(this), 1); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  focus() { this.focused = true; }
  /** Fire `type` at this element: its listeners, then its parents' (bubbling). */
  fire(type, extra = {}) {
    const event = { type, defaultPrevented: false, isComposing: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, ...extra };
    for (let node = this; node && !event.stopped; node = node.parent) for (const listener of node.listeners?.[type] ?? []) listener(event);
    return event;
  }
  /** All descendants with a class. */
  find(name) {
    const found = [];
    const walk = (node) => {
      for (const child of node.children ?? []) {
        if (child.classes?.has(name)) found.push(child);
        walk(child);
      }
    };
    walk(this);
    return found;
  }
}

globalThis.document = { createElement: (tag) => new Element(tag), createElementNS: (_ns, tag) => new Element(tag), documentElement: { lang: "en" } };
const { canRoll, namedRolls, readDiceConfig, recentRolls, rememberRoll, RECENT_MAX, splitRoll } = await import("../../static/table/js/diceRolls.js");
const { DiceRoller } = await import("../../static/table/js/DiceRoller.js");
const { DiceLog } = await import("../../static/table/js/DiceLog.js");

/** A `Storage` in memory. */
function memoryStorage() {
  const items = new Map();
  return { items, getItem: (key) => items.get(key) ?? null, setItem: (key, value) => items.set(key, String(value)) };
}

const SPEC = {
  explode: false,
  rolls: {
    act: { expression: "2d6", label: { en: "Act", de: "Handeln" } },
    check: { expression: "d20" },
  },
};
const dice = (extra = {}) => readDiceConfig({ roller: true, manualRolls: "none", game: "7", notation: "spec", spec: SPEC, ...extra });

test("a typed roll is its dice and modifiers, the words after it its label", () => {
  assert.deepEqual(splitRoll("2d6+1 Go aggro"), { expression: "2d6+1", label: "Go aggro" });
  assert.deepEqual(splitRoll("  2d6 + 1   Go   aggro "), { expression: "2d6 + 1", label: "Go aggro" });
  assert.deepEqual(splitRoll("4d6 kh3 Strength"), { expression: "4d6 kh3", label: "Strength" });
  assert.deepEqual(splitRoll("6d10 >= 8 Soak"), { expression: "6d10 >= 8", label: "Soak" });
  assert.deepEqual(splitRoll("@act -1"), { expression: "@act -1", label: "" });
  assert.deepEqual(splitRoll("d20"), { expression: "d20", label: "" });
  assert.deepEqual(splitRoll("   "), { expression: "", label: "" });
  // A label is cut to what `roll` takes.
  assert.equal(splitRoll(`d6 ${"x".repeat(300)}`).label.length, 200);
});

test("a roll is checked as the server reads it: by the spec, the core's NdS±M, or not at all", () => {
  const spec = dice();
  for (const ok of ["2d6+1", "d20", "3w6", "4d6kh3", "2d6!", "6d10>=8", "@act", "@act+1", "2d6 + 1"]) assert.equal(canRoll(ok, spec), true, ok);
  for (const bad of ["2x6", "d1", "@nope", "101d6", "", "2d6+", "1 0d6", "x".repeat(201)]) assert.equal(canRoll(bad, spec), false, bad);
  const standard = dice({ notation: "standard" });
  assert.equal(canRoll("3d6-2", standard), true);
  assert.equal(canRoll("w20", standard), true);
  for (const bad of ["4d6kh3", "2d6!", "@act", "0d6", "101d6", "d1"]) assert.equal(canRoll(bad, standard), false, bad);
  // A host's own dice system: only the server knows.
  assert.equal(canRoll("whatever", dice({ notation: "host" })), true);
  assert.equal(canRoll("", dice({ notation: "host" })), false);
});

test("the page config's host.dice is read with safe defaults", () => {
  assert.equal(readDiceConfig(null), null);
  assert.equal(readDiceConfig([]), null);
  assert.deepEqual(readDiceConfig({ roller: "yes", manualRolls: "some", notation: "dice", game: 7 }), {
    roller: false, manualRolls: "none", game: "", notation: "host",
  });
  assert.deepEqual(dice().spec, SPEC);
  assert.equal("spec" in dice({ notation: "standard" }), false);
});

test("the game's named rolls become buttons in the user's language", () => {
  assert.deepEqual(namedRolls(dice(), "de"), [
    { name: "act", label: "Handeln", expression: "@act" },
    { name: "check", label: "check", expression: "@check" },
  ]);
  assert.deepEqual(namedRolls(dice(), "fr-CA").map((roll) => roll.label), ["Act", "check"]);
  assert.deepEqual(namedRolls(dice({ notation: "standard" }), "en"), []);
});

test("the last rolls are kept per game: newest first, no twins, at most ten", () => {
  const storage = memoryStorage();
  assert.deepEqual(recentRolls("7", storage), []);
  for (let index = 0; index < 12; index++) rememberRoll("7", { expression: `d${index + 2}`, label: "" }, storage);
  rememberRoll("7", { expression: "d5", label: "" }, storage);
  const list = recentRolls("7", storage);
  assert.equal(list.length, RECENT_MAX);
  assert.deepEqual(list.slice(0, 3).map((roll) => roll.expression), ["d5", "d13", "d12"]);
  assert.equal(list.filter((roll) => roll.expression === "d5").length, 1);
  // Another game has its own; a broken entry reads as none.
  assert.deepEqual(recentRolls("8", storage), []);
  storage.setItem("table:dice-rolls:8", "{broken");
  assert.deepEqual(recentRolls("8", storage), []);
  storage.setItem("table:dice-rolls:8", JSON.stringify([{ expression: 3 }, { expression: "d6", label: 4 }]));
  assert.deepEqual(recentRolls("8", storage), [{ expression: "d6", label: "" }]);
});

/** A roll field whose rolls are recorded, answered by `answers` in turn (null: went through). */
function roller({ config = dice(), answers = [], target = null } = {}) {
  const sent = [];
  const storage = memoryStorage();
  const field = new DiceRoller({
    dice: config,
    lang: "en",
    storage,
    target: () => target,
    roll: async (request) => {
      sent.push(request);
      return answers.shift() ?? null;
    },
  });
  return { field, sent, storage };
}
const flush = () => new Promise((resolve) => setImmediate(resolve));
const type = (field, text) => {
  field.input.value = text;
  field.input.fire("input");
};
const submit = async (field) => {
  field.form.fire("submit");
  await flush();
};

test("Roll sends what was typed, clears the field and keeps it among the last rolls", async () => {
  const { field, sent } = roller();
  type(field, "2d6+1 Go aggro");
  assert.equal(field.input.getAttribute("aria-invalid"), "false");
  await submit(field);
  assert.deepEqual(sent, [{ expression: "2d6+1", label: "Go aggro" }]);
  assert.equal(field.input.value, "");
  assert.deepEqual(field.recent.children.map((chip) => chip.textContent), ["2d6+1 Go aggro"]);
  // A click puts a last roll back in the field, a double click rolls it.
  field.recent.children[0].fire("click");
  assert.equal(field.input.value, "2d6+1 Go aggro");
  field.recent.children[0].fire("dblclick");
  await flush();
  assert.deepEqual(sent.at(-1), { expression: "2d6+1", label: "Go aggro" });
});

test("a roll the game can't read is not sent; the hint says so", async () => {
  const { field, sent } = roller();
  type(field, "2x6 Sneak");
  assert.equal(field.input.getAttribute("aria-invalid"), "true");
  assert.match(field.hint.textContent, /can't read this roll/);
  await submit(field);
  assert.deepEqual(sent, []);
  // An empty field says nothing while typing, but Roll on it does.
  type(field, "");
  assert.equal(field.hint.textContent, "");
  await submit(field);
  assert.deepEqual(sent, []);
  assert.match(field.hint.textContent, /can't read/);
});

test("a refusal shows in the hint, keeps the field and joins no last rolls", async () => {
  const { field, sent } = roller({ config: dice({ notation: "host" }), answers: ["this cannot be rolled"] });
  type(field, "3d6+2 Sneak");
  await submit(field);
  assert.equal(sent.length, 1);
  assert.equal(field.hint.textContent, "this cannot be rolled");
  assert.equal(field.input.value, "3d6+2 Sneak");
  assert.equal(field.recent.hidden, true);
});

test("one roll at a time: a held Enter sends one", async () => {
  let release;
  const sent = [];
  const field = new DiceRoller({
    dice: dice(), lang: "en", storage: memoryStorage(),
    roll: (request) => {
      sent.push(request);
      return new Promise((resolve) => (release = resolve));
    },
  });
  type(field, "d20");
  field.form.fire("submit");
  field.form.fire("submit");
  assert.equal(field.button.disabled, true);
  assert.equal(sent.length, 1);
  release(null);
  await flush();
  assert.equal(field.button.disabled, false);
});

test("the game's named rolls roll at once, labelled, and are not kept as typed rolls", async () => {
  const { field, sent } = roller();
  const chips = field.named.children;
  assert.deepEqual(chips.map((chip) => chip.textContent), ["Act", "check"]);
  chips[0].fire("click");
  await flush();
  assert.deepEqual(sent, [{ expression: "@act", label: "Act" }]);
  assert.equal(field.recent.hidden, true);
  // The help names one as an example.
  assert.match(field.help.textContent, /@act/);
  assert.equal(roller({ config: dice({ notation: "standard" }) }).field.named.hidden, true);
});

test("DR-2: with a token of theirs selected the roll is for its character, unless as myself", async () => {
  const target = { name: "Dremmer", actor: { provider: "host", kind: "character", id: "7" }, token: "tok-1" };
  const { field, sent } = roller({ target });
  assert.equal(field.forLine.hidden, false);
  assert.equal(field.forName.textContent, "For Dremmer");
  type(field, "d20 Stealth");
  await submit(field);
  assert.deepEqual(sent.at(-1), { expression: "d20", label: "Stealth", actor: target.actor, token: "tok-1" });
  field.asMe.checked = true;
  type(field, "d20");
  await submit(field);
  assert.deepEqual(sent.at(-1), { expression: "d20", label: "" });
  // Nobody selected: the user's own roll, no line.
  assert.equal(roller().field.forLine.hidden, true);
});

test("DR-3: a game that rolls real dice gets a line instead of the field", () => {
  const { field } = roller({ config: dice({ manualRolls: "all" }) });
  assert.equal(field.input, null);
  assert.match(field.element.textContent, /real dice/);
  // Initiative by hand changes nothing here.
  assert.notEqual(roller({ config: dice({ manualRolls: "initiative" }) }).field.input, null);
});

test("the dice log builds its field when it first opens; T opens it with the cursor in it, Escape closes it", async () => {
  const root = new Element("div");
  let built = 0;
  let escaped = 0;
  const log = new DiceLog({
    root,
    rolls: { page: async () => ({ records: [], cursor: null }) },
    onEscape: () => escaped++,
    roller: () => {
      built++;
      return new DiceRoller({ dice: dice(), lang: "en", storage: memoryStorage(), roll: async () => null });
    },
  });
  // Nothing before the log is enabled (the socket's state) and opened.
  assert.equal(log.openRoller(), false);
  log.setEnabled(true);
  assert.equal(built, 0);
  assert.equal(log.openRoller(), true);
  assert.equal(built, 1);
  assert.equal(log.open, true);
  assert.equal(log.roller.input.focused, true);
  log.setOpen(false);
  log.setOpen(true);
  assert.equal(built, 1, "built once");
  // Escape in the field closes the log; the table takes the focus (onEscape).
  const event = log.roller.input.fire("keydown", { key: "Escape" });
  assert.equal(event.defaultPrevented, true);
  assert.equal(log.open, false);
  assert.equal(escaped, 1);
  await flush();
});

test("a log without the host's switch has no field and T is not its key", () => {
  const log = new DiceLog({ root: new Element("div"), rolls: { page: async () => ({ records: [], cursor: null }) } });
  log.setEnabled(true);
  assert.equal(log.hasRoller, false);
  assert.equal(log.openRoller(), false);
  log.setOpen(true);
  assert.equal(log.element.find("table-dice-roller").length, 0);
});

const { Table } = await import("../../static/table/js/Table.js");

test("the table sends the field's roll on the socket and gives back a refusal's words", async () => {
  const sent = [];
  const answering = (answer) => ({ sync: { request: async (message) => (sent.push(message), typeof answer === "function" ? answer() : answer) } });
  const request = { expression: "d20", label: "Stealth" };
  assert.equal(await Table.prototype.sendRoll.call(answering({ type: "dice.rolled" }), request), null);
  assert.deepEqual(sent[0], { type: "roll", expression: "d20", label: "Stealth" });
  assert.equal(await Table.prototype.sendRoll.call(answering({ type: "error", message: "Not so fast" }), request), "Not so fast");
  const lost = await Table.prototype.sendRoll.call(answering(() => { throw new Error("no answer"); }), request);
  assert.match(lost, /didn't go through/);
  // An offline table rolls in the browser.
  const rolled = [];
  assert.equal(await Table.prototype.sendRoll.call({ sync: { roll: (one) => rolled.push(one) } }, request), null);
  assert.deepEqual(rolled, [request]);
});

test("the field rolls for the one selected token whose sheet the user may open", () => {
  const token = { id: "tok-1", kind: "token", data: { name: "Dremmer", source: { provider: "host", kind: "character", id: 7, extra: true } } };
  const plain = { id: "tok-2", kind: "token", data: { name: "Crate", source: null } };
  const table = (ids, mayOpen = true) => ({
    selection: { size: ids.length, ids: new Set(ids) },
    store: { get: (id) => ({ "tok-1": token, "tok-2": plain })[id] },
    access: { mayOpenSheet: () => mayOpen },
  });
  // Only the reference's three parts go out.
  assert.deepEqual(Table.prototype.rollTarget.call(table(["tok-1"])), {
    name: "Dremmer", actor: { provider: "host", kind: "character", id: "7" }, token: "tok-1",
  });
  assert.equal(Table.prototype.rollTarget.call(table(["tok-1"], false)), null, "a player's token of someone else");
  assert.equal(Table.prototype.rollTarget.call(table(["tok-1", "tok-2"])), null, "several selected");
  assert.equal(Table.prototype.rollTarget.call(table(["tok-2"])), null, "no source");
  assert.equal(Table.prototype.rollTarget.call(table([])), null);
});

const { Tools } = await import("../../static/table/js/tools.js");
const { Access } = await import("../../static/table/js/access.js");

test("T is the core's key only where the host switches the field on; elsewhere a plugin's T works", () => {
  const rolls = { page: async () => ({ records: [], cursor: null }) };
  const withField = new DiceLog({ root: new Element("div"), rolls, roller: () => new DiceRoller({ dice: dice(), lang: "en", storage: memoryStorage(), roll: async () => null }) });
  const without = new DiceLog({ root: new Element("div"), rolls });
  for (const [name, diceLog, taken] of [["on", withField, true], ["off", without, false], ["no log", null, false]]) {
    const tools = new Tools();
    tools.applyAccess(new Access({ role: "gm", me: { user_id: 1, is_gm: true } }));
    // The core's view tool as `_mountTools` registers it, with the roll field's key or without.
    tools.register("view", { slot: "background", keys: Table.prototype._rollerKeys.call({ diceLog }) });
    const conflicts = [];
    tools.on("conflict", (conflict) => conflicts.push(conflict));
    const ran = [];
    tools.forPlugin({ id: "aa" }).register({ id: "torch", slot: "draw", keys: [{ key: "t", run: () => ran.push("aa") }] });
    tools.keyDown({ key: "t", code: "KeyT", ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, target: null, preventDefault() {} });
    assert.deepEqual(conflicts.map((one) => [one.tool, one.key, one.with]), taken ? [["aa:torch", "T", "view"]] : [], name);
    assert.deepEqual(ran, taken ? [] : ["aa"], name);
  }
});
