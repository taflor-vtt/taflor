// Rolls made in the browser (diceSystems.js): the dev harness, the sandbox and offline initiative
// roll through a system a code plugin registers in `diceSystems`, else by the declarative spec,
// the plain one of the bundled system `standard` (diceSpec.js), as the server's dice_spec does. No d6 rules are left in the core (D13): nothing explodes, nothing is classed, and
// initiative is entered by hand unless a source's record names an `InitiativeSpec`.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });

const { readManifest } = await import("../../../../testkit/index.js");
const { DEFAULT_DICE_SYSTEM, diceSystem, initiativeSpec, rollExpression } = await import("../../static/table/js/diceSystems.js");
const { registries } = await import("../../static/table/js/plugins/registry.js");
const { OfflineCombat } = await import("../../static/table/js/OfflineCombat.js");
const { SandboxSync } = await import("../../static/table/js/sandbox/SandboxSync.js");
const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");

const dir = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "plugins", "standard");

const GM = { user_id: 1, role: "gm", is_gm: true };
const token = (id, source) => ({ id, kind: "token", name: id, hidden: false, controlled_by: [], x: 0, y: 0, width: 64, height: 64, source });
const ref = (kind, id) => ({ provider: "demo", kind, id });
const record = (kind, id, extra = {}) => ({ provider: "demo", kind, id, name: id, image_url: null, owner_user_id: null, health: null, ...extra });

test("a dice system in the registry rolls the browser's rolls; without one the core does", () => {
  assert.equal(diceSystem(), null);
  assert.equal(rollExpression("2d6+1")?.dice.length, 2);
  const seen = [];
  const off = registries.registry("diceSystems").register(
    DEFAULT_DICE_SYSTEM,
    {
      parse: (expression) => ({ expression }),
      evaluate: (plan, _context, random) => {
        seen.push([plan.expression, typeof random]);
        return { expression: plan.expression, dice: [{ sides: 10, value: 10, exploded: true }, { sides: 10, value: 2, exploded: false }], total: 12, classes: ["crit"], detail: {} };
      },
      initiative: () => ({ expression: "1d10" }),
    },
    "phasesix",
  );
  try {
    assert.deepEqual(rollExpression("1d10!")?.classes, ["crit"]);
    assert.deepEqual(seen, [["1d10!", "function"]]);
    assert.deepEqual(initiativeSpec(null), { expression: "1d10" });
  } finally {
    off();
  }
  // A system that refuses the expression rolls nothing.
  const refusing = registries.registry("diceSystems").register(DEFAULT_DICE_SYSTEM, { parse: () => { throw new RangeError("no"); }, evaluate: () => null }, "phasesix");
  try {
    assert.equal(rollExpression("2d6"), null);
  } finally {
    refusing();
  }
});

test("a faulty dice system breaks no roll: results are checked, a throwing initiative is entered by hand", () => {
  const off = registries.registry("diceSystems").register(
    DEFAULT_DICE_SYSTEM,
    {
      parse: (expression) => expression,
      // No classes, a total that is no number, a face without a value.
      evaluate: () => ({ dice: [{ value: 4, sides: 6 }, { sides: 6 }, null], total: "7" }),
      initiative: () => {
        throw new Error("broken");
      },
    },
    "phasesix",
  );
  try {
    assert.deepEqual(rollExpression("2d6"), {
      expression: "2d6",
      dice: [{ sides: 6, value: 4, exploded: false }],
      total: null,
      classes: [],
      detail: {},
      ext: {},
      summary: null,
    });
    assert.equal(initiativeSpec(null), null);
    const sync = new OfflineSync({ table: { id: 1 } });
    /** @type {any[]} */
    const sent = [];
    sync._reply = (message) => sent.push(message);
    assert.doesNotThrow(() => sync.roll({ expression: "2d6" }));
    assert.deepEqual([sent[0]?.type, sent[0]?.classes, sent[0]?.total], ["dice.rolled", [], null]);
  } finally {
    off();
  }
});

