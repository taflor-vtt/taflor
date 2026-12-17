// The table's side of the sheet protocol v1 (SPEC §7.14, sheets/channel.js) against a fake frame
// and a fake socket: which messages count, the handshake, the page's requests and what the table
// refuses on its own, without a word to the server.
import assert from "node:assert/strict";
import test from "node:test";

import { EVENT_INTERVAL_MS, FOLLOW_DELAY_MS, READY_TIMEOUT_MS, SETTLE_MS, SheetChannel } from "../../static/table/js/sheets/channel.js";

const TABLE = "https://table.example";
const ACTOR = "6f1c0e5a-1111-4222-8333-944455556666";
const ITEM = "6f1c0e5a-1111-4222-8333-944455557777";
const STATE = "6f1c0e5a-1111-4222-8333-944455558888";
const FOREIGN = "6f1c0e5a-1111-4222-8333-944455559999";
const ref = { provider: "docs", kind: "actor", id: ACTOR };

/** A window that delivers `message` events and runs its timers when told. */
function fakeWindow() {
  const listeners = new Set();
  const timers = new Map();
  let next = 0;
  return {
    location: { origin: TABLE, href: `${TABLE}/table/1/` },
    addEventListener: (type, fn) => type === "message" && listeners.add(fn),
    removeEventListener: (_type, fn) => listeners.delete(fn),
    setTimeout: (fn, ms) => {
      next += 1;
      timers.set(next, { fn, ms });
      return next;
    },
    clearTimeout: (id) => timers.delete(id),
    fire: (event) => [...listeners].forEach((fn) => fn(event)),
    run: (ms = Infinity) => {
      for (const [id, timer] of [...timers]) {
        if (timer.ms > ms) continue;
        timers.delete(id);
        timer.fn();
      }
    },
    listeners,
  };
}

/** A socket that records what goes out and answers by `answer(message)`. */
function fakeSync(answer = () => ({ type: "error", code: "internal.error", message: "no" })) {
  const sent = [];
  const handlers = new Set();
  let tags = 0;
  return {
    sent,
    request: async (message, options = {}) => {
      tags += 1;
      const request = options.request ?? `q${tags}`;
      sent.push({ ...message, request });
      return { request, ...answer({ ...message, request }) };
    },
    send: (message) => {
      sent.push(message);
      return true;
    },
    on: (_event, handler) => {
      handlers.add(handler);
      return () => handlers.delete(handler);
    },
    emit: (message) => [...handlers].forEach((handler) => handler(message)),
    handlers,
  };
}

/**
 * A channel on a fake frame. `page(data, {origin, source})` sends from the page, `posted` is what
 * the table sent it.
 */
function setup({ sandboxed = true, url = "/plugin-frames/sys/1.0.0/frames/actor.html", origins = [], token = null, sync = fakeSync(), capabilities = ["dice", "docs"], plugin = "sys", sheetRef = ref } = {}) {
  const win = fakeWindow();
  const clock = { now: 1000 };
  const posted = [];
  const contentWindow = { postMessage: (message, targetOrigin) => posted.push({ message, targetOrigin }) };
  const frame = { contentWindow };
  const seen = { notices: [], keys: 0, portraits: [], opened: [] };
  const channel = new SheetChannel({
    frame,
    ref: sheetRef,
    token,
    sandboxed,
    url,
    origins,
    plugin,
    sync,
    capabilities: () => new Set(capabilities),
    context: () => ({ lang: "en", theme: { skin: "", tokens: { "--table-accent": "#ff0000" } } }),
    onNotice: (message) => seen.notices.push(message),
    onKey: () => (seen.keys += 1),
    onPortrait: (portrait) => seen.portraits.push(portrait),
    onOpen: (opened) => seen.opened.push(opened),
    window: /** @type {any} */ (win),
    now: () => clock.now,
  });
  const origin = sandboxed ? "null" : new URL(url, TABLE).origin;
  const page = (data, from = {}) => win.fire({ source: from.source ?? contentWindow, origin: from.origin ?? origin, data });
  const v1 = (type, payload = {}) => page({ proto: "taflor-sheet", v: 1, type, ...payload });
  const types = () => posted.map((entry) => entry.message.type);
  const answers = async () => {
    await new Promise((resolve) => setImmediate(resolve));
    return posted.filter((entry) => typeof entry.message.re === "string").map((entry) => entry.message);
  };
  return { win, channel, posted, page, v1, types, answers, seen, sync, contentWindow, clock };
}

