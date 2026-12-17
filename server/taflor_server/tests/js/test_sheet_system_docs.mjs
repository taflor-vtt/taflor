// The documents of a system's sheet beyond its own (SPEC §7.14, the cap `docs`). The sheet is
// untrusted and everything goes over the user's socket, so most of this is about what a page must
// not reach and must not learn. What the server lets a person do is tested in documents/tests.
import assert from "node:assert/strict";
import test from "node:test";

import { SheetChannel } from "../../static/table/js/sheets/channel.js";
import { CREATES_PER_MINUTE, FOLLOWED_MAX, READS_PER_SECOND, WAITING_MAX, WRITES_PER_SECOND } from "../../static/table/js/sheets/systemDocs.js";

const uuid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const [ROOT, ANNA, BEN, BOARD, HIDDEN, FOREIGN, MISSING, STATE] = [1, 2, 3, 4, 5, 6, 7, 8].map(uuid);
const doc = (id, subtype, fields = {}) => ({ id, revision: 1, access: 3, system: "saga", type: "actor", subtype, schema_version: 1, name: subtype, data: { level: 1, due: [], bio: { text: "long", age: 4 } }, image_url: null, parent: null, ...fields });

/**
 * The server as far as a socket shows it: documents with the user's level (0: not readable), and
 * `page` documents per answer. `sent` is all it got.
 */
function fakeServer({ page = 500 } = {}) {
  const docs = new Map([
    doc(ROOT, "character"), doc(ANNA, "character"), doc(BEN, "character", { access: 2 }), doc(BOARD, "gm-board"),
    doc(HIDDEN, "character", { access: 0 }), doc(FOREIGN, "character", { system: "other" }),
    doc(STATE, "table", { type: "plugin-state" }),
  ].map((item) => [item.id, item]));
  const sent = [];
  const handlers = new Set();
  const subscriptions = new Map();
  const emit = (message) => [...handlers].forEach((handler) => handler(structuredClone(message)));
  let count = 0;
  const error = (code, message) => ({ type: "error", code, message });
  const answer = (message, request) => {
    const found = docs.get(message.id);
    const readable = found && found.access > 0;
    switch (message.type) {
      case "doc.subscribe": {
        const { ids, ...place } = message.query;
        if (message.cursor && !subscriptions.has(request)) return error("payload.invalid", "this cursor belongs to no open subscription");
        subscriptions.set(request, message.query);
        const all = [...docs.values()].filter((item) => item.access > 0 && (!ids || ids.includes(item.id)) && Object.entries(place).every(([key, value]) => item[key] === value) && (!message.cursor || item.id > message.cursor));
        return { type: "doc.subscribed", docs: all.slice(0, page), cursor: all.length > page ? all[page - 1].id : null };
      }
      case "doc.get":
        return readable ? { type: "doc.got", doc: found } : error("object.unknown", "Unbekanntes Dokument.");
      case "doc.update":
        if (!readable) return error("object.unknown", "Unbekanntes Dokument.");
        if (found.access < 3) return error("doc.forbidden", "Nur lesen.");
        if (message.base !== found.revision) return { ...error("doc.conflict", "changed"), revision: found.revision };
        docs.set(found.id, { ...found, revision: found.revision + 1 });
        return { type: "doc.upserted", doc: docs.get(found.id) };
      case "doc.create": {
        const made = { ...doc(uuid(100 + (count += 1)), message.doc.subtype), ...message.doc, data: { level: 1, ...message.doc.data } };
        docs.set(made.id, made);
        return { type: "doc.upserted", doc: made };
      }
      default:
        return error("type.unknown", "unknown");
    }
  };
  let requests = 0;
  let gate = Promise.resolve();
  return {
    /** The server takes its time with what comes from now on, until the function it gives is called. */
    hold() {
      let go;
      gate = new Promise((resolve) => (go = resolve));
      return go;
    },
    docs,
    sent,
    subscriptions,
    emit,
    /** Somebody else's change. */
    change(id, fields) {
      const next = { ...(docs.get(id) ?? doc(id, "character", { revision: 0 })), ...fields };
      next.revision += 1;
      docs.set(id, next);
      emit({ type: "doc.upserted", doc: next });
    },
    sync: {
      async request(message, { request = `q${(requests += 1)}` } = {}) {
        sent.push(message);
        await gate;
        const reply = { ...answer(message, request), request };
        if (reply.type !== "error") emit(reply);
        return structuredClone(reply);
      },
      send(message) {
        sent.push(message);
        if (message.type === "doc.unsubscribe") subscriptions.delete(message.request);
        return true;
      },
      on(_event, handler) {
        handlers.add(handler);
        return () => handlers.delete(handler);
      },
    },
  };
}

