// What a table shows of its members' looks: the presence dots' colours, markers that follow their
// creator's colour, and whose frame the game master's tokens wear; and the looks a user last gave
// notes and text labels, remembered for the next one.
import assert from "node:assert/strict";
import test from "node:test";

const { fakeStore, fakeTable } = await import("./fakes.mjs");
// The papers and fonts of the bundled `papers` plugin, as on the page.
await (await import("./bundled.mjs")).startBundled("papers");
const { PresenceDots } = await import("../../static/table/js/PresenceDots.js");
const { readFrame, readTokenFrame, tokenLooks } = await import("../../static/table/js/objects/tokenFrames.js");
const { startBundled } = await import("./bundled.mjs");

/** Start a bundled frame plugin as the page does; returns what stops it again. @param {string} id */
async function startFramePlugin(id) {
  const [mounted] = await startBundled(id);
  return () => mounted.unmount();
}
const { automaticColor, setUserColors } = await import("../../static/table/js/userColors.js");
const { RememberedLooks } = await import("../../static/table/js/rememberedLooks.js");

/** @param {object} fields */
const person = (fields) => ({ key: "u7", user_id: 7, name: "x", role: "player", color: null, rtt: null, count: 1, ...fields });
const dotColor = (fields) => PresenceDots.prototype.color.call({}, person(fields));

test("a member's dot follows the looks, also back to the automatic colour", () => {
  setUserColors({ 7: "#112233" });
  for (const role of ["gm", "player"]) assert.equal(dotColor({ role }), "#112233");
  // The member gave the colour up: the looks drop it. A colour the server still sends with the
  // person (an entry made when they connected) must not bring it back.
  setUserColors({});
  for (const role of ["gm", "player"]) {
    assert.equal(dotColor({ role }), automaticColor(7));
    assert.equal(dotColor({ role, color: "#112233" }), automaticColor(7));
  }
});

test("a viewer's dot shows the colour sent with them, a visitor's is grey", () => {
  setUserColors({});
  assert.equal(dotColor({ role: "viewer", color: "#445566" }), "#445566");
  assert.equal(dotColor({ role: "viewer" }), automaticColor(7));
  assert.equal(dotColor({ role: "viewer", user_id: null, color: "#445566" }), "var(--table-muted)");
});

test("markers without a colour of their own are drawn again, nothing else", () => {
  const drawn = [];
  const object = (id, kind, data) => ({ id, kind, data: { id, kind, data }, renderContent: () => drawn.push(id) });
  const table = fakeTable({
    store: fakeStore({
      objects: [
        object("follows", "markers:marker", { group: "position", style: "markers:pin", color: null }),
        object("unset", "markers:marker", { group: "position", style: "markers:pin" }),
        object("keeps", "markers:marker", { group: "position", style: "markers:pin", color: "#ff6b6b" }),
        object("token", "token", {}),
        object("note", "note", { color: null }),
      ],
    }),
  });
  table._refreshMarkers();
  assert.deepEqual(drawn, ["follows", "unset"]);
});

test("the game master's tokens wear one frame: only its owner's choice shows on them", () => {
  const gm = (userId) => fakeTable({ store: fakeStore({ me: { user_id: userId, is_gm: true } }) });
  // The campaign's creator, or the author of a master plot: their frame is the GM's.
  tokenLooks.set({ gm: "token-frames:arcane", gm_id: 1, frames: { 5: "token-frames:vine" } });
  gm(1)._showOwnFrame("token-frames:gears");
  assert.equal(tokenLooks.gm, "token-frames:gears");
  assert.equal(tokenLooks.gmId, 1);
  assert.equal(tokenLooks.frames.get(5), "token-frames:vine");
  // Another game master of a master plot's table chooses a frame: the tokens keep the author's.
  tokenLooks.set({ gm: "token-frames:arcane", gm_id: 1, frames: {} });
  gm(2)._showOwnFrame("token-frames:gears");
  assert.equal(tokenLooks.gm, "token-frames:arcane");
  assert.equal(tokenLooks.gmId, 1);
  // Looks that name nobody (the sandbox): the frame is the user's own.
  tokenLooks.set({ gm: "token-frames:arcane", frames: {} });
  assert.equal(tokenLooks.gmId, null);
  gm(2)._showOwnFrame("token-frames:gears");
  assert.equal(tokenLooks.gm, "token-frames:gears");
  // A player's frame goes on the tokens they own, never on the GM's tokens.
  tokenLooks.set({ gm: "token-frames:arcane", gm_id: 1, frames: { 5: "token-frames:vine" } });
  const player = fakeTable({ store: fakeStore({ me: { user_id: 3, is_gm: false } }) });
  player._showOwnFrame("token-frames:neon");
  assert.equal(tokenLooks.gm, "token-frames:arcane");
  assert.equal(tokenLooks.gmId, 1);
  assert.equal(tokenLooks.frames.get(3), "token-frames:neon");
  assert.equal(tokenLooks.frames.get(5), "token-frames:vine");
});

