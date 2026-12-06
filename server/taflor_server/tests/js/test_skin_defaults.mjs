// A skin's defaults (SPEC §7.6, G13): its frame on the tokens of whoever chose no frame
// (`looks.frames_unset`), its pattern on a cloth whose pattern the table never set
// (`settings.unset`). A choice made on purpose wins, and a server without the marks (before
// 0.7.0) counts every value as chosen.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.HTMLElement ??= Element;
await (await import("./bundled.mjs")).startBundled("cloth-patterns", "token-frames");
const { tablePattern, setSkinPattern, PATTERN_DEFAULTS } = await import("../../static/table/js/clothPatterns.js");
const { tokenLooks } = await import("../../static/table/js/objects/tokenFrames.js");
const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");

const ALL_UNSET = ["pattern.enabled", "pattern.key", "pattern.color", "pattern.opacity", "pattern.scale"];
const token = (frameUser, data = {}) => ({ owner: frameUser === null ? null : { user_ids: [frameUser], frame_user_id: frameUser }, data });

test("an unset pattern takes the skin's, switched on; a chosen one wins", () => {
  const skin = "cloth-patterns:planks";
  // A new table: nothing set.
  assert.deepEqual(tablePattern({ pattern: PATTERN_DEFAULTS, unset: ALL_UNSET }, skin), { ...PATTERN_DEFAULTS, enabled: true, key: skin });
  // The GM changed the opacity only: the key and the switch are still the skin's.
  assert.deepEqual(tablePattern({ pattern: { ...PATTERN_DEFAULTS, opacity: 0.5 }, unset: ["pattern.enabled", "pattern.key"] }, skin), {
    ...PATTERN_DEFAULTS,
    opacity: 0.5,
    enabled: true,
    key: skin,
  });
  // The GM switched the pattern off: the skin's key, but off.
  assert.deepEqual(tablePattern({ pattern: PATTERN_DEFAULTS, unset: ["pattern.key"] }, skin), { ...PATTERN_DEFAULTS, key: skin });
  // The GM chose linen on purpose.
  const chosen = { ...PATTERN_DEFAULTS, enabled: true };
  assert.deepEqual(tablePattern({ pattern: chosen, unset: ["pattern.color"] }, skin), chosen);
  // An older server sends no marks: every value counts as chosen.
  assert.deepEqual(tablePattern({ pattern: PATTERN_DEFAULTS }, skin), PATTERN_DEFAULTS);
  // No skin, or a skin pattern no plugin registers: the table's own.
  assert.deepEqual(tablePattern({ pattern: PATTERN_DEFAULTS, unset: ALL_UNSET }, null), PATTERN_DEFAULTS);
  assert.deepEqual(tablePattern({ pattern: PATTERN_DEFAULTS, unset: ALL_UNSET }, "linen"), PATTERN_DEFAULTS);
});

test("the page's skin pattern is the default of tablePattern, and switching skins changes only the unset", () => {
  const unset = { pattern: PATTERN_DEFAULTS, unset: ALL_UNSET };
  const chosen = { pattern: { ...PATTERN_DEFAULTS, enabled: true, key: "cloth-patterns:hex" }, unset: [] };
  setSkinPattern("cloth-patterns:planks");
  assert.equal(tablePattern(unset).key, "cloth-patterns:planks");
  assert.equal(tablePattern(chosen).key, "cloth-patterns:hex");
  setSkinPattern("cloth-patterns:marble");
  assert.equal(tablePattern(unset).key, "cloth-patterns:marble");
  assert.equal(tablePattern(chosen).key, "cloth-patterns:hex");
  setSkinPattern(null);
  assert.deepEqual(tablePattern(unset), PATTERN_DEFAULTS);
});