/** A sheet of ROOT on a fake clock, which `pass` moves. */
async function sheetOf(server, { documents = { gm: false, creatable: [{ type: "actor", subtype: "character", title: "Character", system: "saga" }] }, caps = ["refresh"], capabilities = ["docs"], plugin = "saga" } = {}) {
  let now = 0;
  let timers = [];
  const listeners = new Set();
  const posted = [];
  const contentWindow = { postMessage: (message) => posted.push(structuredClone(message)) };
  const channel = new SheetChannel({
    frame: { contentWindow }, ref: { provider: "docs", kind: "actor", id: ROOT }, token: null, sandboxed: true, url: "/f/a.html", origins: [],
    plugin, sync: server?.sync ?? null, documents, now: () => now,
    capabilities: () => new Set(capabilities), context: () => ({ lang: "en", theme: { skin: "", tokens: {} } }),
    window: {
      location: { origin: "https://table.example", href: "https://table.example/7/" },
      addEventListener: (_type, fn) => listeners.add(fn), removeEventListener: (_type, fn) => listeners.delete(fn),
      setTimeout: (fn, ms) => (timers.push({ id: timers.length + 1, at: now + ms, fn }), timers.length),
      clearTimeout: (id) => timers.forEach((timer) => timer.id === id && (timer.fn = () => {})),
    },
  });
  const settle = () => new Promise((resolve) => setImmediate(resolve));
  const send = (type, payload) => listeners.forEach((fn) => fn({ source: contentWindow, origin: "null", data: { proto: "taflor-sheet", v: 1, type, ...payload } }));
  let asked = 0;
  const sheet = {
    channel,
    posted,
    send,
    async pass(ms) {
      const until = now + ms;
      for (;;) {
        await settle();
        const next = timers.filter((timer) => timer.fn && timer.at <= until).sort((a, b) => a.at - b.at)[0];
        if (!next) break;
        now = Math.max(now, next.at);
        const { fn } = next;
        next.fn = null;
        fn();
      }
      now = until;
      await settle();
    },
    /** A request without waiting; its answer is `answer(id)` later. */
    start(type, payload) {
      const id = `r${(asked += 1)}`;
      send(type, { id, ...payload });
      return id;
    },
    answer: (id) => posted.find((message) => message.re === id),
    async ask(type, payload) {
      const id = sheet.start(type, payload);
      for (let i = 0; i < 40 && !sheet.answer(id); i++) await sheet.pass(250);
      const { re, proto, v, ...answer } = sheet.answer(id);
      return answer;
    },
    refreshes: () => posted.filter((message) => message.type === "refresh").map(({ reason, docs }) => ({ reason, docs })),
    ready: () => (channel.hello(), send("ready", { caps })),
  };
  sheet.ready();
  return sheet;
}
const writes = (server) => server.sent.filter((message) => /create|update|delete|access/.test(message.type));

test("hello offers the documents only to a sheet that may use them, on a table that has them", async () => {
  const offered = (await sheetOf(fakeServer())).posted[0];
  assert.deepEqual(offered.caps, ["docs"]);
  assert.deepEqual(offered.docs, { gm: false, creatable: [{ type: "actor", subtype: "character", title: "Character" }] });
  for (const options of [{ documents: null }, { capabilities: [] }, { plugin: null }]) {
    const server = fakeServer();
    const sheet = await sheetOf(server, options);
    assert.equal("caps" in sheet.posted[0] || "docs" in sheet.posted[0], false);
    for (const [type, payload] of [["doc.list", { query: { type: "actor" } }], ["doc.create", { doc: { type: "actor", subtype: "character", name: "x" } }]]) {
      assert.equal((await sheet.ask(type, payload)).code, "capability.missing");
    }
    assert.deepEqual(writes(server), []);
  }
  assert.equal("caps" in (await sheetOf(null)).posted[0], false, "no socket");
});