test("a token wears the frame of its owner's frame user, else the GM's, unless it has its own", async (t) => {
  t.after(await startFramePlugin("token-frames"));
  tokenLooks.set({ gm: "token-frames:arcane", gm_id: 1, frames: { 3: "token-frames:vine" } });
  const owned = { owner: { user_ids: [3], frame_user_id: 3 }, data: {} };
  assert.equal(tokenLooks.frameFor(owned), "token-frames:vine");
  // A pet of user 3's character: owned by them, so it wears their frame too.
  assert.equal(tokenLooks.frameFor({ owner: { user_ids: [3, 4], frame_user_id: 3 }, data: {} }), "token-frames:vine");
  // A member without a choice of their own, an object without owner: the GM's frame.
  assert.equal(tokenLooks.frameFor({ owner: { user_ids: [4], frame_user_id: 4 }, data: {} }), "token-frames:arcane");
  assert.equal(tokenLooks.frameFor({ owner: null, data: {} }), "token-frames:arcane");
  assert.equal(tokenLooks.frameFor({ data: {} }), "token-frames:arcane");
  // The GM's own choice for this token wins.
  assert.equal(tokenLooks.frameFor({ ...owned, data: { frame: "token-frames:gears" } }), "token-frames:gears");
});

test("a frame nothing registered shows as classic and stays stored; its plugin registering later shows it", async (t) => {
  tokenLooks.set({ gm: "token-frames:arcane", gm_id: 1, frames: { 3: "token-frames:vine" } });
  const owned = { owner: { user_ids: [3], frame_user_id: 3 }, data: {} };
  assert.equal(readFrame("lava"), "classic");
  assert.equal(readFrame(7), "classic");
  assert.equal(readTokenFrame({ frame: "lava" }), "classic");
  assert.equal(readTokenFrame({ frame: "" }), null);
  // The looks came before the token-frames plugin (the page's order): classic until it registers.
  assert.equal(tokenLooks.frameFor(owned), "classic");
  assert.equal(tokenLooks.frameFor({ data: {} }), "classic");
  assert.equal(tokenLooks.frameFor({ data: { frame: "token-frames:gears" } }), "classic");
  assert.equal(tokenLooks.frames.get(3), "token-frames:vine", "the stored id stays");
  let changes = 0;
  const off = tokenLooks.on("change", () => (changes += 1));
  t.after(off);
  t.after(await startFramePlugin("token-frames"));
  assert.ok(changes > 0, "the tables redraw their frames");
  assert.equal(tokenLooks.frameFor(owned), "token-frames:vine");
  assert.equal(tokenLooks.frameFor({ data: {} }), "token-frames:arcane");
  assert.equal(tokenLooks.frameFor({ data: { frame: "token-frames:gears" } }), "token-frames:gears");
  // A sea frame is sea-pack's. A bare id is nobody's: the migration renamed stored ones (N1).
  t.after(await startFramePlugin("sea-pack"));
  assert.equal(readFrame("porthole"), "classic");
  assert.equal(readFrame("sea-pack:porthole"), "sea-pack:porthole");
});

test("a paper's look and a text label's are remembered apart", async (t) => {
  t.after(await startFramePlugin("sea-pack"));
  const looks = new RememberedLooks(() => 1);
  looks.remember("note", { style: "papers:parchment", font: "papers:serif", color: "#ffeeaa" });
  looks.remember("label", { size: "3xl", ink: "papers:red", font: "sea-pack:pirate", style: "label", color: "#000000" });
  // A label's look never names its style or a paper colour.
  assert.deepEqual(looks.get("note"), { style: "papers:parchment", font: "papers:serif", color: "#ffeeaa" });
  assert.deepEqual(looks.get("label"), { size: "3xl", ink: "papers:red", font: "sea-pack:pirate" });
  // A paper's look never takes the label style, even from a stale entry: "Note" adds a paper.
  looks.remember("note", { style: "label", ink: "papers:blue" });
  assert.deepEqual(looks.get("note"), { font: "papers:serif", color: "#ffeeaa" });
  // A bare id is unknown: only the one conversion of a stored record reads old ids.
  looks.remember("note", { font: "serif" });
  assert.deepEqual(looks.get("note"), { color: "#ffeeaa" });
});

