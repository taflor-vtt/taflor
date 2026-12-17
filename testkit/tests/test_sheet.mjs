// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// connectSheet (src/taflor-sheet.js), the page's side of the sheet protocol: against the table's
// own SheetChannel, frame to table and back, as a sandboxed sheet page talks to the table.
import assert from "node:assert/strict";
import test from "node:test";

import { connectSheet, fakeSheetTable, SheetError } from "../index.js";
import { SheetChannel } from "../../server/taflor_server/static/table/js/sheets/channel.js";

const TABLE = "https://table.example";
const ACTOR = "6f1c0e5a-1111-4222-8333-944455556666";
const ref = { provider: "docs", kind: "actor", id: ACTOR };

/** A window that delivers `message` events to its listeners, a tick later as browsers do. */
function fakeWindow(origin) {
  const listeners = new Set();
  return {
    location: { origin, href: `${origin}/` },
    addEventListener: (type, fn) => type === "message" && listeners.add(fn),
    removeEventListener: (_type, fn) => listeners.delete(fn),
    setTimeout: (fn, ms) => setTimeout(fn, ms).unref(),
    clearTimeout: (id) => clearTimeout(id),
    deliver(event) {
      setImmediate(() => [...listeners].forEach((fn) => fn(event)));
    },
    listeners,
  };
}

/**
 * The table's window and a sandboxed frame's, wired as the browser does: the frame's messages
 * come from origin "null", the table's from its own.
 */
function wire({ sync, token = null } = {}) {
  const table = fakeWindow(TABLE);
  const page = fakeWindow("null");
  // The frame's window as the table sees it (frame.contentWindow), and the table's as the page does.
  const contentWindow = { postMessage: (data) => page.deliver({ source: page.parent, origin: TABLE, data: structuredClone(data) }) };
  page.parent = { postMessage: (data) => table.deliver({ source: contentWindow, origin: "null", data: structuredClone(data) }) };
  const seen = { notices: [] };
  const channel = new SheetChannel({
    frame: /** @type {any} */ ({ contentWindow }),
    ref,
    token,
    sandboxed: true,
    url: "/plugin-frames/pbta/1.0.0/frames/actor.html",
    origins: [],
    plugin: "pbta",
    sync,
    capabilities: () => new Set(["dice", "docs"]),
    context: () => ({ lang: "en", theme: { skin: "", tokens: {} } }),
    onNotice: (message) => seen.notices.push(message),
    window: /** @type {any} */ (table),
  });
  return { table, page, channel, seen, contentWindow };
}

/** A socket that answers like the server. */
function serverSync() {
  const sent = [];
  return {
    sent,
    request: async (message) => {
      sent.push(message);
      if (message.type === "doc.get") return { type: "doc.got", doc: { id: message.id, parent: null, revision: 3, data: { name: "Mara" } } };
      if (message.type === "roll") return { type: "dice.rolled", total: 8, label: message.label };
      return { type: "error", code: "internal.error", message: "?" };
    },
    send: () => true,
    on: () => () => {},
  };
}

test("connect, then a document, a roll and a refused roll, each paired with its answer", async () => {
  const sync = serverSync();
  const { page, channel, seen } = wire({ sync, token: "tok-1" });
  const connecting = connectSheet({ caps: ["refresh"], window: /** @type {any} */ (page) });
  channel.hello();
  const sheet = await connecting;
  assert.deepEqual([sheet.ref, sheet.token, sheet.lang, sheet.origin], [ref, "tok-1", "en", TABLE]);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(channel.state, "ready");

  const doc = await sheet.get(ACTOR);
  assert.equal(doc.data.name, "Mara");
  const { roll } = await sheet.roll("2d6", { label: "Act" });
  assert.equal(roll.total, 8);
  assert.deepEqual(sync.sent.at(-1), { type: "roll", expression: "2d6", label: "Act", actor: ref, token: "tok-1" });
  const refused = sheet.request("roll.request", { spec: "2d6", label: "", actorRef: { ...ref, id: "6f1c0e5a-1111-4222-8333-000000000000" } });
  await assert.rejects(refused, (error) => error instanceof SheetError && error.code === "role.denied");

  const refreshed = new Promise((resolve) => sheet.on("refresh", resolve));
  channel.refresh("hp");
  assert.equal((await refreshed).reason, "hp");
  sheet.send("notice", { message: "Saved" });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(seen.notices, ["Saved"]);
  sheet.disconnect();
  channel.dispose();
});