test("without the permission a sheet has its own documents, as before", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server, { documents: null });
  assert.equal((await sheet.ask("doc.get", { doc: ROOT })).doc.id, ROOT);
  for (const id of [ANNA, MISSING, HIDDEN, FOREIGN]) {
    assert.deepEqual(await sheet.ask("doc.get", { doc: id }), { type: "error", code: "object.unknown", message: "unknown document" });
    assert.equal((await sheet.ask("doc.update", { doc: id, base: 1, patch: [{ op: "remove", path: "/data/x" }] })).code, "object.unknown");
  }
  assert.equal(server.sent.some((message) => [ANNA, MISSING, HIDDEN, FOREIGN].includes(message.id)), false, "the server never hears of it");
});

test("list, get, update and create work on the system's documents", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server);
  const listed = await sheet.ask("doc.list", { query: { type: "actor", subtypes: ["character"] }, fields: ["/data/level", "/data/bio/age", "/data/none"] });
  assert.deepEqual(listed.docs.map(({ id, access, data }) => [id, access, data]), [ROOT, ANNA, BEN].map((id) => [id, id === BEN ? 2 : 3, { level: 1, bio: { age: 4 } }]));
  assert.equal(listed.cursor, null);
  assert.equal(server.subscriptions.size, 0, "a list nobody follows keeps no subscription");
  assert.equal((await sheet.ask("doc.get", { doc: BOARD })).doc.subtype, "gm-board");
  assert.equal((await sheet.ask("doc.update", { doc: BOARD, base: 1, patch: [{ op: "add", path: "/data/fear", value: 3 }] })).doc.revision, 2);
  assert.equal((await sheet.ask("doc.update", { doc: BOARD, base: 1, patch: [{ op: "add", path: "/data/fear", value: 3 }] })).code, "doc.conflict");
  assert.equal((await sheet.ask("doc.update", { doc: BEN, base: 1, patch: [{ op: "add", path: "/data/fear", value: 3 }] })).code, "doc.forbidden");
  const made = await sheet.ask("doc.create", { doc: { type: "actor", subtype: "adversary", name: "Wolf" } });
  assert.deepEqual([made.type, made.doc.name, made.doc.data], ["doc.create.result", "Wolf", { level: 1 }]);
  assert.deepEqual(server.sent.at(-1), { type: "doc.create", doc: { system: "saga", type: "actor", subtype: "adversary", name: "Wolf", data: {} } });
});

