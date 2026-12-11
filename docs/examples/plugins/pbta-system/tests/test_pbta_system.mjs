// The PbtA example system's own tests, as a system plugin's repository has them
// (docs/extending/systems.md). Run with `node --test tests/*.mjs`. Taflor's checks run them through
// server/taflor_server/tests/js/test_docs_examples.mjs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import { fileURLToPath } from "node:url";

// In a plugin repository of its own: from "@taflor/testkit", and Ajv from "ajv/dist/2020.js".
import { Element, manifestProblems, readManifest } from "../../../../../testkit/index.js";

const Ajv2020 = createRequire(new URL("../../../../../testkit/package.json", import.meta.url))("ajv/dist/2020").default;

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
const TABLE = "https://table.example";
const ACTOR = "6f1c0e5a-1111-4222-8333-944455556666";
const ref = { provider: "docs", kind: "actor", id: ACTOR };

const character = (data = {}) => ({
  id: ACTOR,
  revision: 4,
  name: "Dremmer",
  data: { stats: { cool: 1, hard: -1, hot: 0, sharp: 2 }, harm: { left: 6, max: 6 }, look: "scarred hands", ...data },
});

test("the manifest is valid, and every file it names is there", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
});

test("the character schema takes a character and refuses a stat out of range", () => {
  const schema = JSON.parse(readFileSync(new URL("../schemas/character.json", import.meta.url), "utf8"));
  const validate = new Ajv2020({ strict: false }).compile(schema);
  assert.equal(validate(character().data), true);
  assert.equal(validate(character({ stats: { cool: 4, hard: 0, hot: 0, sharp: 0 } }).data), false);
  assert.equal(validate(character({ harm: { left: 7 } }).data), false, "harm needs max");
});

test("a new character starts with every stat at 0 and six segments of harm left", () => {
  const schema = JSON.parse(readFileSync(new URL("../schemas/character.json", import.meta.url), "utf8"));
  const validate = new Ajv2020({ strict: false }).compile(schema);
  const { initialData } = manifest.types.actor.character;
  assert.equal(validate(initialData), true);
  assert.deepEqual(initialData.harm, { left: 6, max: 6 });
});

test("the dice classes: 6 or less a miss, 7 to 9 a weak hit, 10 or more a strong hit", () => {
  const classOf = (total) => manifest.dice.classes.filter(({ total: range }) => (range.min ?? -Infinity) <= total && total <= (range.max ?? Infinity)).map(({ name }) => name);
  assert.deepEqual([2, 6, 7, 9, 10, 15].map(classOf), [["fail"], ["fail"], ["weak-hit"], ["weak-hit"], ["success"], ["success"]]);
});

/**
 * The sheet page in a sandboxed frame, with a scripted table on the other side: `requests` are
 * the page's requests as the table got them, `answer(type, fn)` answers one type of them.
 * `settled()` waits until every answer and message has reached the page and the page has
 * handled it, so a test reads what the sheet shows without guessing a delay.
 */
async function openSheet(t, { lang = "en", data = {} } = {}) {
  const byId = new Map();
  for (const id of ["sheet", "name", "look", "stats-title", "stats", "harm-title", "harm", "result"]) {
    const element = new Element(id === "sheet" ? "main" : id === "name" ? "input" : "div");
    element.id = id;
    byId.set(id, element);
  }
  const listeners = new Set();
  const parent = {};
  const requests = [];
  const answers = new Map();
  const page = {
    parent,
    location: { origin: "null", href: "about:srcdoc" },
    addEventListener: (type, fn) => type === "message" && listeners.add(fn),
    removeEventListener: (_type, fn) => listeners.delete(fn),
    setTimeout: (fn, ms) => setTimeout(fn, ms).unref(),
    clearTimeout: (id) => clearTimeout(id),
  };
  // Answers on their way to the page and messages not handed to its listeners yet.
  let inFlight = 0;
  const deliver = (data) => {
    inFlight += 1;
    setImmediate(() => {
      inFlight -= 1;
      [...listeners].forEach((fn) => fn({ source: parent, origin: TABLE, data: structuredClone(data) }));
    });
  };
  parent.postMessage = (message) => {
    requests.push(message);
    const answer = answers.get(message.type);
    if (!answer) return;
    inFlight += 1;
    Promise.resolve(answer(message)).then((reply) => {
      inFlight -= 1;
      deliver({ proto: "taflor-sheet", v: 1, re: message.id, ...reply });
    });
  };
  // Node runs every microtask between two setImmediate callbacks: once nothing is in flight, a
  // turn of the loop has also run what the page did with the last message (it renders in
  // promise continuations, not in timers).
  const settled = async () => {
    do await new Promise((resolve) => setImmediate(resolve));
    while (inFlight > 0);
  };
  // The page's globals for this test only: Taflor's checks run these tests next to others.
  const before = { window: globalThis.window, document: globalThis.document };
  t.after(() => Object.assign(globalThis, before));
  globalThis.window = page;
  globalThis.document = {
    documentElement: new Element("html"),
    title: "",
    getElementById: (id) => byId.get(id) ?? null,
    addEventListener() {},
    createElement: (tag) => new Element(tag),
  };
  answers.set("doc.get", () => ({ type: "doc.get.result", doc: character(data) }));
  // A fresh copy of the page module for each sheet: query strings keep them apart.
  const loaded = import(`../frames/sheet.js?${Math.random()}`);
  deliver({ proto: "taflor-sheet", v: 1, type: "hello", versions: [1], origin: TABLE, ref, token: "t1", lang, theme: { skin: "", tokens: { "--table-accent": "#335" } } });
  await loaded;
  return { byId, requests, answers, deliver, settled };
}

