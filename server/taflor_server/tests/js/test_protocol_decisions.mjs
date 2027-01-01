// The client follows the protocol decisions (impl-protocol-decisions.md §1, §2): errors carry the
// server's codes, OfflineSync answers with the same ones, the table is `{id, name, settings, ext}`
// and a master plot's table is one whose capabilities lack `players`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });
const { ERROR } = await import("../../static/table/js/errorCodes.js");
const { OFFLINE_CAPABILITIES, OfflineSync } = await import("../../static/table/js/OfflineSync.js");
const { ObjectStore } = await import("../../static/table/js/ObjectStore.js");
const { Access } = await import("../../static/table/js/access.js");

/** A file of the repository's protocol package. */
const protocolFile = (path) => JSON.parse(readFileSync(new URL(`../../../../protocol/${path}`, import.meta.url), "utf8"));

const CODES = new Set(Object.values(ERROR));
const GM = { user_id: 1, is_gm: true };
const PLAYER = { user_id: 2, is_gm: false };
const token = (id, extra = {}) => ({
  id, kind: "token", layer: "tokens", x: 0, y: 0, width: 100, height: 100, controlled_by: [2], data: {}, ...extra,
});
const note = (id, extra = {}) => ({ id, kind: "note", layer: "tokens", x: 0, y: 0, width: 100, height: 100, controlled_by: [], data: { text: "" }, ...extra });

/** What the sync answers to `send`, once its replies (a timer each) have arrived. */
async function answers(sync, send) {
  /** @type {any[]} */
  const messages = [];
  const listener = (message) => messages.push(message);
  sync.on("message", listener);
  await send();
  await new Promise((resolve) => setTimeout(resolve, 5));
  sync.off?.("message", listener);
  return messages;
}

/** The error `send` gets from the sync, without its `type`. */
async function errorOf(sync, send) {
  const [error, ...rest] = (await answers(sync, send)).filter((message) => message.type === "error");
  assert.equal(rest.length, 0, "one error");
  assert.ok(error, "an error");
  const { type, ...fields } = error;
  return fields;
}

test("the client's error codes are the schema's", () => {
  const schema = protocolFile("schemas/protocol/v3/error.json");
  assert.deepEqual([...CODES].sort(), [...schema.properties.code.examples].sort());
});

test("the offline table offers what the server's default host does: every capability but docs and rolls", () => {
  const catalogue = protocolFile("data/capabilities.json").capabilities.map((entry) => entry.name);
  assert.deepEqual([...OFFLINE_CAPABILITIES].sort(), catalogue.filter((name) => name !== "docs" && name !== "rolls").sort());
});