/** A sheet on a socket that answers when the test says so, else gives up as `SyncClient` does. */
async function slowTable(t) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const settle = async () => { for (let n = 0; n < 6; n += 1) await new Promise((resolve) => setImmediate(resolve)); };
  let answer = (_reply) => {};
  const sync = {
    request: (message, { timeout = 15000 } = {}) => new Promise((resolve, reject) => {
      // The table also subscribes to the sheet's documents meanwhile.
      if (message.type === "roll") answer = resolve;
      setTimeout(() => reject(new Error("no answer")), timeout);
    }),
    send: () => true,
    on: () => () => {},
  };
  const { page, channel } = wire({ sync });
  const connecting = connectSheet({ window: /** @type {any} */ (page) });
  channel.hello();
  const sheet = await connecting;
  await settle();
  const outcome = (promise) => {
    const seen = { state: "waiting", value: /** @type {any} */ (null) };
    promise.then((value) => Object.assign(seen, { state: "answered", value }), (error) => Object.assign(seen, { state: "refused", value: error.message }));
    return seen;
  };
  const pass = async (ms) => { await settle(); t.mock.timers.tick(ms); await settle(); };
  return { sheet, page, outcome, pass, settle, answer: (reply) => answer(reply) };
}

test("a roll whose answer is late still reaches the sheet", async (t) => {
  const { sheet, outcome, pass, settle, answer } = await slowTable(t);
  for (const roll of [() => sheet.roll("2d6"), () => sheet.request("roll.request", { spec: "2d6", label: "", actorRef: ref })]) {
    const seen = outcome(roll());
    await pass(110_000);
    assert.equal(seen.state, "waiting");
    answer({ type: "dice.rolled", total: 8 });
    await settle();
    assert.deepEqual([seen.state, seen.value.roll.total], ["answered", 8]);
  }
  // A document is read again without harm, so that still ends after 15 s.
  const read = outcome(sheet.get(ACTOR));
  await pass(15_000);
  assert.equal(read.state, "refused");
});

test("without any answer the table says so, before the sheet gives up on its own", async (t) => {
  const { sheet, outcome, pass } = await slowTable(t);
  const seen = outcome(sheet.roll("2d6"));
  await pass(120_000);
  assert.deepEqual(seen, { state: "refused", value: "the table got no answer" });
});

test("a sheet whose table hangs gives up on a roll after 150 s", async (t) => {
  const { sheet, page, outcome, pass } = await slowTable(t);
  // The table's page takes no message at all.
  page.parent.postMessage = () => {};
  const seen = outcome(sheet.roll("2d6"));
  await pass(149_000);
  assert.equal(seen.state, "waiting");
  await pass(1_000);
  assert.deepEqual(seen, { state: "refused", value: "the table did not answer" });
});

test("a hello from anyone but the parent, or naming another origin, is not taken", async () => {
  const page = fakeWindow("null");
  const posted = [];
  page.parent = { postMessage: (data, origin) => posted.push([data.type, origin]) };
  const connecting = connectSheet({ window: /** @type {any} */ (page) });
  const hello = { proto: "taflor-sheet", v: 1, type: "hello", versions: [1], origin: TABLE, lang: "en", theme: { skin: "", tokens: {} }, ref };
  page.deliver({ source: {}, origin: TABLE, data: hello });
  page.deliver({ source: page.parent, origin: "https://evil.example", data: hello });
  page.deliver({ source: page.parent, origin: TABLE, data: { ...hello, versions: [2] } });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(posted, []);
  page.deliver({ source: page.parent, origin: TABLE, data: hello });
  const sheet = await connecting;
  assert.deepEqual(posted, [["ready", TABLE]]);
  sheet.disconnect();
});

const ITEM = "6f1c0e5a-1111-4222-8333-944455557777";
const turn = (ms = 0) => new Promise((resolve) => setTimeout(resolve, ms));