test("the sheet shows its character, and a stat rolls 2d6 plus the stat", async (t) => {
  const { byId, requests, answers, settled } = await openSheet(t);
  assert.deepEqual(requests.slice(0, 2).map((message) => message.type), ["ready", "doc.get"]);
  assert.deepEqual(requests[0].caps, ["refresh", "theme"]);
  assert.equal(byId.get("name").value, "Dremmer");
  assert.equal(byId.get("look").hidden, false);
  const stats = byId.get("stats").children;
  assert.deepEqual(stats.map((button) => button.textContent), ["Cool+1", "Hard-1", "Hot0", "Sharp+2"]);

  answers.set("roll.request", (message) => ({ type: "roll.request.result", roll: { type: "dice.rolled", expression: message.spec, total: 8, classes: ["weak-hit"] } }));
  stats[1].click();
  await settled();
  const roll = requests.find((message) => message.type === "roll.request");
  assert.equal(roll.spec, "2d6-1");
  assert.deepEqual(roll.actorRef, ref);
  assert.equal(roll.token, "t1", "the dice land on the token the sheet was opened for");
  assert.equal(byId.get("result").textContent, "Act with Hard: 8, weak hit, at a cost");
});

test("a click on the harm clock marks harm with doc.update, and the sheet shows the server's answer", async (t) => {
  const { byId, requests, answers, settled } = await openSheet(t, { lang: "de" });
  const boxes = byId.get("harm").children;
  assert.equal(boxes.length, 6);
  assert.equal(byId.get("stats-title").textContent, "Werte");

  answers.set("doc.update", (message) => ({ type: "doc.update.result", doc: { ...character({ harm: { left: 6 - 3, max: 6 } }), revision: message.base + 1 } }));
  boxes[2].click();
  await settled();
  const update = requests.find((message) => message.type === "doc.update");
  assert.equal(update.doc, ACTOR);
  assert.equal(update.base, 4);
  assert.deepEqual(update.patch, [{ op: "replace", path: "/data/harm/left", value: 3 }]);
  assert.deepEqual(byId.get("harm").children.map((box) => box.getAttribute("aria-pressed")), ["true", "true", "true", "false", "false", "false"]);
});

test("harm left outside 0 to max shows as no harm or a full clock", async (t) => {
  const pressed = (byId) => byId.get("harm").children.map((box) => box.getAttribute("aria-pressed") === "true").filter(Boolean).length;
  const above = await openSheet(t, { data: { harm: { left: 9, max: 6 } } });
  assert.equal(pressed(above.byId), 0);
  assert.equal(above.byId.get("harm").getAttribute("aria-label"), "Harm 0 of 6");
  const below = await openSheet(t, { data: { harm: { left: -2, max: 6 } } });
  assert.equal(pressed(below.byId), 6);
});

test("the name field renames the character with doc.update", async (t) => {
  const { byId, requests, answers, settled } = await openSheet(t);
  const name = byId.get("name");
  assert.equal(name.getAttribute("aria-label"), "Name");
  answers.set("doc.update", (message) => ({ type: "doc.update.result", doc: { ...character(), name: "Wren", revision: message.base + 1 } }));
  const change = (value) => name.listeners.change.forEach((fn) => fn({ target: { value } }));
  change("  Wren  ");
  await settled();
  const updates = requests.filter((message) => message.type === "doc.update");
  assert.deepEqual(updates.map((message) => message.patch), [[{ op: "replace", path: "/name", value: "Wren" }]]);
  assert.equal(name.value, "Wren");
  // Empty or unchanged: nothing is sent, and the field shows the name again.
  change("   ");
  change("Wren");
  await settled();
  assert.equal(requests.filter((message) => message.type === "doc.update").length, 1);
  assert.equal(name.value, "Wren");
});

test("a conflict tells the player and reads the character again", async (t) => {
  const { byId, requests, answers, settled } = await openSheet(t);
  answers.set("doc.update", () => ({ type: "error", code: "doc.conflict", message: "stale" }));
  const reads = () => requests.filter((message) => message.type === "doc.get").length;
  const before = reads();
  byId.get("harm").children[0].click();
  await settled();
  assert.equal(reads(), before + 1);
  const notice = requests.find((message) => message.type === "notice");
  assert.match(notice.message, /changed meanwhile/);
});

test("refresh from the table reads the character again", async (t) => {
  const { requests, deliver, settled } = await openSheet(t);
  const before = requests.filter((message) => message.type === "doc.get").length;
  deliver({ proto: "taflor-sheet", v: 1, type: "refresh" });
  await settled();
  assert.equal(requests.filter((message) => message.type === "doc.get").length, before + 1);
});