test("without a registered system the browser rolls by the plain spec of standard", () => {
  assert.equal(diceSystem(), null);
  for (let index = 0; index < 50; index += 1) {
    const result = rollExpression("4d6");
    assert.equal(result?.dice.length, 4);
    assert.ok(result?.dice.every((face) => face.exploded === false && face.value >= 1 && face.value <= 6));
    assert.deepEqual(result?.classes, []);
    assert.deepEqual(result?.ext, {});
  }
  assert.equal(rollExpression("1d20+1d4"), null);
  assert.equal(initiativeSpec(record("character", "a")), null);
  assert.deepEqual(initiativeSpec(record("foe", "b", { initiative: { expression: "1d6+2" } })), { expression: "1d6+2" });
});

test("the standard plugin is a system with the plain spec and no code", () => {
  const manifest = readManifest(dir);
  assert.equal(manifest.kind, "system");
  assert.deepEqual(manifest.dice, {});
  assert.equal(manifest.entry, undefined);
});

test("offline initiative rolls as the source's record says; a token without one is entered by hand", () => {
  const objects = new Map([
    ["a", token("a", ref("character", "a"))],
    ["b", token("b", ref("foe", "b"))],
    ["c", token("c", ref("foe", "c"))],
  ]);
  const sources = [record("character", "a"), record("foe", "b", { initiative: { expression: "2d6+1" } }), record("foe", "c", { initiative: { expression: "1d4" } })];
  const combat = new OfflineCombat({ me: GM, objects, sources });
  combat.handle({ type: "combat.add", token_ids: ["a", "b", "c"] });
  const answer = combat.handle({ type: "combat.roll", token_ids: ["a", "b", "c"] });
  assert.equal(answer.error, undefined);
  assert.equal(answer.manual?.code, "combat.manual");
  // Named after the token, as the server's initiative roll (`roll_message(name=token.name)`).
  assert.deepEqual(answer.rolls?.map((roll) => roll.roller), answer.rolls?.map((roll) => objects.get(roll.token_id ?? "")?.name));
  assert.ok(answer.rolls?.every((roll) => typeof roll.roller === "string"));
  assert.deepEqual(answer.rolls?.map((roll) => [roll.token_id, roll.roll_string, roll.dice.length, roll.initiative]), [
    ["b", "2d6+1", 2, true],
    ["c", "1d4", 1, true],
  ]);
  // One request, one card: the rolls share a batch.
  assert.ok(answer.rolls?.[0].batch && answer.rolls[0].batch === answer.rolls[1].batch);
  assert.ok(answer.rolls?.every((roll) => roll.dice.every((face) => face.exploded === false) && roll.classes.length === 0 && !("minimum_roll" in roll)));
  const rolled = Object.fromEntries(answer.combat?.combatants.map((entry) => [entry.token_id, entry.initiative]) ?? []);
  assert.equal(rolled.a, null);
  assert.ok(rolled.b >= 3 && rolled.b <= 13 && rolled.c >= 1 && rolled.c <= 4);
  // Only the hand-entered one is left: rolling it again asks for the number.
  assert.equal(combat.handle({ type: "combat.roll", token_ids: ["a"] }).error?.code, "combat.manual");
});

test("an offline initiative roll of a hidden token names no token, actor or system data for a player", () => {
  const hidden = { ...token("h", ref("character", "h")), hidden: true };
  const sources = [record("character", "h", { initiative: { expression: "1d6" } })];
  const roll = (/** @type {any} */ me) => new OfflineCombat({ me, objects: new Map([["h", hidden]]), sources })._roll("h");
  const player = roll({ user_id: 2, role: "player", is_gm: false });
  assert.deepEqual([player?.actor, player?.ext, player?.foe_token_id, "token_id" in (player ?? {})], [null, null, null, false]);
  const gm = roll(GM);
  assert.deepEqual([gm?.actor, gm?.ext, gm?.token_id], [ref("character", "h"), {}, "h"]);
});