/** Greeted and ready with `caps`. */
function ready(caps = ["refresh"], options = {}) {
  const made = setup(options);
  made.channel.hello();
  made.v1("ready", { caps });
  assert.equal(made.channel.state, "ready");
  return made;
}

test("hello names the frame's ref, token, the table's origin, language and theme; a sandboxed frame's goes to '*'", () => {
  const { channel, posted } = setup({ token: "tok-1" });
  channel.hello();
  assert.deepEqual(posted, [{
    targetOrigin: "*",
    message: {
      proto: "taflor-sheet", v: 1, type: "hello", versions: [1], origin: TABLE, lang: "en",
      theme: { skin: "", tokens: { "--table-accent": "#ff0000" } }, ref, token: "tok-1",
    },
  }]);
  // A host's frame on the table's origin gets it on that origin, without a token for its source.
  const host = setup({ sandboxed: false, url: "/character/5/", sheetRef: { provider: "phasesix", kind: "character", id: "5" } });
  host.channel.hello();
  assert.equal(host.posted[0].targetOrigin, TABLE);
  assert.equal("token" in host.posted[0].message, false);
});

test("a message from another frame, another origin or without the envelope is ignored", () => {
  const { channel, page, v1, contentWindow } = setup();
  channel.hello();
  const ready = { proto: "taflor-sheet", v: 1, type: "ready", caps: ["refresh"] };
  page(ready, { source: { postMessage() {} } });
  page(ready, { origin: TABLE });
  page(ready, { origin: "https://evil.example" });
  page({ type: "ready", caps: ["refresh"] });
  page({ ...ready, proto: "other" });
  page({ ...ready, v: 2 });
  page({ ...ready, id: "x".repeat(65) });
  page("ready");
  assert.equal(channel.state, "waiting");
  v1("ready", { caps: ["refresh", "bogus"] });
  assert.equal(channel.state, "ready");
  assert.deepEqual([...channel.caps], ["refresh"]);
  assert.ok(contentWindow);
});

test("an unsandboxed frame of an origin that isn't allowed is neither greeted nor heard", () => {
  const { channel, posted, page } = setup({ sandboxed: false, url: "https://sheets.example/a/" });
  channel.hello();
  page({ proto: "taflor-sheet", v: 1, type: "ready", caps: [] }, { origin: "https://sheets.example" });
  assert.deepEqual(posted, []);
  assert.equal(channel.state, "waiting");
  // Listed among the host's origins it is.
  const listed = setup({ sandboxed: false, url: "https://sheets.example/a/", origins: ["https://sheets.example"] });
  listed.channel.hello();
  listed.page({ proto: "taflor-sheet", v: 1, type: "ready", caps: [] }, { origin: "https://sheets.example" });
  assert.equal(listed.posted[0].targetOrigin, "https://sheets.example");
  assert.equal(listed.channel.state, "ready");
});

test("a page that doesn't answer in 10 s is shown without the protocol; a late ready changes nothing", () => {
  const { channel, win, v1, seen } = setup();
  channel.hello();
  win.run(READY_TIMEOUT_MS);
  assert.equal(channel.state, "none");
  v1("ready", { caps: ["refresh"] });
  v1("notice", { message: "late" });
  assert.equal(channel.state, "none");
  assert.deepEqual(seen.notices, []);
  // Before ready only ready counts.
  const early = setup();
  early.channel.hello();
  early.v1("notice", { message: "too soon" });
  assert.deepEqual(early.seen.notices, []);
});