test("OfflineSync refuses with the server's codes", async () => {
  const objects = [token("own"), token("hidden", { hidden: true }), note("n1"), note("n2")];
  const gm = new OfflineSync({ table: { id: 1 }, objects: structuredClone(objects) });
  const player = new OfflineSync({ table: { id: 1 }, me: PLAYER, objects: structuredClone(objects) });
  const cases = [
    [player, () => player.fogReset("own"), ERROR.roleDenied],
    [gm, () => gm.fogReset("nope"), ERROR.objectUnknown],
    [gm, () => gm.fogReset("own"), ERROR.payloadInvalid],
    [player, () => player.removeBattlemap("own"), ERROR.roleDenied],
    [gm, () => gm.removeBattlemap("nope"), ERROR.objectUnknown],
    [player, () => player.convert(["n1"], "gminfo:gminfo"), ERROR.roleDenied],
    [gm, () => gm.convert([], "gminfo:gminfo"), ERROR.payloadInvalid],
    [gm, () => gm.convert(["n1", "nope"], "gminfo:gminfo"), ERROR.objectUnknown],
    [gm, () => gm.convert(["n1", "n1"], "gminfo:gminfo"), ERROR.payloadInvalid],
    [gm, () => gm.convert(Array.from({ length: 51 }, (_, index) => `x${index}`), "gminfo:gminfo"), ERROR.payloadTooLarge],
    [gm, () => gm.convert(["own"], "gminfo:gminfo"), ERROR.payloadInvalid],
    [gm, () => gm.convert(["n1"], "note"), ERROR.payloadInvalid],
    [player, () => player.duplicate(["hidden"], 0, 0), ERROR.objectUnknown],
    [player, () => player.duplicate(["n1"], 0, 0), ERROR.roleDenied],
    [gm, () => gm.duplicate([], 0, 0), ERROR.payloadInvalid],
    [player, () => player.die("hidden", "roll"), ERROR.objectUnknown],
    [player, () => player.die("own", "roll"), ERROR.payloadInvalid],
    [player, () => player.combat({ type: "combat.begin" }), ERROR.roleDenied],
    [gm, () => gm.combat({ type: "combat.begin" }), ERROR.combatInactive],
    [gm, () => gm.combat({ type: "combat.next" }), ERROR.combatInactive],
    [gm, () => gm.combat({ type: "combat.add", token_ids: ["nope"] }), ERROR.objectUnknown],
    [player, () => player.combat({ type: "combat.add", token_ids: ["hidden"] }), ERROR.objectUnknown],
    [gm, () => gm.combat({ type: "combat.add", token_ids: [] }), ERROR.payloadInvalid],
    [gm, () => gm.updateTable(/** @type {any} */ ({ background_color: "#000000" })), ERROR.payloadInvalid],
  ];
  for (const [sync, send, code] of cases) {
    const error = await errorOf(sync, send);
    assert.equal(error.code, code, `${send}: ${error.message}`);
    assert.ok(CODES.has(error.code));
  }
  // Combat: a player acts only for their own tokens; a started combat steps for the GM alone.
  await answers(gm, () => gm.combat({ type: "combat.add", token_ids: ["own"] }));
  assert.equal((await errorOf(gm, () => gm.combat({ type: "combat.next" }))).code, ERROR.combatInactive, "not started yet");
  const other = new OfflineSync({ table: { id: 1 }, me: { user_id: 3, is_gm: false }, objects: structuredClone(objects) });
  assert.equal((await errorOf(other, () => other.combat({ type: "combat.add", token_ids: ["own"] }))).code, ERROR.roleDenied);
});

test("a hidden object and a missing one are refused alike, apart from the id", async () => {
  const player = new OfflineSync({ table: { id: 1 }, me: PLAYER, objects: [token("hidden", { hidden: true })] });
  const hidden = await errorOf(player, () => player.update("hidden", { x: 5 }, { ms: 100 }));
  const missing = await errorOf(player, () => player.update("f0e6c1d2-0000-4000-8000-000000000000", { x: 5 }, { ms: 100 }));
  assert.equal(hidden.code, ERROR.objectUnknown);
  assert.deepEqual({ ...hidden, id: null }, { ...missing, id: null });
});

test("OfflineSync keeps the table as {id, name, settings, ext} and takes {name?, settings?} patches", async () => {
  const sync = new OfflineSync({ table: { id: 1, name: "Inn", settings: { background_color: "#112233" } } });
  const [state] = await answers(sync, () => sync.connect());
  assert.deepEqual(Object.keys(state.table).sort(), ["ext", "id", "name", "settings"]);
  assert.deepEqual(state.table.ext, {});
  assert.equal(state.table.settings.background_color, "#112233");
  assert.equal(state.table.settings.cloth_image_url, null);
  assert.equal(state.table.settings.player_permissions.edit_all, false, "complete, like the server's");
  assert.deepEqual(state.capabilities, [...OFFLINE_CAPABILITIES]);

  const [updated] = await answers(sync, () =>
    sync.updateTable({ name: "Tavern", settings: { background_color: "#445566", cursors: false, start_view: { x: 1, y: 2, scale: 1 } } }),
  );
  assert.equal(updated.type, "table.updated");
  assert.equal(updated.table.name, "Tavern");
  assert.deepEqual(
    [updated.table.settings.background_color, updated.table.settings.cursors, updated.table.settings.start_view],
    ["#445566", false, { x: 1, y: 2, scale: 1 }],
  );
  assert.equal("background_color" in updated.table, false, "nothing flat");

  // Unknown keys at either level, the read-only cloth image and empty parts refuse the whole
  // patch, with the server's texts.
  for (const [patch, message] of [
    [{ background_color: "#000000" }, "unknown field background_color"],
    [{ name: "X", settings: { colour: 1 } }, "unknown field colour"],
    [{ settings: { cloth_image_url: "x" } }, "cloth_image_url is read-only"],
    [{ settings: {} }, "settings must be a non-empty object"],
    [{}, "patch must be a non-empty object"],
    [{ name: " " }, "name must not be empty"],
  ]) {
    const error = await errorOf(sync, () => sync.updateTable(/** @type {any} */ (patch)));
    assert.deepEqual([error.code, error.message], [ERROR.payloadInvalid, message], JSON.stringify(patch));
  }
  assert.equal(sync.table.name, "Tavern", "nothing changed");
  // Permissions merge key by key and reach the player's rules.
  await answers(sync, () => sync.updateTable({ settings: { player_permissions: { note: { create: true } } } }));
  assert.equal(sync.table.settings.player_permissions.note.create, true);
});