test("the fake table: documents, patches, conflicts and rolls, over the table's own channel", async () => {
  const table = fakeSheetTable({ docs: [{ id: ACTOR, name: "Mara", data: { hope: 2, cards: ["a"] } }], token: "tok-1", roll: ({ expression }) => ({ total: 9, expression }) });
  const connecting = connectSheet({ window: table.window });
  table.open();
  const sheet = await connecting;
  assert.deepEqual([sheet.ref, sheet.token], [ref, "tok-1"]);
  const doc = await sheet.get(ACTOR);
  const next = await sheet.update(ACTOR, doc.revision, [
    { op: "replace", path: "/data/hope", value: 3 },
    { op: "add", path: "/data/cards/-", value: "b" },
    { op: "remove", path: "/data/cards/0" },
  ]);
  assert.deepEqual([next.revision, next.data], [2, { hope: 3, cards: ["b"] }]);
  assert.deepEqual(table.doc(ACTOR).data, next.data);
  await assert.rejects(sheet.update(ACTOR, 1, [{ op: "replace", path: "/name", value: "x" }]), { code: "doc.conflict" });
  assert.equal((await sheet.roll("2d12")).roll.total, 9);
  sheet.disconnect();
  table.close();
});

test("refresh comes for other people's changes, not for the page's own", async () => {
  const table = fakeSheetTable({ docs: [{ id: ACTOR, data: { hope: 2 } }, { id: ITEM, type: "item", parent: ACTOR }] });
  const connecting = connectSheet({ caps: ["refresh"], window: table.window });
  table.open();
  const sheet = await connecting;
  let refreshed = 0;
  sheet.on("refresh", () => (refreshed += 1));
  const doc = await sheet.get(ACTOR);
  await turn(1100);
  await sheet.update(ACTOR, doc.revision, [{ op: "replace", path: "/data/hope", value: 3 }]);
  await turn(120);
  assert.equal(refreshed, 0);
  table.change(ACTOR, { hope: 4 });
  table.change(ACTOR, { hope: 5 });
  table.change(ITEM, { worn: true });
  await turn(120);
  assert.equal(refreshed, 1);
  sheet.disconnect();
  table.close();
});

test("content: the packs of hello, a JSON file parsed, a .bin as bytes, refusals with their codes", async () => {
  const big = { entries: Array.from({ length: 1000 }, (_, id) => ({ id, text: "ä".repeat(500) })) };
  const table = fakeSheetTable({
    docs: [{ id: ACTOR }],
    packs: [{ id: "pack", version: "1.2.0", title: "Pack", files: { "data/big.json": big, "data/a b.bin": new Uint8Array([1, 2, 3]), "data/broken.json": new Uint8Array([123]) } }],
  });
  const connecting = connectSheet({ window: table.window });
  table.open();
  const sheet = await connecting;
  assert.deepEqual(sheet.content, [{ id: "pack", version: "1.2.0", title: "Pack" }]);
  assert.ok(new TextEncoder().encode(JSON.stringify(big)).byteLength > 1_000_000);
  assert.deepEqual(await sheet.getContent("pack", "data/big.json"), big);
  assert.deepEqual([...new Uint8Array(await sheet.getContent("pack", "data/a b.bin"))], [1, 2, 3]);
  await assert.rejects(sheet.getContent("pack", "data/broken.json"), (error) => error instanceof SheetError && error.code === "payload.invalid");
  await assert.rejects(sheet.getContent("pack", "data/none.json"), { code: "object.unknown" });
  await assert.rejects(sheet.getContent("other", "data/big.json"), { code: "object.unknown" });
  await assert.rejects(sheet.getContent("pack", "../other/1.0.0/a.json"), { code: "payload.invalid" });
  sheet.disconnect();
  table.close();
});