test("the sandbox rolls its expression; an older config's dice count stands for <dice>d6", () => {
  /** @param {any} roll */
  const sandbox = (roll) => {
    const sync = new SandboxSync({ table: { id: 1 }, roll });
    /** @type {any[]} */
    const sent = [];
    sync._reply = (message) => sent.push(message);
    sync.rollDice(null);
    return sent;
  };
  const [mine] = sandbox({ header: "Test roll", expression: "3d8+1" });
  assert.deepEqual([mine.type, mine.header, mine.roll_string, mine.modifier, mine.dice.length], ["dice.rolled", "Test roll", "3d8+1", 1, 3]);
  assert.ok(mine.dice.every((face) => face.sides === 8 && face.exploded === false));
  assert.equal(mine.total, mine.dice.reduce((sum, face) => sum + face.value, 1));
  assert.ok(!("minimum_roll" in mine));
  const [old] = sandbox({ header: "Test roll", dice: 4, minimum: 5 });
  assert.deepEqual([old.roll_string, old.dice.length, old.classes], ["4d6", 4, []]);
  assert.deepEqual(sandbox({ header: "Test roll", expression: "2d6+1d4" }), []);
});

test("the sandbox's dice log field rolls like any offline table: its bar's roll is no method of its own", () => {
  const sync = new SandboxSync({ table: { id: 1 }, roll: { header: "Test roll", expression: "1d6" } });
  /** @type {any[]} */
  const sent = [];
  sync._reply = (message) => sent.push(message);
  assert.equal(typeof sync.roll, "function");
  sync.roll({ expression: "2d6" });
  sync.rollDice(null);
  assert.deepEqual(sent.map((message) => [message.type, message.roll_string, message.roller]), [["dice.rolled", "2d6", null], ["dice.rolled", "1d6", null]]);
});

test("offline, the owners of a token's source act for it, and Roll for all NPCs leaves every player's token out", () => {
  const foe = (id, extra = {}) => ({ ...token(id, ref("foe", id)), ...extra });
  const objects = new Map([
    // Owned through its source, no controllers: the player's, as the server's shaping.controls.
    ["owned", foe("owned", { owner: { user_ids: [2], frame_user_id: 2 } })],
    ["ticked", foe("ticked", { controlled_by: [3] })],
    ["wolf", foe("wolf")],
  ]);
  const sources = [...objects.keys()].map((id) => record("foe", id, { initiative: { expression: "1d6" } }));
  const gm = new OfflineCombat({ me: GM, objects, sources });
  gm.handle({ type: "combat.add", token_ids: ["owned", "ticked", "wolf"] });
  const npcs = gm.handle({ type: "combat.roll", who: "npcs" });
  assert.deepEqual(npcs.rolls?.map((roll) => roll.token_id), ["wolf"]);
  // The owner rolls for their token, a stranger doesn't.
  const owner = new OfflineCombat({ me: { user_id: 2, role: "player", is_gm: false }, objects, sources, seed: gm.snapshot() });
  assert.deepEqual(owner.handle({ type: "combat.roll", token_ids: ["owned"] }).rolls?.map((roll) => roll.token_id), ["owned"]);
  const stranger = new OfflineCombat({ me: { user_id: 4, role: "player", is_gm: false }, objects, sources, seed: gm.snapshot() });
  assert.equal(stranger.handle({ type: "combat.roll", token_ids: ["owned"] }).error?.code, "role.denied");
});

test("offline, Roll for all NPCs rolls a PC's or a pet's token that nobody owns or controls, as the server does", () => {
  const objects = new Map([
    ["hero", token("hero", ref("character", "hero"))],
    ["hound", token("hound", ref("pet", "hound"))],
  ]);
  // Nobody owns the records, and the tokens carry no owner and no controllers.
  const sources = [
    record("character", "hero", { owner_user_id: null, initiative: { expression: "1d6" } }),
    record("pet", "hound", { owner_user_id: null, initiative: { expression: "1d4" } }),
  ];
  const combat = new OfflineCombat({ me: GM, objects, sources });
  combat.handle({ type: "combat.add", token_ids: ["hero", "hound"] });
  assert.deepEqual(combat.handle({ type: "combat.roll", who: "npcs" }).rolls?.map((roll) => roll.token_id), ["hero", "hound"]);
});

/**
 * A test system: `NdS` where a six rolls again and each 5 or 6 is a success; initiative `1d6`.
 * @returns {() => void}  takes it out again
 */
