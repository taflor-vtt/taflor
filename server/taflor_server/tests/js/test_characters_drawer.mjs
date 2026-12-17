// The table's "Characters" drawer (CharactersDrawer.js): it lists the game system's actors that
// the socket's doc.subscribe gives the user, so the document store decides who sees what. A row
// opens the sheet, the GM places a token of it, "New …" creates one, and the list follows the
// socket's doc.upserted and doc.deleted until the drawer closes.
import assert from "node:assert/strict";
import test from "node:test";

import { Element } from "./dom.mjs";

const { CharactersDrawer } = await import("../../static/table/js/CharactersDrawer.js");

const SYSTEM = "pbta-system";
const CHARACTER = { system: SYSTEM, type: "actor", subtype: "character", title: { en: "Character" } };
const doc = (id, name, extra = {}) => ({ id, revision: 1, access: 2, system: SYSTEM, type: "actor", subtype: "character", name, data: {}, image_url: null, parent: null, ...extra });

/** A socket that answers doc.subscribe with `docs` and records what it was sent. */
function socket(docs) {
  const handlers = new Set();
  const sent = [];
  const requests = [];
  return {
    sent,
    requests,
    request: async (message) => {
      requests.push(message);
      return { type: "doc.subscribed", request: "r1", docs, cursor: null };
    },
    send: (message) => sent.push(message),
    on: (_event, handler) => {
      handlers.add(handler);
      return () => handlers.delete(handler);
    },
    push: (message) => handlers.forEach((handler) => handler(message)),
    get listening() {
      return handlers.size;
    },
  };
}