test("getContent waits 120 s from the call on, whether the table loads the file or keeps it in line", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  // A table that takes the requests and answers none, as for a file that stays in line.
  const listeners = new Set();
  const parent = { postMessage: () => {} };
  const origin = "https://table.example";
  const window = { parent, setTimeout, clearTimeout, addEventListener: (_type, fn) => listeners.add(fn), removeEventListener: (_type, fn) => listeners.delete(fn) };
  const connecting = connectSheet({ window });
  const hello = { proto: "taflor-sheet", v: 1, type: "hello", versions: [1], origin, lang: "en", theme: {}, ref: {}, caps: ["content"], content: [{ id: "pack", version: "1.0.0", title: "Pack" }] };
  listeners.forEach((fn) => fn({ source: parent, origin, data: hello }));
  const sheet = await connecting;
  const codes = [];
  const ask = (path) => sheet.getContent("pack", path).catch((error) => codes.push([path, error.code]));
  const first = ask("a.json");
  t.mock.timers.tick(60_000);
  const second = ask("b.json");
  t.mock.timers.tick(59_999);
  await Promise.resolve();
  assert.deepEqual(codes, []);
  t.mock.timers.tick(1);
  await first;
  assert.deepEqual(codes, [["a.json", "internal.error"]]);
  t.mock.timers.tick(60_000);
  await second;
  assert.deepEqual(codes, [["a.json", "internal.error"], ["b.json", "internal.error"]]);
});

test("an older table has no packs: content is null, and getContent is refused at once", async () => {
  const table = fakeSheetTable({ docs: [{ id: ACTOR }], packs: null });
  const connecting = connectSheet({ window: table.window });
  table.open();
  const sheet = await connecting;
  assert.equal(sheet.content, null);
  await assert.rejects(sheet.getContent("pack", "data/a.json"), { code: "capability.missing" });
  sheet.disconnect();
  table.close();
});

const CREATABLE = [{ type: "actor", subtype: "adversary", title: "Adversary" }];
const other = (n) => `6f1c0e5a-1111-4222-8333-00000000000${n}`;

test("the other documents of the system: list, follow, create, and what the user can't see", async () => {
  const table = fakeSheetTable({
    docs: [
      { id: ACTOR, type: "actor", subtype: "character", name: "Mara", data: { stress: 2, notes: "long" } },
      { id: other(1), type: "actor", subtype: "character", name: "Ben", data: { stress: 1 }, access: 2 },
      { id: other(2), type: "actor", subtype: "character", name: "Secret", access: 0 },
      { id: other(3), type: "actor", subtype: "gm-board", name: "Board" },
    ],
    creatable: CREATABLE,
    gm: false,
  });
  const connecting = connectSheet({ window: table.window });
  table.open();
  const sheet = await connecting;
  assert.deepEqual(sheet.docs, { gm: false, creatable: CREATABLE });
  const names = async (...subtypes) => (await sheet.list({ type: "actor", subtypes })).map((doc) => doc.name);
  assert.deepEqual(await names("gm-board", "character"), ["Board", "Mara", "Ben"]);
  const listed = await sheet.list({ type: "actor", subtypes: ["character"] }, { fields: ["/data/stress"], follow: true });
  assert.deepEqual(listed.map((doc) => doc.data), [{ stress: 2 }, { stress: 1 }]);
  await assert.rejects(sheet.update(other(1), 1, [{ op: "remove", path: "/data/stress" }]), { code: "doc.forbidden" });
  for (const id of [other(2), other(9)]) await assert.rejects(sheet.get(id), { code: "object.unknown", message: "unknown document" });
  const news = [];
  sheet.on("refresh", ({ reason, docs }) => news.push([reason, docs]));
  await turn(1100);
  table.change(other(1), { stress: 3 });
  await turn(120);
  assert.deepEqual(news, [["document", [other(1)]]]);
  const wolf = await sheet.create({ type: "actor", subtype: "adversary", name: "Wolf", data: { hp: 4 } });
  assert.deepEqual([wolf.name, table.doc(wolf.id).data], ["Wolf", { hp: 4 }]);
  await assert.rejects(sheet.create({ type: "actor", subtype: "gm-board", name: "x" }), { code: "doc.forbidden" });
  sheet.disconnect();
  table.close();
});

test("without the permission, or on an older table, docs is null and list and create are refused at once", async () => {
  const table = fakeSheetTable({ docs: [{ id: ACTOR }, { id: other(1) }] });
  const connecting = connectSheet({ window: table.window });
  table.open();
  const sheet = await connecting;
  assert.equal(sheet.docs, null);
  await assert.rejects(sheet.list({ type: "actor" }), { code: "capability.missing" });
  await assert.rejects(sheet.create({ type: "actor", subtype: "x", name: "x" }), { code: "capability.missing" });
  await assert.rejects(sheet.get(other(1)), { code: "object.unknown" });
  sheet.disconnect();
  table.close();
});