test("OfflineSync refuses invalid setting values with clean_settings_patch's texts and keeps the table", async () => {
  const sync = new OfflineSync({ table: { id: 1, name: "Inn", settings: { background_color: "#112233" } } });
  await answers(sync, () => sync.connect());
  const before = structuredClone(sync.table);
  for (const [settings, message] of [
    [{ background_color: "red" }, "background_color must be a colour like #1a2b3c"],
    [{ background_color: "#12345" }, "background_color must be a colour like #1a2b3c"],
    [{ cursors: "no" }, "cursors must be a boolean"],
    [{ pattern: "linen" }, "pattern must be an object"],
    [{ pattern: { key: "nope" } }, "unknown pattern"],
    [{ pattern: { enabled: 1 } }, "enabled must be a boolean"],
    [{ pattern: { color: "blue" } }, "color must be a colour like #1a2b3c"],
    [{ pattern: { opacity: 1.5 } }, "opacity is out of range"],
    [{ pattern: { scale: "2" } }, "scale must be a number"],
    [{ pattern: { scale: 5 } }, "scale is out of range"],
    [{ pattern: { tile: "x" } }, "unknown field tile"],
    [{ start_view: { x: 0, y: 0 } }, "start_view must be an object with x, y and scale"],
    [{ start_view: { x: 0, y: 0, scale: 1, z: 0 } }, "start_view must be an object with x, y and scale"],
    [{ start_view: { x: 2e6, y: 0, scale: 1 } }, "x is out of range"],
    [{ start_view: { x: 0, y: 0, scale: 9 } }, "scale is out of range"],
    [{ effect: [] }, "effect must be an object"],
    [{ effect: { kind: "nope" } }, "unknown effect"],
    [{ effect: { layer: "middle" } }, "layer must be below or above"],
    [{ effect: { intensity: 0 } }, "intensity is out of range"],
    [{ effect: { speed: 1 } }, "unknown field speed"],
    [{ player_permissions: null }, "player_permissions must be an object"],
    [{ player_permissions: { note: true } }, "note must be an object"],
    [{ player_permissions: { note: { fly: true } } }, "unknown field fly"],
    [{ player_permissions: { note: { create: "yes" } } }, "create must be a boolean"],
    [{ player_permissions: { ping: 1 } }, "ping must be a boolean"],
    [{ player_permissions: { haste: true } }, "unknown field haste"],
    [{ grid_defaults: { size: 2 } }, "size is out of range"],
    [{ grid_defaults: { color: "#abc" } }, "color must be a colour like #1a2b3c"],
    [{ grid_defaults: { opacity: -0.1 } }, "opacity is out of range"],
    [{ grid_defaults: { unit: "yd" } }, "unit must be m, km, ft or mi"],
    [{ grid_defaults: { amount: 0.001 } }, "amount is out of range"],
    [{ grid_defaults: { amount: true } }, "amount must be a number"],
    [{ grid_defaults: { snap: true } }, "unknown field snap"],
    // The first invalid value decides, in the patch's order, as on the server.
    [{ cursors: true, background_color: "red" }, "background_color must be a colour like #1a2b3c"],
  ]) {
    const error = await errorOf(sync, () => sync.updateTable(/** @type {any} */ ({ settings })));
    assert.deepEqual([error.code, error.message], [ERROR.payloadInvalid, message], JSON.stringify(settings));
  }
  assert.deepEqual(sync.table, before, "nothing changed");
  // What the server takes passes: the cloth image, a cleared start view, values at the limits.
  const [updated] = await answers(sync, () =>
    sync.updateTable({
      settings: {
        pattern: { key: "image", opacity: 1, scale: 0.25, color: null },
        start_view: null,
        effect: { layer: "above", intensity: 0.1 },
        grid_defaults: { size: 1000, unit: "ft", amount: 1000 },
        player_permissions: { edit_all: true, "dice:die": { skin: false } },
      },
    }),
  );
  assert.equal(updated.type, "table.updated");
  assert.equal(updated.table.settings.pattern.key, "image");
});

