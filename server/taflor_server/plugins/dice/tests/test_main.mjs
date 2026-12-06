// The bundled plugin dice (D6, D21): it brings the kind `dice:die` with the manifest's rules,
// its table parts come with `attach`, and a die hidden from a player never reaches them, offline
// either (T29).
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });

const { mountPlugin, readManifest } = await import("../../../../../testkit/index.js");
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { kindDef } = await import("../../../static/table/js/objects/registry.js");
const { ERROR } = await import("../../../static/table/js/errorCodes.js");
const { OfflineSync } = await import("../../../static/table/js/OfflineSync.js");
const { Access } = await import("../../../static/table/js/access.js");

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);
const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
const { dieKind, diceItems } = await import("../main.js");
const { DIE_KIND, DIE_NAME, DieObject, dieLabel } = await import("../DieObject.js");

test("the kind dice:die is the plugin's, with the manifest's rules", () => {
  assert.deepEqual([DIE_NAME, DIE_KIND], ["die", "dice:die"]);
  assert.equal(registries.registry("objectKinds").owner(DIE_KIND), "dice");
  assert.equal(registries.registry("objectKinds").has(DIE_NAME), false, "a bare kind is the core's");
  // The manifest declares the kind by its short name.
  const spec = manifest.contributes.objectKinds[DIE_NAME];
  // The def repeats the manifest's half (the loader merges it, refusing another value).
  for (const field of ["layer", "snap", "carriedByMaps", "minSize"]) assert.deepEqual(dieKind[field], spec[field], field);
  const kind = kindDef(DIE_KIND);
  assert.equal(kind.Class, DieObject);
  const die = { kind: DIE_KIND, data: { kind: DIE_KIND, data: { sides: 20 } } };
  assert.deepEqual([kind.minSize(die), kind.maxSize(die), kind.fixedSize(die)], [24, Infinity, false]);
  assert.equal(kind.square, true);
  assert.equal(kind.rollsWhenTossed, true);
  // A bundled kind: its table parts come with `attach` (D21).
  assert.equal(typeof kind.attach, "function");
});

test("a die without a name is called by what it shows", () => {
  assert.equal(dieLabel({ name: "", data: { sides: 20, value: 17 } }), "d20 showing 17");
  assert.equal(dieLabel({ name: "Fate", data: { sides: 20, value: 17 } }), "Fate");
  // Broken data reads as the server's defaults: a d6 showing its highest.
  assert.equal(DieObject.fallbackName({ name: "", data: { sides: 7, value: 99 } }), "d6 showing 6");
});

test("the menu offers Roll and Set value… for the dice the user may roll", () => {
  const access = new Access({ me: { user_id: 2, is_gm: false } });
  const die = (id, extra = {}) => ({ id, kind: DIE_KIND, data: { id, kind: DIE_KIND, locked: false, hidden: false, controlled_by: [2], data: { sides: 6, value: 2 }, ...extra } });
  const rolled = [];
  const actions = { roll: (ids) => rolled.push(ids), askValue: () => {} };
  const table = /** @type {any} */ ({ access });
  const mine = die("a");
  const theirs = die("b", { controlled_by: [3] });
  const one = diceItems(table, /** @type {any} */ (actions), [mine, theirs]);
  assert.deepEqual(one.map((item) => item.label), ["Roll", "Set value…"]);
  one[0].action();
  assert.deepEqual(rolled, [["a"]]);
  const both = diceItems(table, /** @type {any} */ (actions), [mine, die("c")]);
  assert.deepEqual(both.map((item) => item.label), ["Roll 2 dice"]);
  assert.deepEqual(diceItems(table, /** @type {any} */ (actions), [theirs]), []);
});

/** What the sync sends while `send` runs, once its replies (a timer each) have arrived. */
async function answers(sync, send) {
  const messages = [];
  const off = sync.on("message", (message) => messages.push(message));
  await send();
  await new Promise((resolve) => setTimeout(resolve, 5));
  off?.();
  return messages;
}

