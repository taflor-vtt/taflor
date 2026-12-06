// The tracker's answer to `combat.manual` (CombatTracker.manualNeeded): without a token the game
// rolls initiative with real dice from now on, with one only that token is entered by hand.
import assert from "node:assert/strict";
import test from "node:test";

await import("./dom.mjs");
const { CombatTracker, playersToken } = await import("../../static/table/js/CombatTracker.js");
const { InitiativePrompt } = await import("../../static/table/js/InitiativePrompt.js");

/** A tracker without its DOM: `opened` lists the entries it opened, with their hint flag. */
function tracker(rolled) {
  const opened = [];
  const emitted = [];
  const instance = Object.assign(Object.create(CombatTracker.prototype), {
    manualMode: false,
    pending: Object.keys(rolled),
    entry: { hidden: true },
    combatant: (/** @type {string} */ id) => (id in rolled ? { rolled: rolled[id] } : null),
    openEntry(/** @type {string} */ id, /** @type {boolean} */ hint) {
      opened.push([id, hint]);
      this.entry.hidden = false;
    },
    emit: (/** @type {string} */ name) => emitted.push(name),
  });
  return { instance, opened, emitted };
}

test("a combat.manual without a token switches to real dice for the pending rolls", () => {
  const { instance, opened, emitted } = tracker({ a: true, b: false, c: false });
  instance.manualNeeded();
  assert.equal(instance.manualMode, true);
  assert.deepEqual(emitted, ["manual"]);
  assert.deepEqual(opened, [["b", true]]);
});

test("a combat.manual for one token opens its entry and leaves the dice on", () => {
  const { instance, opened, emitted } = tracker({ a: true, b: false, c: false });
  instance.manualNeeded("c");
  assert.equal(instance.manualMode, false);
  assert.deepEqual(emitted, []);
  assert.deepEqual(opened, [["c", true]]);
  // A second one waits for the open entry; a rolled or unknown token opens nothing.
  instance.manualNeeded("b");
  assert.deepEqual(opened, [["c", true]]);
  instance.entry.hidden = true;
  instance.manualNeeded("a");
  instance.manualNeeded("x");
  assert.deepEqual(opened, [["c", true]]);
});

test("who: npcs: a token the client didn't count as pending is queued behind the open entry", () => {
  // d is an NPC the server rolls for, but the client hadn't counted it in `pending` (it joined
  // after the GM pressed the button, say).
  const { instance, opened } = tracker({ c: false, d: false });
  instance.pending = ["c"];
  instance.entryToken = "c";
  instance.entry.hidden = false;
  instance.manualNeeded("d");
  instance.manualNeeded("d");
  instance.manualNeeded("c");
  assert.deepEqual(instance.pending, ["c", "d"], "once, and not the open one again");
  // Submitting c moves on to the next pending token that hasn't rolled, which is d now.
  assert.deepEqual(opened, []);
});

test("Roll for all NPCs leaves the tokens players control or own to them, as the server does", () => {
  const tokens = {
    pc: { controlled_by: [], owner: { user_ids: [2], frame_user_id: 2 } },
    led: { controlled_by: [3], owner: null },
    npc: { controlled_by: [], owner: null },
    foe: { controlled_by: [], owner: { user_ids: [], frame_user_id: null } },
    rolled: { controlled_by: [], owner: null },
  };
  const instance = Object.assign(Object.create(CombatTracker.prototype), {
    combat: { combatants: [...Object.keys(tokens), "gone"].map((id) => ({ token_id: id, rolled: id === "rolled" })) },
    store: { get: (/** @type {string} */ id) => (id in tokens ? { kind: "token", data: tokens[id] } : undefined) },
  });
  assert.deepEqual(instance._npcsToRoll(), ["npc", "foe"]);
  assert.deepEqual(Object.keys(tokens).filter((id) => playersToken(tokens[id])), ["pc", "led"]);
});

test("a player's manual entry opens once: in the prompt when it shows the token, else under the card", () => {
  const opened = [];
  const card = { element: {} };
  const instance = Object.assign(Object.create(CombatTracker.prototype), {
    manualMode: true,
    cards: new Map([["a", card], ["b", card]]),
    combatant: () => ({ rolled: false, initiative: null }),
    entry: { hidden: true },
    entryToken: null,
    entryElsewhere: (/** @type {string} */ id) => id === "a",
    entryHint: {},
    entryName: {},
    entryInput: { focus() {}, select() {} },
    store: { get: () => ({ data: { name: "" } }) },
    _placeEntry() {
      opened.push(this.entryToken);
    },
  });
  instance.openEntry("a");
  assert.deepEqual([opened, instance.entry.hidden], [[], true], "the prompt's field took it");
  instance.openEntry("b");
  assert.deepEqual([opened, instance.entry.hidden], [["b"], false]);
  // The tracker's entry for b closes when a goes to the prompt.
  instance.openEntry("a");
  assert.deepEqual([instance.entry.hidden, instance.entryToken], [true, null]);
});

test("the prompt takes the entry only for a token whose field it shows", () => {
  const focused = [];
  const row = (/** @type {string} */ id, entryHidden = false) => ({
    entry: { hidden: entryHidden },
    input: { focus: () => focused.push(id), select() {} },
  });
  const leaving = new Set();
  const prompt = Object.assign(Object.create(InitiativePrompt.prototype), {
    rows: new Map([["a", row("a")], ["b", row("b", true)]]),
    element: { hidden: false, classList: { contains: (/** @type {string} */ name) => leaving.has(name) } },
  });
  assert.deepEqual(["a", "b", "c"].map((id) => prompt._takeEntry(id)), [true, false, false]);
  assert.deepEqual(focused, ["a"]);
  leaving.add("is-leaving");
  assert.equal(prompt._takeEntry("a"), false, "not while the prompt leaves");
  leaving.clear();
  prompt.element.hidden = true;
  assert.equal(prompt._takeEntry("a"), false, "nor once it is put away");
});