test("missing, not readable and another system's: the same complete answer for every request", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server);
  const patch = [{ op: "test", path: "/data/level", value: 1 }];
  const requests = {
    get: (id) => ["doc.get", { doc: id }],
    update: (id) => ["doc.update", { doc: id, base: 1, patch }],
    "update with a stale base": (id) => ["doc.update", { doc: id, base: 9, patch }],
    "create in it": (id) => ["doc.create", { doc: { type: "item", subtype: "card", name: "x", parent: id } }],
    "list by id": (id) => ["doc.list", { query: { type: "actor", ids: [id] } }],
    "list by parent": (id) => ["doc.list", { query: { type: "item", parent: id } }],
    "followed by id": (id) => ["doc.list", { query: { type: "actor", ids: [id] }, follow: true }],
  };
  server.docs.set(uuid(50), doc(uuid(50), "card", { type: "item", parent: FOREIGN, system: "other" }));
  server.docs.set(uuid(51), doc(uuid(51), "card", { type: "item", parent: HIDDEN, access: 0 }));
  for (const [name, request] of Object.entries(requests)) {
    const answers = [];
    for (const id of [MISSING, HIDDEN, FOREIGN]) answers.push(JSON.stringify(await sheet.ask(...request(id))));
    assert.equal(new Set(answers).size, 1, `${name}: ${answers.join(" | ")}`);
    assert.deepEqual(JSON.parse(answers[0]), (name.startsWith("list") || name.startsWith("followed")
      ? { type: "doc.list.result", docs: [], cursor: null }
      : { type: "error", code: "object.unknown", message: "unknown document" }), name);
  }
  // Asked for among others, they are left out without a word.
  const mixed = await sheet.ask("doc.list", { query: { type: "actor", ids: [MISSING, ANNA, HIDDEN, FOREIGN] } });
  assert.deepEqual(mixed.docs.map((item) => item.id), [ANNA]);
  assert.deepEqual(writes(server), [], "nothing was tried on them");
  // A change of the others is no news either.
  const before = sheet.refreshes().length;
  server.change(FOREIGN, {});
  server.emit({ type: "doc.deleted", id: HIDDEN });
  server.emit({ type: "doc.deleted", id: MISSING });
  await sheet.pass(2000);
  assert.equal(sheet.refreshes().length, before);
});

test("a page can't name the system, the owner or the access, and has no request to delete", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server);
  await sheet.ask("doc.get", { doc: ROOT });
  const made = { type: "actor", subtype: "character", name: "x" };
  for (const [type, payload] of [
    ...["system", "game", "owner", "access", "limit", "__proto__x"].map((key) => ["doc.list", { query: { type: "actor", [key]: "other" } }]),
    ...["system", "owner", "default_access", "users", "id", "revision", "schema_version", "image"].map((key) => ["doc.create", { doc: { ...made, [key]: "x" } }]),
    ["doc.list", {}], ["doc.list", { query: [] }], ["doc.list", { query: {} }], ["doc.list", { query: { type: "plugin-state" } }], ["doc.list", { query: { type: ["actor"] } }],
    ["doc.list", { query: { type: "actor", subtypes: [] } }], ["doc.list", { query: { type: "actor", subtypes: "character" } }], ["doc.list", { query: { type: "actor", subtypes: ["a", "a"] } }],
    ["doc.list", { query: { type: "actor", ids: [] } }], ["doc.list", { query: { type: "actor", ids: ["x"] } }], ["doc.list", { query: { type: "actor", parent: null } }],
    ["doc.list", { query: { type: "actor" }, fields: [] }], ["doc.list", { query: { type: "actor" }, fields: ["/name"] }], ["doc.list", { query: { type: "actor" }, fields: ["/data"] }],
    ["doc.list", { query: { type: "actor" }, fields: ["/data/a~2"] }], ["doc.list", { query: { type: "actor" }, cursor: "c9" }], ["doc.list", { query: { type: "actor" }, cursor: 1 }],
    ["doc.list", { query: { type: "actor" }, follow: "yes" }],
    ["doc.create", {}], ["doc.create", { doc: { ...made, type: "plugin-state" } }], ["doc.create", { doc: { ...made, name: "" } }], ["doc.create", { doc: { ...made, name: "x".repeat(201) } }],
    ["doc.create", { doc: { ...made, data: [] } }], ["doc.create", { doc: { ...made, parent: "x" } }], ["doc.create", { doc: { ...made, subtype: undefined } }],
  ]) {
    const answer = await sheet.ask(type, payload);
    assert.equal(answer.code, "payload.invalid", `${type} ${JSON.stringify(payload)}`);
  }
  for (const type of ["doc.delete", "doc.access", "doc.subscribe", "doc.unsubscribe", "object.delete"]) sheet.start(type, { doc: ANNA, message: {}, query: {} });
  await sheet.pass(5000);
  // All the server got: the sheet's own document, and the subscriptions of the sheet's own set.
  const own = [{ type: "doc.subscribe", query: { ids: [ROOT] } }, { type: "doc.subscribe", query: { parent: ROOT } }, { type: "doc.subscribe", query: { system: "saga", type: "plugin-state" } }];
  assert.deepEqual(server.sent.filter((message) => !own.some((item) => JSON.stringify(item) === JSON.stringify(message))), [{ type: "doc.get", id: ROOT }]);
});