test("a sandboxed frame never gets auth, whatever it does", async () => {
  const sync = fakeSync((message) => (message.type === "roll" ? { type: "dice.rolled", total: 7 } : { type: "doc.got", doc: { id: ACTOR, parent: null } }));
  const { channel, v1, posted, answers } = ready(["refresh", "theme", "token.changed"], { sync, token: "tok-1" });
  v1("roll.request", { id: "r1", spec: "2d6", label: "", actorRef: ref });
  v1("doc.get", { id: "g1", doc: ACTOR });
  channel.refresh("hp");
  channel.theme({ skin: "x:y", tokens: {} });
  channel.tokenChanged({ x: 3 });
  channel.close();
  channel.hello();
  await answers();
  assert.ok(posted.length > 5);
  assert.equal(posted.some((entry) => entry.message.type === "auth"), false);
  assert.ok(posted.every((entry) => entry.targetOrigin === "*"));
});

test("roll.request rolls for the frame's own actor and token only; the server's answer goes back", async () => {
  const sync = fakeSync((message) => ({ type: "dice.rolled", roll_id: "abc", total: 9, header: message.label }));
  const { v1, answers } = ready([], { sync, token: "tok-1" });
  v1("roll.request", { id: "other", spec: "2d6", label: "Act", actorRef: { ...ref, id: FOREIGN } });
  v1("roll.request", { id: "token", spec: "2d6", label: "Act", actorRef: ref, token: "tok-2" });
  v1("roll.request", { id: "spec", spec: "", label: "Act", actorRef: ref });
  v1("roll.request", { id: "context", spec: "2d6", label: "Act", actorRef: ref, context: [1] });
  v1("roll.request", { spec: "2d6", label: "no id", actorRef: ref });
  let replies = await answers();
  assert.deepEqual(replies.map((reply) => [reply.re, reply.type, reply.code]), [
    ["other", "error", "role.denied"],
    ["token", "error", "role.denied"],
    ["spec", "error", "payload.invalid"],
    ["context", "error", "payload.invalid"],
  ]);
  assert.deepEqual(sync.sent, []);
  v1("roll.request", { id: "ok", spec: "2d6+@{/stats/cool}", label: "Act", actorRef: ref, token: "tok-1", description: "Under fire", context: { minimum: 5 } });
  replies = await answers();
  assert.deepEqual(sync.sent, [{
    type: "roll", expression: "2d6+@{/stats/cool}", label: "Act", actor: ref, token: "tok-1",
    description: "Under fire", context: { minimum: 5 }, request: "q1",
  }]);
  const result = replies.at(-1);
  assert.equal(result.type, "roll.request.result");
  assert.equal(result.re, "ok");
  assert.deepEqual(result.roll, { request: "q1", type: "dice.rolled", roll_id: "abc", total: 9, header: "Act" });
});

test("the server's refusal of a roll reaches the page with its code", async () => {
  const sync = fakeSync(() => ({ type: "error", code: "rate.limited", message: "Not so fast" }));
  const { v1, answers } = ready([], { sync });
  v1("roll.request", { id: "r", spec: "2d6", label: "", actorRef: ref });
  const [reply] = await answers();
  assert.deepEqual([reply.type, reply.code, reply.message], ["error", "rate.limited", "Not so fast"]);
});

test("a table without the capability refuses rolls and documents without asking the server", async () => {
  const sync = fakeSync();
  const { v1, answers } = ready([], { sync, capabilities: [] });
  v1("roll.request", { id: "r", spec: "2d6", label: "", actorRef: ref });
  v1("doc.get", { id: "g", doc: ACTOR });
  const replies = await answers();
  assert.deepEqual(replies.map((reply) => reply.code), ["capability.missing", "capability.missing"]);
  assert.deepEqual(sync.sent, []);
});

/** A socket whose subscriptions name the actor's item and the plugin's state. */
function docSync() {
  return fakeSync((message) => {
    if (message.type === "doc.subscribe" && message.query.parent === ACTOR) {
      return { type: "doc.subscribed", docs: [{ id: ITEM, parent: ACTOR, system: "sys", type: "item" }], cursor: null };
    }
    if (message.type === "doc.subscribe") return { type: "doc.subscribed", docs: [{ id: STATE, parent: null, system: "sys", type: "plugin-state" }], cursor: null };
    if (message.type === "doc.get") return { type: "doc.got", doc: { id: message.id, parent: null, revision: 1 } };
    if (message.type === "doc.update") return { type: "doc.upserted", doc: { id: message.id, parent: null, revision: message.base + 1 } };
    return { type: "error", code: "internal.error", message: "?" };
  });
}