test("OfflineSync takes the effects the registry knows, by their ids only (clean_effect_kind)", async (t) => {
  const { TABLE_EFFECTS } = await import("../../static/table/js/TableEffects.js");
  const create = () => ({ resize() {}, frame() {}, still() {} });
  TABLE_EFFECTS.register("effects-water:ocean-storm", { label: "effect.ocean-storm", group: "effect-water", perfKey: "table-effect", create }, "effects-water");
  TABLE_EFFECTS.register("sea-pack:seagulls", { label: "effect.seagulls", group: "effect-water", perfKey: "table-effect", create }, "sea-pack");
  t.after(() => TABLE_EFFECTS.dropOwner("effects-water"));
  t.after(() => TABLE_EFFECTS.dropOwner("sea-pack"));
  const sync = new OfflineSync({ table: { id: 1, name: "Inn", settings: {} } });
  await answers(sync, () => sync.connect());
  // No plugin registered the first two; the others are old ids, which only the migration knows (N1).
  for (const kind of ["volcano", "rain", "ocean_storm", "ocean-storm", "seagulls"]) {
    const error = await errorOf(sync, () => sync.updateTable({ settings: { effect: { kind } } }));
    assert.deepEqual([error.code, error.message], [ERROR.payloadInvalid, "unknown effect"], kind);
  }
  for (const [kind, stored] of [["effects-water:ocean-storm", "effects-water:ocean-storm"], ["sea-pack:seagulls", "sea-pack:seagulls"], ["none", "none"]]) {
    const [updated] = await answers(sync, () => sync.updateTable({ settings: { effect: { kind } } }));
    assert.equal(updated.table.settings.effect.kind, stored, kind);
  }
});

test("the store reads permissions from the settings, and a master table from the capabilities", () => {
  const access = new Access({ me: GM });
  const store = new ObjectStore(access);
  const table = { id: 1, name: "Inn", settings: { player_permissions: { edit_all: true } }, ext: {} };
  store.apply({ type: "state", me: GM, capabilities: [...OFFLINE_CAPABILITIES], table, objects: [] });
  assert.equal(store.isMaster, false);
  assert.equal(access.permissions.edit_all, true);
  store.apply({ type: "table.updated", table: { ...table, settings: { player_permissions: { edit_all: false } } } });
  assert.equal(access.permissions.edit_all, false);
  store.apply({ type: "state", me: GM, capabilities: ["core", "fog"], table, objects: [] });
  assert.equal(store.isMaster, true, "no players: a master plot's table");
  store.apply({ type: "state", me: GM, table, objects: [] });
  assert.equal(store.isMaster, false, "a state without capabilities is no master table");
});