test("fields named like an object's own stay data", async () => {
  const server = fakeServer();
  server.docs.set(ANNA, doc(ANNA, "character", { data: JSON.parse('{"__proto__": {"x": 1}, "a/b": {"c~d": 2}, "list": [{"y": 1}]}') }));
  const sheet = await sheetOf(server);
  const { docs } = await sheet.ask("doc.list", { query: { type: "actor", ids: [ANNA] }, fields: ["/data/__proto__/x", "/data/constructor", "/data/a~1b/c~0d", "/data/list/0"] });
  assert.equal(JSON.stringify(docs[0].data), '{"__proto__":{"x":1},"a/b":{"c~d":2}}');
});

test("a long list comes in pages, subtype after subtype, and a cursor works once and for its list only", async () => {
  const server = fakeServer({ page: 2 });
  const sheet = await sheetOf(server);
  const query = { type: "actor", subtypes: ["character", "gm-board"] };
  const pages = [];
  let cursor = null;
  do {
    const answer = await sheet.ask("doc.list", { query, ...(cursor ? { cursor } : {}) });
    if (cursor) assert.equal((await sheet.ask("doc.list", { query, cursor })).code, "payload.invalid", "used up");
    pages.push(answer.docs.map((item) => item.id));
    cursor = answer.cursor;
    if (cursor) assert.equal((await sheet.ask("doc.list", { query: { type: "actor" }, cursor })).code, "payload.invalid", "another query");
  } while (cursor);
  assert.deepEqual(pages, [[ROOT, ANNA], [BEN], [BOARD]]);
  const lists = () => [...server.subscriptions.values()].filter((query) => query.subtype).length;
  assert.equal(lists(), 0);
  // Lists nobody reads to the end are let go.
  for (let i = 0; i < 6; i++) await sheet.ask("doc.list", { query: { type: "actor", subtypes: ["character"] }, fields: [`/data/f${i}`] });
  assert.equal(lists(), 2);
});

test("the further pages of a cut list don't wait for the pace, a new list does", async () => {
  const server = fakeServer({ page: 1 });
  for (let i = 0; i < 4 * READS_PER_SECOND; i++) server.docs.set(uuid(200 + i), doc(uuid(200 + i), "character"));
  const sheet = await sheetOf(server);
  /** The answer to a list in the same moment, or undefined. */
  const list = async (cursor) => {
    const id = sheet.start("doc.list", { query: { type: "actor", subtypes: ["character"] }, ...(cursor ? { cursor } : {}) });
    await sheet.pass(0);
    return sheet.answer(id);
  };
  let answer = await list();
  const found = [...answer.docs];
  while (answer.cursor) {
    answer = await list(answer.cursor);
    found.push(...answer.docs);
  }
  assert.equal(found.length, 3 + 4 * READS_PER_SECOND);
  // All of that was one read. A cursor the table doesn't know is a read like any other.
  for (let i = 1; i < READS_PER_SECOND; i++) assert.equal((await list("c1")).code, "payload.invalid");
  assert.equal(await list("c1"), undefined);
  assert.equal(await list(), undefined);
});