test("doc.get and doc.update reach the server only for the frame's set: its document, the ones embedded in it, its plugin's state", async () => {
  const sync = docSync();
  const { v1, answers } = ready([], { sync });
  v1("doc.get", { id: "own", doc: ACTOR });
  await answers();
  // The document it shows needs no subscription.
  assert.deepEqual(sync.sent.map((message) => message.type), ["doc.get"]);
  v1("doc.get", { id: "item", doc: ITEM });
  v1("doc.update", { id: "state", doc: STATE, base: 4, patch: [{ op: "replace", path: "/data/open", value: true }] });
  v1("doc.get", { id: "foreign", doc: FOREIGN });
  v1("doc.get", { id: "bad", doc: "not-a-uuid" });
  v1("doc.update", { id: "patch", doc: ACTOR, base: 1, patch: [] });
  const replies = Object.fromEntries((await answers()).map((reply) => [reply.re, reply]));
  assert.deepEqual(Object.values(replies).map((reply) => [reply.re, reply.type, reply.code ?? null]).sort(), [
    ["bad", "error", "payload.invalid"],
    ["foreign", "error", "object.unknown"],
    ["item", "doc.get.result", null],
    ["own", "doc.get.result", null],
    ["patch", "error", "payload.invalid"],
    ["state", "doc.update.result", null],
  ]);
  assert.equal(replies.state.doc.revision, 5);
  assert.deepEqual(
    sync.sent.map((message) => [message.type, message.id ?? message.query]),
    [
      ["doc.get", ACTOR],
      ["doc.subscribe", { parent: ACTOR }],
      ["doc.subscribe", { system: "sys", type: "plugin-state" }],
      ["doc.get", ITEM],
      ["doc.update", STATE],
    ],
  );
  // With the set known, another stranger costs no message at all.
  const before = sync.sent.length;
  v1("doc.get", { id: "again", doc: FOREIGN });
  assert.equal((await answers()).at(-1).code, "object.unknown");
  assert.equal(sync.sent.length, before);
});

test("the set follows the socket: a new item joins it, a deleted one leaves it; dispose ends the subscriptions", async () => {
  const sync = docSync();
  const { channel, v1, answers } = ready([], { sync });
  v1("doc.get", { id: "first", doc: ITEM });
  await answers();
  sync.emit({ type: "doc.upserted", doc: { id: FOREIGN, parent: ITEM, system: "sys", type: "item" } });
  v1("doc.get", { id: "nested", doc: FOREIGN });
  assert.equal((await answers()).at(-1).type, "doc.get.result");
  sync.emit({ type: "doc.deleted", id: FOREIGN });
  v1("doc.get", { id: "gone", doc: FOREIGN });
  assert.equal((await answers()).at(-1).code, "object.unknown");
  channel.dispose();
  assert.deepEqual(sync.sent.filter((message) => message.type === "doc.unsubscribe").map((message) => message.request), ["q1", "q2"]);
  assert.equal(sync.handlers.size, 0);
});

test("open asks only for documents embedded in the frame's own", async () => {
  const sync = docSync();
  const { v1, answers, seen } = ready([], { sync });
  v1("open", { ref: { provider: "docs", kind: "item", id: ITEM } });
  assert.deepEqual(seen.opened, []);
  v1("doc.get", { id: "load", doc: ITEM });
  await answers();
  v1("open", { ref: { provider: "docs", kind: "item", id: ITEM } });
  v1("open", { ref: { provider: "docs", kind: "actor", id: FOREIGN } });
  v1("open", { ref: { provider: "phasesix", kind: "item", id: ITEM } });
  assert.deepEqual(seen.opened, [{ provider: "docs", kind: "item", id: ITEM }]);
});