test("offline, a die hidden from a player is unknown to them: no state, no set, no roll (T29)", async () => {
  const objects = () => [
    { id: "shown", kind: DIE_KIND, layer: "objects", x: 0, y: 0, width: 64, height: 64, controlled_by: [2], data: { sides: 20, value: 3, skin: "dice-skins:light" } },
    { id: "secret", kind: DIE_KIND, layer: "objects", x: 0, y: 0, width: 64, height: 64, hidden: true, controlled_by: [2], data: { sides: 20, value: 17, skin: "dice-skins:light" } },
  ];
  const player = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false }, objects: objects() });
  const [state] = await answers(player, () => player.connect());
  assert.deepEqual(state.objects.map((object) => object.id), ["shown"]);
  for (const [action, value] of /** @type {const} */ ([["roll", undefined], ["set", 4]])) {
    const told = await answers(player, () => player.die("secret", action, value));
    assert.deepEqual(told.map((message) => [message.type, message.code]), [["error", ERROR.objectUnknown]], action);
    // Nothing of the hidden die in what the player hears, and it kept its value.
    assert.ok(!JSON.stringify(told).includes("17"), action);
  }
  assert.equal(player.objects.get("secret").data.value, 17);
  // Their own visible die rolls, and only it is sent.
  const rolled = await answers(player, () => player.die("shown", "roll"));
  assert.deepEqual(rolled.map((message) => [message.type, message.object?.id, message.die?.action]), [["object.upserted", "shown", "roll"]]);

  // The GM sees and rolls the hidden die.
  const gm = new OfflineSync({ table: { id: 1 }, objects: objects() });
  const [gmState] = await answers(gm, () => gm.connect());
  assert.deepEqual(gmState.objects.map((object) => object.id).sort(), ["secret", "shown"]);
  const gmRoll = await answers(gm, () => gm.die("secret", "set", 5));
  assert.deepEqual(gmRoll.map((message) => [message.type, message.object?.data?.value]), [["object.upserted", 5]]);
});

test("offline, a new die is made like the server's die_patch and a die with fewer sides keeps what it can show", async (t) => {
  const seaPack = join(dir, "..", "sea-pack");
  const sea = await mountPlugin(readManifest(seaPack), { dir: seaPack, bundled: true, registries });
  t.after(() => sea.unmount());
  const sync = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false } });
  // The creator's dice skin (the sandbox's visitor's), one of sea-pack's.
  sync._dieSkin = () => "sea-pack:seaglass";
  const [made] = await answers(sync, () => sync.create(DIE_KIND, { x: 100, y: 100, data: { sides: 20 } }));
  assert.equal(made.type, "object.upserted");
  const die = made.object;
  // Centred on x/y at 64 px, the creator's skin, its highest value, theirs and visible.
  assert.deepEqual([die.x, die.y, die.width, die.height, die.layer], [68, 68, 64, 64, "objects"]);
  assert.deepEqual(die.data, { sides: 20, value: 20, skin: "sea-pack:seaglass" });
  assert.deepEqual([die.controlled_by, die.hidden], [[2], false]);
  // A skin it was asked for wins over the creator's; a value it was asked for stays.
  const [asked] = await answers(sync, () => sync.create(DIE_KIND, { x: 0, y: 0, width: 48, data: { sides: 8, value: 3, skin: "dice-skins:light" } }));
  assert.deepEqual([asked.object.width, asked.object.height, asked.object.data], [48, 48, { sides: 8, value: 3, skin: "dice-skins:light" }]);

  const gm = new OfflineSync({ table: { id: 1 }, objects: [
    { id: "d", kind: DIE_KIND, layer: "objects", x: 0, y: 0, width: 64, height: 64, data: { sides: 20, value: 17, skin: "dice-skins:light" } },
  ] });
  await answers(gm, () => gm.update("d", { data: { sides: 6 } }));
  assert.deepEqual(gm.objects.get("d").data, { sides: 6, value: 6, skin: "dice-skins:light" });
  await answers(gm, () => gm.update("d", { data: { value: 2 } }));
  await answers(gm, () => gm.update("d", { data: { sides: 12 } }));
  assert.deepEqual(gm.objects.get("d").data, { sides: 12, value: 2, skin: "dice-skins:light" });
});

test.after(async () => {
  await mounted.unmount();
});