test("a followed list reports what changed, is new or is gone, and not the page's own writes", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server);
  await sheet.pass(1500);
  assert.equal((await sheet.ask("doc.list", { query: { type: "actor", subtypes: ["character"] }, fields: ["/data/due"], follow: true })).docs.length, 3);
  const news = async (action) => {
    const before = sheet.refreshes().length;
    await action();
    await sheet.pass(1000);
    return sheet.refreshes().slice(before);
  };
  assert.deepEqual(await news(() => {}), []);
  assert.deepEqual(await news(() => server.change(ANNA, {})), [{ reason: "document", docs: [ANNA] }]);
  const added = uuid(60);
  assert.deepEqual(await news(() => server.change(added, {})), [{ reason: "document", docs: [added] }]);
  assert.deepEqual(await news(() => (server.docs.delete(BEN), server.emit({ type: "doc.deleted", id: BEN }))), [{ reason: "document", docs: [BEN] }]);
  assert.deepEqual(await news(() => (server.change(ANNA, {}), server.change(added, {}))), [{ reason: "document", docs: [ANNA, added] }]);
  assert.deepEqual(await news(() => server.change(BOARD, {})), [], "not in the list");
  assert.deepEqual(await news(() => sheet.ask("doc.update", { doc: ANNA, base: server.docs.get(ANNA).revision, patch: [{ op: "remove", path: "/data/x" }] })), []);
  assert.deepEqual(await news(() => sheet.ask("doc.create", { doc: { type: "actor", subtype: "character", name: "Cleo" } })), []);
  // After a lost connection the list is followed again.
  server.subscriptions.clear();
  assert.deepEqual(await news(() => server.emit({ type: "state" })), [{ reason: "reconnect", docs: undefined }]);
  assert.ok([...server.subscriptions.values()].some((query) => query.subtype === "character"));
  assert.deepEqual(await news(() => server.change(ANNA, {})), [{ reason: "document", docs: [ANNA] }]);
});

test("a list with fields hides no change of what the page read whole", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server);
  await sheet.pass(1500);
  await sheet.ask("doc.get", { doc: ROOT });
  const list = { query: { type: "actor", subtypes: ["character"] }, fields: ["/data/due"], follow: true };
  server.docs.get(ROOT).revision += 1; // changed, and the list is the first to bring it
  await sheet.ask("doc.list", list);
  await sheet.pass(1000);
  assert.deepEqual(sheet.refreshes(), [{ reason: "document", docs: [ROOT] }]);
});

test("a page follows a few lists, and only one that takes refresh", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server);
  await sheet.pass(1500);
  const follow = (subtype) => sheet.ask("doc.list", { query: { type: "actor", subtypes: [subtype] }, follow: true });
  for (let i = 0; i < FOLLOWED_MAX; i++) assert.equal((await follow(`s${i}`)).type, "doc.list.result");
  assert.equal((await follow("more")).code, "payload.invalid");
  assert.equal((await follow("s1")).type, "doc.list.result", "one it follows already");
  assert.equal(server.subscriptions.size, 3 + FOLLOWED_MAX);
  const deaf = await sheetOf(fakeServer(), { caps: [] });
  assert.equal((await deaf.ask("doc.list", { query: { type: "actor" }, follow: true })).code, "payload.invalid");
});

test("the right to a document goes while the sheet is open: every request and the list stop with it", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server);
  await sheet.pass(1500);
  const query = { type: "actor", subtypes: ["character"] };
  await sheet.ask("doc.list", { query, follow: true });
  await sheet.ask("doc.get", { doc: ANNA });
  server.docs.get(ANNA).access = 0;
  server.emit({ type: "doc.deleted", id: ANNA });
  await sheet.pass(1000);
  assert.deepEqual(sheet.refreshes().at(-1), { reason: "document", docs: [ANNA] });
  const gone = { type: "error", code: "object.unknown", message: "unknown document" };
  assert.deepEqual(await sheet.ask("doc.get", { doc: ANNA }), gone);
  assert.deepEqual(await sheet.ask("doc.update", { doc: ANNA, base: 1, patch: [{ op: "remove", path: "/data/x" }] }), gone);
  assert.equal((await sheet.ask("doc.list", { query })).docs.some((item) => item.id === ANNA), false);
});