test("key, notice and portrait: Escape only, a notice cut to 300 characters, the frame's own actor with a web picture", () => {
  const { v1, seen } = ready([]);
  v1("key", { key: "Enter" });
  v1("key", { key: "Escape" });
  v1("notice", { message: "x".repeat(400) });
  v1("notice", { message: 5 });
  v1("portrait", { actorRef: { ...ref, id: FOREIGN }, name: "Other", imageUrl: "https://img.example/a.png" });
  v1("portrait", { actorRef: ref, name: "Mara", imageUrl: "javascript:alert(1)" });
  v1("portrait", { actorRef: ref, name: "Mara", imageUrl: "https://img.example/m.png" });
  assert.equal(seen.keys, 1);
  assert.deepEqual(seen.notices, ["x".repeat(300)]);
  assert.deepEqual(seen.portraits, [{ name: "Mara", image_url: null }, { name: "Mara", image_url: "https://img.example/m.png" }]);
});

test("events go only to pages that listed them; refresh and token.changed are throttled and merged", () => {
  const plain = ready([], { token: "tok-1" });
  plain.channel.refresh("hp");
  plain.channel.tokenChanged({ x: 1 });
  plain.channel.theme({ skin: "", tokens: {} });
  assert.deepEqual(plain.types().slice(1), []);

  const { channel, types, win, posted, clock } = ready(["refresh", "token.changed", "theme"], { token: "tok-1" });
  channel.refresh("hp");
  assert.deepEqual(types().slice(1), ["refresh"]);
  channel.refresh("protection");
  channel.refresh("hp");
  channel.tokenChanged({ x: 1 });
  channel.tokenChanged({ y: 2 });
  channel.tokenChanged({ x: 3 });
  assert.deepEqual(types().slice(1), ["refresh", "token.changed"]);
  clock.now += 250;
  win.run();
  assert.deepEqual(types().slice(1), ["refresh", "token.changed", "refresh", "token.changed"]);
  assert.equal(posted[3].message.reason, "hp");
  assert.deepEqual(posted[4].message, { proto: "taflor-sheet", v: 1, type: "token.changed", id: "tok-1", patch: { y: 2, x: 3 } });
});

test("a page that reloads is greeted again, and answers meant for the old page are dropped", async () => {
  let release;
  const sync = fakeSync(() => ({ type: "doc.got", doc: { id: ACTOR, parent: null } }));
  const slow = { ...sync, request: (message) => new Promise((resolve) => (release = () => resolve({ type: "doc.got", doc: { id: message.id, parent: null } }))) };
  const { channel, v1, answers, types } = ready([], { sync: slow });
  v1("doc.get", { id: "old", doc: ACTOR });
  await new Promise((resolve) => setImmediate(resolve));
  channel.hello();
  v1("ready", { caps: [] });
  release();
  assert.deepEqual(await answers(), []);
  assert.deepEqual(types(), ["hello", "hello"]);
});

/**
 * A sheet that follows its documents, whose root the page has read at revision 1. `change(doc)` is
 * an upsert of the socket, `pass(ms)` lets time go by, `refreshes()` the reasons sent so far.
 */
async function following({ sync = docSync(), read = true } = {}) {
  const made = ready(["refresh"], { sync });
  const { win, clock, v1, answers, posted } = made;
  if (read) {
    v1("doc.get", { id: "first", doc: ACTOR });
    await answers();
  }
  const pass = async (ms) => {
    clock.now += ms;
    win.run(ms);
    await answers();
  };
  await pass(FOLLOW_DELAY_MS);
  const queries = () => sync.sent.filter((message) => message.type === "doc.subscribe").map((message) => message.query);
  const refreshes = () => posted.filter((entry) => entry.message.type === "refresh").map((entry) => entry.message.reason);
  const change = (id, revision, fields = {}) => sync.emit({ type: "doc.upserted", doc: { id, parent: null, revision, ...fields } });
  return { ...made, sync, pass, queries, refreshes, change };
}