test("the skin's frame goes on the tokens of whoever chose none; a chosen frame wins", () => {
  const changes = [];
  tokenLooks.on("change", () => changes.push(1));
  tokenLooks.set({ gm: "classic", gm_id: 1, frames: { 1: "classic", 5: "classic", 6: "token-frames:vine" }, frames_unset: [1, 5] });
  tokenLooks.setSkinFrame("token-frames:rivets");
  // GM's tokens (unowned) and player 5's: the skin's; player 6 chose vine.
  assert.equal(tokenLooks.frameFor(token(null)), "token-frames:rivets");
  assert.equal(tokenLooks.frameFor(token(5)), "token-frames:rivets");
  assert.equal(tokenLooks.frameFor(token(6)), "token-frames:vine");
  // A token's own frame (the GM's per-token choice) wins over everything.
  assert.equal(tokenLooks.frameFor(token(5, { frame: "token-frames:wood" })), "token-frames:wood");
  // Another skin: only the unset change.
  tokenLooks.setSkinFrame("token-frames:ember");
  assert.equal(tokenLooks.frameFor(token(5)), "token-frames:ember");
  assert.equal(tokenLooks.frameFor(token(6)), "token-frames:vine");
  // No skin: the default again.
  tokenLooks.setSkinFrame(null);
  assert.equal(tokenLooks.frameFor(token(5)), "classic");
  assert.ok(changes.length >= 3);
  // A player who chose classic on purpose keeps it under a skin.
  tokenLooks.set({ gm: "classic", gm_id: 1, frames: { 1: "classic", 5: "classic" }, frames_unset: [1] });
  tokenLooks.setSkinFrame("token-frames:rivets");
  assert.equal(tokenLooks.frameFor(token(5)), "classic");
  assert.equal(tokenLooks.frameFor(token(null)), "token-frames:rivets");
  // Looks without marks (an older server): every frame is chosen.
  tokenLooks.set({ gm: "classic", gm_id: 1, frames: { 1: "classic", 5: "classic" } });
  assert.equal(tokenLooks.frameFor(token(5)), "classic");
  assert.equal(tokenLooks.frameFor(token(null)), "classic");
  // Without a gm_id (the sandbox's own looks) the GM's frame is chosen.
  tokenLooks.set({ gm: "classic", gm_id: null, frames: {}, frames_unset: [1] });
  assert.equal(tokenLooks.frameFor(token(null)), "classic");
  tokenLooks.setSkinFrame(null);
});

test("OfflineSync keeps settings.unset like the server: the page's list, else what it leaves out", () => {
  const me = { user_id: 1, is_gm: true };
  const fresh = new OfflineSync({ table: { id: 1, name: "T", settings: {} }, me });
  assert.deepEqual(fresh.table.settings.unset, ALL_UNSET);
  const listed = new OfflineSync({ table: { id: 1, name: "T", settings: { pattern: PATTERN_DEFAULTS, unset: ["pattern.key", "bogus"] } }, me });
  assert.deepEqual(listed.table.settings.unset, ["pattern.key"]);
  // An older server's complete settings without the list: everything chosen.
  const older = new OfflineSync({ table: { id: 1, name: "T", settings: { pattern: PATTERN_DEFAULTS } }, me });
  assert.deepEqual(older.table.settings.unset, []);
  const updates = [];
  fresh.on("table", (table) => updates.push(table));
  fresh.updateTable({ settings: { pattern: { opacity: 0.5 } } });
  assert.deepEqual(fresh.table.settings.unset, ["pattern.enabled", "pattern.key", "pattern.color", "pattern.scale"]);
});

test("a bare default id that names nothing gets a console warning, once per pattern", (t) => {
  const warn = t.mock.method(console, "warn", () => {});
  t.after(() => {
    setSkinPattern(null);
    tokenLooks.setSkinFrame(null);
  });
  // Bare ids are the core's alone: "planks" is cloth-patterns' and needs its prefix.
  setSkinPattern("planks");
  setSkinPattern("planks");
  assert.equal(warn.mock.callCount(), 1);
  assert.match(warn.mock.calls[0].arguments[0], /"planks" is no pattern.*"cloth-patterns:planks"/);
  // A full id is fine, registered or not yet (its plugin may come later).
  setSkinPattern("cloth-patterns:planks");
  setSkinPattern("later-plugin:stripes");
  tokenLooks.setSkinFrame("token-frames:vine");
  tokenLooks.setSkinFrame("later-plugin:gold");
  // The core's own bare frame is fine.
  tokenLooks.setSkinFrame("classic");
  assert.equal(warn.mock.callCount(), 1);
  tokenLooks.setSkinFrame("vine");
  assert.equal(warn.mock.callCount(), 2);
  assert.match(warn.mock.calls[1].arguments[0], /"vine" is no frame/);
});