test("too fast waits, too much is refused", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server, { caps: [] });
  await sheet.ask("doc.get", { doc: ANNA }); // makes the frame's own subscriptions
  await sheet.pass(5000);
  const count = (type) => server.sent.filter((message) => message.type === type).length;
  const before = count("doc.get");
  const ids = Array.from({ length: READS_PER_SECOND + WAITING_MAX + 3 }, () => sheet.start("doc.get", { doc: ANNA }));
  await sheet.pass(0);
  assert.equal(count("doc.get") - before, READS_PER_SECOND);
  assert.deepEqual(ids.slice(-3).map((id) => sheet.answer(id)?.code), Array(3).fill("rate.limited"));
  await sheet.pass(999);
  assert.equal(count("doc.get") - before, READS_PER_SECOND);
  await sheet.pass(1);
  assert.equal(count("doc.get") - before, 2 * READS_PER_SECOND);
  await sheet.pass(10_000);
  assert.deepEqual(ids.slice(0, -3).map((id) => sheet.answer(id)?.type), Array(READS_PER_SECOND + WAITING_MAX).fill("doc.get.result"));

  const create = () => sheet.ask("doc.create", { doc: { type: "actor", subtype: "character", name: "x" } });
  const creates = [];
  for (let i = 0; i < CREATES_PER_MINUTE; i++) creates.push((await create()).type);
  assert.deepEqual(new Set(creates), new Set(["doc.create.result"]));
  assert.equal((await create()).code, "rate.limited");
  assert.equal(count("doc.create"), CREATES_PER_MINUTE);
  await sheet.pass(60_000);
  assert.equal((await create()).type, "doc.create.result");
  const burst = Array.from({ length: 2 * WRITES_PER_SECOND }, () => sheet.start("doc.create", { doc: { type: "actor", subtype: "character", name: "x" } }));
  await sheet.pass(0);
  assert.ok(burst.filter((id) => sheet.answer(id)).length <= WRITES_PER_SECOND);
});

test("the frame's own documents keep their pace", async () => {
  const server = fakeServer();
  const sheet = await sheetOf(server, { caps: [] });
  const ids = Array.from({ length: 40 }, () => sheet.start("doc.get", { doc: ROOT }));
  await sheet.pass(0);
  assert.equal(ids.filter((id) => sheet.answer(id)?.type === "doc.get.result").length, 40);
});

test("a page that reloads, and a frame that closes: what waited never reaches the server, no list stays", async () => {
  for (const end of ["reload", "close"]) {
    const server = fakeServer({ page: 1 });
    const sheet = await sheetOf(server);
    await sheet.pass(1500);
    await sheet.ask("doc.list", { query: { type: "actor", subtypes: ["character"] }, follow: true });
    await sheet.ask("doc.list", { query: { type: "actor", subtypes: ["character"] } });
    await sheet.pass(5000);
    for (let i = 0; i < 15; i++) sheet.start("doc.create", { doc: { type: "actor", subtype: "character", name: `n${i}` } });
    await sheet.pass(0);
    if (end === "reload") sheet.ready();
    else sheet.channel.dispose();
    await sheet.pass(10_000);
    assert.equal(writes(server).length, WRITES_PER_SECOND, end);
    assert.equal([...server.subscriptions.values()].some((query) => query.subtype === "character"), false, end);
    if (end === "close") assert.equal(server.subscriptions.size, 0);
  }
});

test("a page that goes while the table still checks a document: its change isn't sent", async () => {
  const patch = [{ op: "add", path: "/data/level", value: 2 }];
  const requests = {
    update: ["doc.update", { doc: ANNA, base: 1, patch }],
    "create in it": ["doc.create", { doc: { type: "item", subtype: "card", name: "x", parent: ANNA } }],
  };
  for (const [name, request] of Object.entries(requests)) {
    for (const end of ["reload", "close"]) {
      // At once, while the frame's own documents load, and later, while the server looks at this one.
      for (const loaded of [false, true]) {
        const server = fakeServer();
        const sheet = await sheetOf(server, { caps: [] });
        if (loaded) await sheet.ask("doc.get", { doc: BOARD });
        const go = server.hold();
        sheet.start(...request);
        await sheet.pass(0);
        if (end === "reload") sheet.ready();
        else sheet.channel.dispose();
        go();
        await sheet.pass(5000);
        assert.deepEqual(writes(server), [], `${name}, ${end}, ${loaded}`);
        if (end === "reload") assert.equal((await sheet.ask(...request)).type, `${request[0]}.result`, "the new page's own");
      }
    }
  }
});