test("a page that wants refresh gets its documents subscribed, the shown one too, after its own first reads", async () => {
  const sync = docSync();
  const { win, answers } = ready(["refresh"], { sync });
  win.run(FOLLOW_DELAY_MS - 1);
  await answers();
  assert.deepEqual(sync.sent, []);
  win.run(FOLLOW_DELAY_MS);
  await answers();
  assert.deepEqual(sync.sent.map((message) => message.query), [{ ids: [ACTOR] }, { parent: ACTOR }, { system: "sys", type: "plugin-state" }]);
  // Without refresh in caps, or without documents at the table, nothing is subscribed.
  for (const [caps, capabilities] of [[["theme"], ["docs"]], [["refresh"], ["dice"]]]) {
    const other = ready(caps, { sync: docSync(), capabilities });
    other.win.run(FOLLOW_DELAY_MS);
    await other.answers();
    assert.deepEqual(other.sync.sent, []);
  }
});

test("refresh for a change of the shown document, an embedded one and the plugin's state; none for a stranger's", async () => {
  const { pass, refreshes, change, sync } = await following();
  const step = async () => {
    await pass(SETTLE_MS);
    await pass(EVENT_INTERVAL_MS);
    return refreshes().length;
  };
  change(FOREIGN, 9);
  assert.equal(await step(), 0);
  change(ACTOR, 2);
  assert.equal(await step(), 1);
  change(ITEM, 2, { parent: ACTOR });
  assert.equal(await step(), 2);
  change(STATE, 2, { system: "sys", type: "plugin-state" });
  assert.equal(await step(), 3);
  // A new item, and one that is gone.
  change(FOREIGN, 1, { parent: ACTOR, type: "item" });
  assert.equal(await step(), 4);
  sync.emit({ type: "doc.deleted", id: FOREIGN });
  assert.equal(await step(), 5);
  sync.emit({ type: "doc.deleted", id: FOREIGN });
  assert.equal(await step(), 5);
  assert.deepEqual(new Set(refreshes()), new Set(["document"]));
});

test("changes that come together are one refresh, later ones at most one per interval", async () => {
  const { pass, refreshes, change } = await following();
  change(ACTOR, 2);
  change(ACTOR, 3);
  change(ITEM, 2, { parent: ACTOR });
  assert.equal(refreshes().length, 0);
  await pass(SETTLE_MS);
  assert.equal(refreshes().length, 1);
  change(ACTOR, 4);
  await pass(SETTLE_MS);
  change(ACTOR, 5);
  await pass(SETTLE_MS);
  assert.equal(refreshes().length, 1);
  await pass(EVENT_INTERVAL_MS);
  assert.equal(refreshes().length, 2);
});

test("no refresh for the page's own write, though the socket tells everybody of it; the next change counts", async () => {
  const { pass, refreshes, change, v1, answers } = await following();
  v1("doc.update", { id: "w", doc: ACTOR, base: 1, patch: [{ op: "replace", path: "/data/hope", value: 3 }] });
  // SyncClient emits the answer to its listeners before the request's promise settles.
  change(ACTOR, 2);
  await answers();
  await pass(SETTLE_MS);
  await pass(EVENT_INTERVAL_MS);
  assert.deepEqual(refreshes(), []);
  change(ACTOR, 3);
  await pass(SETTLE_MS);
  assert.deepEqual(refreshes(), ["document"]);
});

test("a page that read the new state while a refresh waited doesn't get it", async () => {
  const sync = docSync();
  const made = await following({ sync });
  const { pass, refreshes, change, v1, answers, channel } = made;
  channel.refresh("token");
  assert.deepEqual(refreshes(), ["token"]);
  change(ACTOR, 2);
  await pass(SETTLE_MS);
  // The page reads again on the token's refresh, and gets revision 2 already.
  const request = sync.request;
  sync.request = async (message, options) => ({ ...(await request(message, options)), doc: { id: ACTOR, parent: null, revision: 2 } });
  v1("doc.get", { id: "again", doc: ACTOR });
  await answers();
  await pass(EVENT_INTERVAL_MS);
  assert.deepEqual(refreshes(), ["token"]);
});