test("object.unknown drops the stale copy; other refusals show the last confirmed state again", () => {
  const store = new ObjectStore(new Access({ me: PLAYER }));
  /** @type {string[]} */
  const log = [];
  const fake = (id) => ({ id, data: { id }, destroy: () => log.push(`destroy ${id}`), setData: () => log.push(`revert ${id}`) });
  for (const id of ["gone", "kept"]) {
    store.objects.set(id, /** @type {any} */ (fake(id)));
    store.confirmed.set(id, /** @type {any} */ ({ id }));
  }
  /** @type {any[]} */
  const errors = [];
  store.on("error", (error) => errors.push(error));
  store.apply({ type: "error", message: "unknown object", code: ERROR.objectUnknown, id: "gone" });
  store.apply({ type: "error", message: "not allowed to move this object", code: ERROR.roleDenied, id: "kept" });
  assert.equal(store.objects.has("gone"), false);
  assert.equal(store.objects.has("kept"), true);
  assert.deepEqual(log, ["destroy gone", "revert kept"]);
  assert.deepEqual(errors.map((error) => error.code), [ERROR.objectUnknown, ERROR.roleDenied], "the table decides what to show");
});

test("the table shows no notice for object.unknown and refreshes the tracker for combat.inactive", async () => {
  const { fakeStore, fakeTable } = await import("./fakes.mjs");
  /** @type {string[]} */
  const notices = [];
  let refreshed = 0;
  const store = fakeStore({ me: GM });
  const table = fakeTable({ store, hud: { notify: (text) => notices.push(text) }, combat: { refresh: () => (refreshed += 1) } });
  table._bindStore();
  store.apply({ type: "error", message: "unknown object", code: ERROR.objectUnknown, id: "gone" });
  store.apply({ type: "error", message: "no combat is running", code: ERROR.combatInactive });
  assert.deepEqual([notices, refreshed], [[], 1]);
  store.apply({ type: "error", message: "only the game master may do this", code: ERROR.roleDenied });
  assert.deepEqual(notices, ["only the game master may do this"]);
});

test("OfflineSync plays the conformance scenarios hidden-unknown, object-move and table-settings", async () => {
  const objects = [token("trap", { hidden: true }), token("mira", { x: 100, y: 100 })];
  // hidden-unknown: a hidden token and a missing id get the same refusal; nothing moves.
  const alice = new OfflineSync({ table: { id: 1 }, me: PLAYER, objects: structuredClone(objects) });
  const hidden = await errorOf(alice, () => alice.update("trap", { x: 40 }));
  const missing = await errorOf(alice, () => alice.update("5a0e8f61-3c2b-4d7e-9f10-2b3c4d5e6f70", { x: 40 }));
  assert.deepEqual([hidden.code, { ...hidden, id: null }], [ERROR.objectUnknown, { ...missing, id: null }]);
  assert.equal(alice.objects.get("trap").x, 0);
  // object-move: alice moves the token she controls, bob may not.
  const [moved] = await answers(alice, () => alice.update("mira", { x: 160, y: 120 }));
  assert.deepEqual([moved.type, moved.object.x, moved.object.y], ["object.upserted", 160, 120]);
  const bob = new OfflineSync({ table: { id: 1 }, me: { user_id: 3, is_gm: false }, objects: structuredClone(objects) });
  assert.deepEqual(await errorOf(bob, () => bob.update("mira", { x: 0, y: 0 })), { message: "not allowed to move this object", code: ERROR.roleDenied, id: "mira" });
  assert.equal(bob.objects.get("mira").x, 100);
  // table-settings: the GM's patch merges, a player's is refused and changes nothing.
  const gm = new OfflineSync({ table: { id: 1, name: "Inn" } });
  const [updated] = await answers(gm, () => gm.updateTable({ name: "Crypt", settings: { background_color: "#102030", pattern: { enabled: true } } }));
  assert.deepEqual([updated.table.name, updated.table.settings.background_color, updated.table.settings.pattern.enabled], ["Crypt", "#102030", true]);
  assert.equal(typeof updated.table.settings.pattern.key, "string");
  assert.deepEqual(await errorOf(alice, () => alice.updateTable({ settings: { cursors: false } })), { message: "only the game master may do this", code: ERROR.roleDenied });
  assert.notEqual(alice.table.settings.cursors, false);
});

