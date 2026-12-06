// The tracker's answer to `combat.manual` (CombatTracker.manualNeeded): without a token the game
// rolls initiative with real dice from now on, with one only that token is entered by hand.
import assert from "node:assert/strict";
import test from "node:test";

await import("./dom.mjs");
const { CombatTracker } = await import("../../static/table/js/CombatTracker.js");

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
  // d is an NPC the server rolls for (no PC's token), but it has controllers, so the client's
  // `_npcsToRoll()` left it out of `pending`.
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