test("the documents embedded in the sheet's are read to the end of a list in many small pages", async () => {
  let page = 0;
  const sync = fakeSync((message) => (message.type === "doc.subscribe" && message.query.parent === ACTOR
    ? { type: "doc.subscribed", docs: [], cursor: (page += 1) < 40 ? `c${page}` : null }
    : { type: "doc.subscribed", docs: [], cursor: null }));
  const { pass } = await following({ sync });
  await pass(SETTLE_MS);
  assert.equal(page, 40);
});

test("a change between the page's first read and the subscription isn't missed", async () => {
  const sync = fakeSync((message) => (message.type === "doc.subscribe" && message.query.ids
    ? { type: "doc.subscribed", docs: [{ id: ACTOR, parent: null, revision: 2 }], cursor: null }
    : message.type === "doc.subscribe" ? { type: "doc.subscribed", docs: [], cursor: null } : { type: "doc.got", doc: { id: ACTOR, parent: null, revision: 1 } }));
  const { pass, refreshes } = await following({ sync });
  await pass(SETTLE_MS);
  assert.deepEqual(refreshes(), ["document"]);
  // A page that has read nothing yet needs no news of what was there before.
  const fresh = await following({ sync: fakeSync(() => ({ type: "doc.subscribed", docs: [{ id: ACTOR, parent: null, revision: 2 }], cursor: null })), read: false });
  await fresh.pass(SETTLE_MS);
  assert.deepEqual(fresh.refreshes(), []);
});

test("somebody else's read of a newer state on the same socket counts: the server doesn't send it twice", async () => {
  const { pass, refreshes, sync } = await following();
  // The characters drawer subscribed and got the actor at a revision this sheet hasn't seen.
  sync.emit({ type: "doc.subscribed", request: "q99", docs: [{ id: ACTOR, parent: null, revision: 5 }], cursor: null });
  await pass(SETTLE_MS);
  assert.deepEqual(refreshes(), ["document"]);
});

test("after a reconnect the subscriptions are made again, and the page reads once more", async () => {
  const { pass, refreshes, queries, sync, change, channel } = await following();
  assert.equal(queries().length, 3);
  sync.emit({ type: "state" });
  await pass(0);
  assert.equal(queries().length, 6);
  assert.deepEqual(refreshes(), ["reconnect"]);
  change(ACTOR, 2);
  await pass(EVENT_INTERVAL_MS);
  assert.deepEqual(refreshes(), ["reconnect", "document"]);
  // Only the new connection's subscriptions are ended.
  channel.dispose();
  assert.equal(sync.sent.filter((message) => message.type === "doc.unsubscribe").length, 3);
});

test("a refused or lost subscription is tried again, and only that one", async () => {
  let refuse = true;
  const sync = fakeSync((message) => (refuse && message.type === "doc.subscribe" && message.query.ids ? { type: "error", code: "rate.limited", message: "slow down" } : { type: "doc.subscribed", docs: [], cursor: null }));
  const { pass, queries, win } = await following({ sync, read: false });
  assert.equal(queries().length, 3);
  refuse = false;
  await pass(2000);
  assert.deepEqual(queries().slice(3), [{ ids: [ACTOR] }]);
  const before = queries().length;
  win.run();
  await pass(60_000);
  assert.equal(queries().length, before);
});

test("a page that reloads keeps hearing of changes, also right after it has read", async () => {
  const { pass, refreshes, change, channel, v1, answers, queries } = await following();
  channel.hello();
  v1("ready", { caps: ["refresh"] });
  v1("doc.get", { id: "new", doc: ACTOR });
  await answers();
  change(ACTOR, 2);
  await pass(SETTLE_MS);
  assert.deepEqual(refreshes(), ["document"]);
  await pass(FOLLOW_DELAY_MS);
  assert.equal(queries().length, 3);
});

test("a frame that is gone is followed no more", async () => {
  const { channel, pass, refreshes, change } = await following();
  change(ACTOR, 2);
  channel.dispose();
  await pass(SETTLE_MS);
  assert.deepEqual(refreshes(), []);
});