test("a player's update is checked like the server's: the move, the fields, the table's switches", async () => {
  const objects = [
    token("own"),
    token("locked", { locked: true }),
    note("mine", { controlled_by: [2], data: { text: "a", style: "papers:parchment" } }),
    { ...token("pin"), kind: "markers:marker", created_by_id: 2, data: { style: "markers:pin" } },
    { ...token("other-pin"), kind: "markers:marker", created_by_id: 9, data: { style: "markers:pin" } },
  ];
  const player = new OfflineSync({ table: { id: 1 }, me: PLAYER, objects: structuredClone(objects) });
  const cases = [
    ["locked", { x: 1 }, "not allowed to move this object", ERROR.objectLocked],
    ["own", { hidden: true }, "not allowed to change hidden", ERROR.roleDenied],
    ["own", { name: "Me" }, "not allowed to change name", ERROR.roleDenied],
    ["own", { colour: 1 }, "not allowed to change colour", ERROR.payloadInvalid],
    ["mine", { data: { text: "b" } }, "Players may not change the text of a note.", ERROR.roleDenied],
    ["mine", { data: { secret: 1 } }, "Players may not change this on a note.", ERROR.roleDenied],
    ["other-pin", { x: 1 }, "not allowed to move this object", ERROR.roleDenied],
  ];
  for (const [id, patch, message, code] of cases) {
    assert.deepEqual(await errorOf(player, () => player.update(id, patch)), { message, code, id }, `${id} ${JSON.stringify(patch)}`);
  }
  for (const [id, patch] of [["own", { x: 5 }], ["mine", { x: 5, data: { text: "a" } }], ["pin", { x: 5 }]]) {
    const [answer] = await answers(player, () => player.update(id, patch));
    assert.equal(answer.type, "object.upserted", `${id} ${JSON.stringify(patch)}`);
  }
  // While players edit everything, every unlocked object moves and changes, but the GM's fields.
  const editor = new OfflineSync({ table: { id: 1, settings: { player_permissions: { edit_all: true } } }, me: { user_id: 3, is_gm: false }, objects: structuredClone(objects) });
  assert.equal((await answers(editor, () => editor.update("own", { name: "Hers" })))[0].type, "object.upserted");
  assert.equal((await errorOf(editor, () => editor.update("own", { locked: true }))).code, ERROR.roleDenied);
  // A field only a new object takes is no update's, not even the GM's.
  const gm = new OfflineSync({ table: { id: 1 }, objects: structuredClone(objects) });
  const source = { provider: "fake", kind: "character", id: "c1" };
  assert.deepEqual(await errorOf(gm, () => gm.update("own", { source })), { message: "not allowed to change source", code: ERROR.payloadInvalid, id: "own" });
  assert.equal((await errorOf(editor, () => editor.update("own", { source }))).code, ERROR.payloadInvalid);
});

test("ids, copies and initiative rolls are refused in the server's order", async () => {
  const objects = [token("own"), token("theirs", { controlled_by: [9] }), note("n1"), { ...note("m"), kind: "measure:measure", controlled_by: [9] }];
  const gm = new OfflineSync({ table: { id: 1 }, objects: structuredClone(objects) });
  assert.equal((await errorOf(gm, () => gm.convert(["nope", "nope"], "gminfo:gminfo"))).message, "ids must not repeat", "repeats before the lookup");
  const player = new OfflineSync({ table: { id: 1 }, me: PLAYER, objects: structuredClone(objects) });
  // Copy: the kind first (tokens only with edit_all), then the move.
  assert.deepEqual(await errorOf(player, () => player.duplicate(["own"], 0, 0)), { message: "only the game master may do this", code: ERROR.roleDenied });
  assert.deepEqual(await errorOf(player, () => player.duplicate(["m"], 0, 0)), { message: "not allowed to move this object", code: ERROR.roleDenied });
  // combat.roll: only who "npcs", and only tokens in the combat.
  await answers(gm, () => gm.combat({ type: "combat.add", token_ids: ["own"] }));
  assert.equal((await errorOf(gm, () => gm.combat(/** @type {any} */ ({ type: "combat.roll", who: "all" })))).message, "who must be npcs");
  assert.equal((await errorOf(gm, () => gm.combat({ type: "combat.roll", token_ids: ["own", "theirs"] }))).message, "this token is not in the combat");
});