function drawerFor({ docs = [], gm = false, creatable = [CHARACTER], sync = socket(docs) } = {}) {
  const seen = { opened: [], placed: [], created: [] };
  const drawer = new CharactersDrawer({
    sync,
    system: SYSTEM,
    creatable: () => creatable,
    title: (item) => item.title.en ?? item.subtype,
    isGm: () => gm,
    mayCreate: () => true,
    onCreate: (item) => seen.created.push(item.subtype),
    onOpen: (ref, name) => seen.opened.push({ ...ref, name }),
    onPlace: (ref) => seen.placed.push(ref),
  });
  const body = new Element("div");
  const dispose = drawer.mount(body);
  return { drawer, body, dispose, sync, seen };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const names = (body) => body.querySelectorAll(".table-token-picker__name").map((node) => node.textContent);
const texts = (body) => body.querySelectorAll(".table-panel__muted").map((node) => node.textContent);

test("a player's list: what the socket gives, sorted, their own marked, and who places the token", async () => {
  const { body, sync, seen } = drawerFor({
    docs: [
      doc("b", "Wren", { access: 3 }),
      doc("a", "Dremmer", { access: 1 }),
      // Embedded documents and other systems' actors stay out.
      doc("c", "Move", { parent: "b" }),
      doc("d", "Old", { system: "other" }),
    ],
  });
  assert.deepEqual(sync.requests[0], { type: "doc.subscribe", query: { system: SYSTEM, type: "actor" } });
  assert.deepEqual(texts(body), ["Loading…"]);
  await settle();
  assert.deepEqual(names(body), ["Dremmer", "Wren"]);
  const about = body.querySelectorAll(".table-token-picker__about").map((node) => node.textContent);
  assert.deepEqual(about, ["Character", "Character · yours"]);
  // No place button for a player, and the drawer says who places it.
  assert.equal(body.querySelectorAll(".table-characters__place").length, 0);
  assert.deepEqual(texts(body), ["The game master puts your character on the table."]);
  body.querySelectorAll(".table-token-picker__item")[1].click();
  assert.deepEqual(seen.opened, [{ provider: "docs", kind: "actor", id: "b", name: "Wren" }]);
  body.querySelectorAll(".table-characters__create")[0].click();
  assert.deepEqual(seen.created, ["character"]);
});

test("the GM places a token of a character, and the list follows the socket until the drawer closes", async () => {
  const { body, sync, seen, dispose } = drawerFor({ gm: true, docs: [doc("a", "Dremmer", { access: 3 })] });
  await settle();
  assert.deepEqual(texts(body), []);
  assert.equal(body.querySelectorAll(".table-token-picker__about")[0].textContent, "Character");
  body.querySelectorAll(".table-characters__place")[0].click();
  assert.deepEqual(seen.placed, [{ provider: "docs", kind: "actor", id: "a" }]);
  // A new one (a doc.create's answer), a rename, a stale revision and a delete.
  sync.push({ type: "doc.upserted", doc: doc("z", "Abel", { revision: 1 }) });
  sync.push({ type: "doc.upserted", doc: doc("a", "Dremmer the Bold", { revision: 3 }) });
  sync.push({ type: "doc.upserted", doc: doc("a", "Dremmer", { revision: 2 }) });
  assert.deepEqual(names(body), ["Abel", "Dremmer the Bold"]);
  sync.push({ type: "doc.deleted", id: "z" });
  assert.deepEqual(names(body), ["Dremmer the Bold"]);
  dispose();
  assert.equal(sync.listening, 0);
  assert.deepEqual(sync.sent, [{ type: "doc.unsubscribe", request: "r1" }]);
});

test("empty lists say how to start, and a refused subscription says it failed", async () => {
  const empty = drawerFor();
  await settle();
  assert.deepEqual(texts(empty.body), ["No characters yet. Create one with a button above."]);
  const none = drawerFor({ creatable: [] });
  await settle();
  assert.deepEqual(texts(none.body), ["No characters yet."]);
  assert.equal(none.body.querySelectorAll(".table-characters__create").length, 0);
  const refused = drawerFor();
  refused.sync.request = async () => ({ type: "error", code: "payload.invalid" });
  const body = new Element("div");
  refused.drawer.mount(body);
  await settle();
  assert.deepEqual(texts(body).at(-1), "Couldn't load the characters.");
});

test("a newer revision that comes with another subscription's answer shows too", async () => {
  const { body, sync } = drawerFor({ docs: [doc("a", "Dremmer")] });
  await settle();
  sync.push({ type: "doc.subscribed", request: "r2", docs: [doc("a", "Renamed", { revision: 2 }), doc("i", "Rope", { type: "item" })], cursor: null });
  assert.deepEqual(names(body), ["Renamed"]);
});

test("an answer with nothing new leaves the list as it is, so the keyboard's focus stays", async () => {
  const docs = [doc("a", "Dremmer"), doc("b", "Wren")];
  const { body, drawer, sync } = drawerFor({ docs });
  await settle();
  const row = body.querySelector("[data-doc-id]");
  let drawn = 0;
  const render = drawer.render.bind(drawer);
  drawer.render = () => (drawn += 1, render());
  sync.push({ type: "doc.subscribed", request: "r2", docs, cursor: null });
  sync.push({ type: "doc.got", request: "r3", doc: doc("a", "Dremmer") });
  assert.equal(drawn, 0);
  assert.equal(body.querySelector("[data-doc-id]"), row);
  sync.push({ type: "doc.upserted", doc: doc("a", "Dremmer", { revision: 2, access: 3 }) });
  assert.equal(drawn, 1);
});

/**
 * A drawer on a socket whose requests the test answers itself, and whose timers it runs.
 * @param {(h: any) => Promise<void>} run
 */
async function byHand(run) {
  const timers = [];
  const { setTimeout: set, clearTimeout: clear } = window;
  window.setTimeout = /** @type {any} */ ((fn, ms) => timers.push({ fn, ms }));
  window.clearTimeout = /** @type {any} */ ((id) => { if (id) timers[id - 1] = null; });
  try {
    const sync = socket([]);
    const asked = [];
    let tags = 0;
    sync.request = (message, { request = `q${(tags += 1)}` } = {}) => new Promise((resolve, reject) => {
      asked.push({
        request,
        cursor: message.cursor,
        answer: async (docs, cursor = null) => { resolve({ type: "doc.subscribed", request, docs, cursor }); await settle(); },
        fail: async () => { reject(new Error("the connection closed")); await settle(); },
        refuse: async () => { resolve({ type: "error", request, code: "rate.limited" }); await settle(); },
      });
    });
    const waiting = () => timers.filter(Boolean).map(({ ms }) => ms);
    const later = async () => {
      const due = timers.map((timer, index) => (timer ? ((timers[index] = null), timer) : null)).filter(Boolean);
      for (const { fn } of due) fn();
      await settle();
    };
    await run({ ...drawerFor({ sync }), asked, waiting, later });
  } finally {
    Object.assign(window, { setTimeout: set, clearTimeout: clear });
  }
}

test("after a lost connection the list subscribes again and shows what changed meanwhile", () => byHand(async ({ body, sync, asked, waiting, dispose }) => {
  await asked[0].answer([doc("a", "Dremmer"), doc("b", "Wren"), doc("c", "Gone")]);
  const row = body.querySelector("[data-doc-id]");
  sync.push({ type: "state" });
  assert.deepEqual(asked.map(({ request }) => request), ["q1", "q1"], "the same request: one subscription at most");
  assert.equal(body.querySelector("[data-doc-id]"), row, "the old list stays until the new one is there");
  // One more comes while the answer is on its way, in two pages.
  sync.push({ type: "doc.upserted", doc: doc("e", "Early") });
  await asked[1].answer([doc("a", "Dremmer"), doc("b", "Wren the Wise", { revision: 2 })], "b");
  assert.deepEqual(names(body), ["Dremmer", "Early", "Gone", "Wren"], "nothing goes before the last page");
  assert.deepEqual([asked[2].request, asked[2].cursor], ["q1", "b"]);
  await asked[2].answer([doc("n", "New")]);
  assert.deepEqual(names(body), ["Dremmer", "Early", "New", "Wren the Wise"]);
  // And with nothing new the rows stay, with the keyboard's focus.
  const now = body.querySelector("[data-doc-id]");
  sync.push({ type: "state" });
  await asked[3].answer([doc("a", "Dremmer"), doc("b", "Wren the Wise", { revision: 2 }), doc("e", "Early"), doc("n", "New")]);
  assert.equal(body.querySelector("[data-doc-id]"), now);
  assert.deepEqual(waiting(), []);
  dispose();
  assert.deepEqual(sync.sent, [{ type: "doc.unsubscribe", request: "q1" }]);
}));

test("a list the server cuts into many small pages is read to its end", () => byHand(async ({ body, asked, dispose }) => {
  for (let page = 0; page < 40; page += 1) await asked[page].answer([doc(`d${page}`, `Nr ${page}`)], page < 39 ? `d${page}` : null);
  assert.equal(asked.length, 40);
  assert.equal(names(body).length, 40);
  dispose();
}));

test("a subscription that fails is tried again later, and a list that shows stays meanwhile", () => byHand(async ({ body, sync, asked, waiting, later, dispose }) => {
  await asked[0].fail();
  assert.equal(texts(body).at(-1), "Couldn't load the characters.");
  assert.deepEqual(waiting(), [2000]);
  // The new connection is sooner, and its answer counts.
  sync.push({ type: "state" });
  assert.deepEqual(waiting(), []);
  await asked[1].answer([doc("a", "Dremmer")]);
  assert.deepEqual(names(body), ["Dremmer"]);
  sync.push({ type: "state" });
  await asked[2].refuse();
  await later();
  await asked[3].refuse();
  assert.deepEqual([names(body), waiting()], [["Dremmer"], [4000]]);
  await later();
  await asked[4].answer([doc("a", "Dremmer"), doc("n", "New")]);
  assert.deepEqual(names(body), ["Dremmer", "New"]);
  sync.push({ type: "state" });
  await asked[5].refuse();
  dispose();
  assert.deepEqual(waiting(), [], "nothing is tried after it closed");
}));

test("an answer that comes after the drawer closed, or after a newer load, ends its own subscription", () => byHand(async ({ body, sync, asked, dispose }) => {
  sync.push({ type: "state" });
  await asked[1].answer([doc("a", "Dremmer")]);
  await asked[0].answer([doc("o", "Old")]);
  assert.deepEqual(names(body), ["Dremmer"]);
  assert.deepEqual(sync.sent, [{ type: "doc.unsubscribe", request: "q1" }]);
  // Closed while it reads again: the teardown has ended that one.
  sync.push({ type: "state" });
  dispose();
  await asked[2].answer([doc("a", "Dremmer")]);
  assert.deepEqual(sync.sent.map(({ request }) => request), ["q1", "q2"]);
}));