function registerSixes() {
  return registries.registry("diceSystems").register(
    "sixes:sixes",
    {
      parse: (expression) => {
        const match = /^(\d+)d(\d+)$/.exec(expression.trim());
        if (!match) throw new RangeError("no");
        return { count: Number(match[1]), sides: Number(match[2]), expression: expression.trim() };
      },
      evaluate: (plan, _context, random) => {
        const dice = [];
        for (let index = 0; index < plan.count; index += 1) {
          let value;
          do {
            value = Math.floor(random() * plan.sides) + 1;
            dice.push({ sides: plan.sides, value, exploded: value === 6 });
          } while (value === 6);
        }
        const successes = dice.filter((face) => face.value >= 5).length;
        return { expression: plan.expression, dice, total: successes, classes: successes ? ["success"] : ["fail"], detail: {} };
      },
      initiative: () => ({ expression: "1d6" }),
    },
    "sixes",
  );
}

/** A random source that gives a six first, then a two: one die explodes once. */
const sixThenTwo = () => {
  const values = [5.5 / 6, 1.5 / 6];
  return () => values.shift() ?? 0;
};

test("a page's dice system rolls the sandbox's bar, the dice log field and initiative", (t) => {
  const off = registerSixes();
  t.after(off);
  // Plain rolls by name, so the six comes up for sure.
  assert.deepEqual(rollExpression("1d6", sixThenTwo(), {}, "sixes:sixes")?.dice, [
    { sides: 6, value: 6, exploded: true },
    { sides: 6, value: 2, exploded: false },
  ]);
  const sync = new SandboxSync({ table: { id: 1 }, roll: { header: "Test roll", expression: "3d6" }, diceSystem: "sixes:sixes" });
  /** @type {any[]} */
  const sent = [];
  sync._reply = (message) => sent.push(message);
  sync.rollDice(null);
  sync.roll({ expression: "2d6" });
  assert.deepEqual(sent.map((message) => [message.roll_string, message.classes.length]), [["3d6", 1], ["2d6", 1]]);
  assert.ok(sent.every((message) => message.total <= message.dice.length && message.dice.length >= Number(message.roll_string[0])));
  // Initiative: the system's `1d6` for a token whose record names none.
  const objects = new Map([["a", token("a", ref("character", "a"))]]);
  const combat = new OfflineCombat({ me: GM, objects, sources: [record("character", "a")], diceSystem: "sixes:sixes" });
  combat.handle({ type: "combat.add", token_ids: ["a"] });
  const answer = combat.handle({ type: "combat.roll", token_ids: ["a"] });
  assert.deepEqual([answer.manual, answer.rolls?.[0]?.roll_string, answer.rolls?.[0]?.classes.length], [undefined, "1d6", 1]);
  // OfflineSync hands the system to its combat rules.
  assert.equal(new OfflineSync({ table: { id: 1 }, diceSystem: "sixes:sixes" }).combatRules.diceSystem, "sixes:sixes");
});

test("without a dice system, or with one nobody registered, a page rolls as standard", (t) => {
  const off = registerSixes();
  t.after(off);
  for (const diceSystem of [undefined, "", "nobody:here", 7]) {
    const sync = new SandboxSync({ table: { id: 1 }, roll: { header: "Test roll", expression: "4d6" }, diceSystem: /** @type {any} */ (diceSystem) });
    /** @type {any[]} */
    const sent = [];
    sync._reply = (message) => sent.push(message);
    sync.rollDice(null);
    // An unknown id stays: its plugin may still register it.
    assert.equal(sync.diceSystem, diceSystem === "nobody:here" ? diceSystem : DEFAULT_DICE_SYSTEM);
    assert.deepEqual([sent[0]?.dice.length, sent[0]?.classes], [4, []], String(diceSystem));
  }
  assert.deepEqual(rollExpression("1d6", sixThenTwo(), {}, "nobody:here")?.dice, [{ sides: 6, value: 6, exploded: false }]);
  assert.equal(initiativeSpec(record("character", "a"), "nobody:here"), null);
  assert.deepEqual(initiativeSpec(record("character", "a"), "sixes:sixes"), { expression: "1d6" });
});