test("a path's look is remembered and read by its kind id as well as by its look", () => {
  const looks = new RememberedLooks(() => 1);
  looks.remember("paths:path", { width: 4, nodes: [] });
  assert.deepEqual(looks.get("paths:path"), { width: 4 });
  assert.deepEqual(looks.get("path"), { width: 4 });
  looks.remember("dice:die", { skin: "dice-skins:light" });
  assert.deepEqual(looks.get(/** @type {any} */ ("dice:die")), {}, "no look of other kinds");
});

/** A localStorage of plain strings, as the browser's. */
function memoryStorage(entries = {}) {
  const values = new Map(Object.entries(entries));
  return {
    values,
    getItem: (/** @type {string} */ key) => values.get(key) ?? null,
    setItem: (/** @type {string} */ key, /** @type {string} */ value) => void values.set(key, String(value)),
    removeItem: (/** @type {string} */ key) => void values.delete(key),
  };
}

test("a record from before N1 is converted once through idsUpgrade.json, and stored with v 3", async (t) => {
  const { readFileSync } = await import("node:fs");
  const table = JSON.parse(readFileSync(new URL("../../static/table/js/idsUpgrade.json", import.meta.url), "utf8"));
  const old = {
    note: { style: "parchment", font: "pirate", size: "l", color: "#ffeeaa" },
    label: { font: "oldprint", ink: "red" },
    path: { style: "rope", start: "arrow", end: "none", motion: "own", width: 4 },
  };
  const storage = memoryStorage({ "table.looks.1": JSON.stringify(old), "table.looks.2": JSON.stringify({ v: 3, note: { font: "serif" } }) });
  const saved = globalThis.localStorage;
  globalThis.localStorage = /** @type {any} */ (storage);
  t.after(() => (globalThis.localStorage = saved));
  let loads = 0;
  const loadUpgrade = async () => (loads++, table);

  const looks = new RememberedLooks(() => 1, { loadUpgrade });
  looks.load();
  await looks.upgrading;
  const stored = JSON.parse(/** @type {string} */ (storage.getItem("table.looks.1")));
  assert.deepEqual(stored, {
    v: 3,
    note: { style: "papers:parchment", font: "sea-pack:pirate", size: "l", color: "#ffeeaa" },
    label: { font: "papers:oldprint", ink: "papers:red" },
    path: { style: "paths:rope", start: "paths:arrow", end: "none", motion: "own", width: 4 },
  });
  assert.deepEqual(looks.get("label"), { font: "papers:oldprint", ink: "papers:red" });

  // A converted record (or a new one) isn't converted again, and needs no table.
  const again = new RememberedLooks(() => 1, { loadUpgrade });
  again.load();
  const converted = new RememberedLooks(() => 2, { loadUpgrade });
  converted.load();
  assert.deepEqual([again.upgrading, converted.upgrading, loads], [null, null, 1]);
  assert.deepEqual(converted.looks, { v: 3, note: { font: "serif" } });
  const fresh = new RememberedLooks(() => 3, { loadUpgrade });
  fresh.remember("note", { font: "papers:serif" });
  assert.deepEqual(JSON.parse(/** @type {string} */ (storage.getItem("table.looks.3"))), { v: 3, note: { font: "papers:serif" } });
  assert.equal(loads, 1);
});

test("a look remembered while the conversion runs is kept; a table that doesn't load leaves the record", async (t) => {
  const storage = memoryStorage({ "table.looks.1": JSON.stringify({ note: { style: "sticky" } }), "table.looks.2": JSON.stringify({ note: { style: "sticky" } }) });
  const saved = globalThis.localStorage;
  globalThis.localStorage = /** @type {any} */ (storage);
  t.after(() => (globalThis.localStorage = saved));
  /** @type {(table: any) => void} */
  let resolve = () => {};
  const looks = new RememberedLooks(() => 1, { loadUpgrade: () => new Promise((done) => (resolve = done)) });
  looks.load();
  looks.remember("note", { font: "papers:serif" });
  resolve({ notePapers: { sticky: "papers:sticky" }, noteFonts: { serif: "papers:serif" } });
  await looks.upgrading;
  assert.deepEqual(JSON.parse(/** @type {string} */ (storage.getItem("table.looks.1"))), { note: { style: "papers:sticky", font: "papers:serif" }, v: 3 });

  const failing = new RememberedLooks(() => 2, { loadUpgrade: () => Promise.reject(new Error("offline")) });
  failing.load();
  await failing.upgrading;
  assert.deepEqual(JSON.parse(/** @type {string} */ (storage.getItem("table.looks.2"))), { note: { style: "sticky" } }, "tried again next time");
  assert.deepEqual(failing.get("note"), {}, "meanwhile the old id is unknown");
});
