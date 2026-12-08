import assert from "node:assert/strict";

class Element {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.parent = null;
    this.attributes = {};
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this._text = "";
    this.classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => this.classes.add(name)),
      toggle: (name, enabled) => enabled ? this.classes.add(name) : this.classes.delete(name),
    };
    this.style = { values: {}, setProperty: (key, value) => { this.style.values[key] = value; } };
  }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  set innerHTML(_value) { throw new Error("Roll text must never be parsed as HTML"); }
  append(...children) {
    for (const child of children) {
      // A string becomes a text node, as in the DOM.
      const node = typeof child === "string" ? { textContent: child } : child;
      node.parent = this;
      this.children.push(node);
    }
  }
  insertBefore(child, next) {
    child.parent = this;
    const index = next ? this.children.indexOf(next) : -1;
    if (index < 0) this.children.push(child);
    else this.children.splice(index, 0, child);
  }
  replaceWith(other) {
    other.parent = this.parent;
    this.parent.children[this.parent.children.indexOf(this)] = other;
  }
  remove() { this.parent?.children.splice(this.parent.children.indexOf(this), 1); }
  replaceChildren(...children) { this.children = []; this._text = ""; this.append(...children); }
  setAttribute(key, value) { this.attributes[key] = value; }
  addEventListener(key, listener) { this.listeners[key] = listener; }
  click() { this.listeners.click?.(); }
}

globalThis.document = {
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
  documentElement: { lang: "en" },
};
globalThis.location = { href: "https://example.test/table/1/" };
const requests = [];
globalThis.fetch = (url, init) => new Promise((resolve) => requests.push({ url: String(url), init, resolve }));
const answer = (index, body) => requests[index].resolve({
  ok: true, status: 200, redirected: false, type: "basic",
  headers: { get: () => "application/json" }, json: async () => body,
});
const tick = () => new Promise((resolve) => setImmediate(resolve));
// Entries of a roll log page (SPEC §8.5): newest first, ordered by `at`; ids are any text.
const entry = (id, extra = {}) => ({
  roll_id: `r${id}`, at: 1700000000000 + id * 1000, roller: "Aldric", pet: null, header: "Strike", description: "",
  roll_string: "1d6", modifier: 0, total: 4, classes: [], dice: [{ value: 4, sides: 6, exploded: false }],
  ...extra,
});
const labels = (log) => log.list.children.map((row) => row.children[1].textContent);

const { DiceLog } = await import("../static/table/js/DiceLog.js");
const { setUserColors } = await import("../static/table/js/userColors.js");
setUserColors({ 9: "#ff6b6b" });
const { fakeStore, fakeTable } = await import("./js/fakes.mjs");
const { readClientHost } = await import("../static/table/js/clientHost.js");
const root = new Element("div");
const states = [];
let dismissed = 0;
const { rolls } = readClientHost({ host: { rolls: { url: "/table/1/dice-log/" } } });
const log = new DiceLog({ root, rolls: /** @type {any} */ (rolls), onChange: (state) => states.push(state),
  onDismiss: () => dismissed++ });
assert.equal(log.element.hidden, true, "no panel before the authorized table state");
assert.equal(requests.length, 0);
assert.equal(log.announcement.parent, root, "the live region sits outside the closable panel");
log.setEnabled(false);
assert.equal(requests.length, 0, "a master plot table never requests campaign history");

// Enabled, the HUD button shows, but the log starts closed (on every device).
log.setEnabled(true);
assert.deepEqual(states.at(-1), { available: true, open: false, unread: 0 });
assert.equal(log.element.hidden, true);
assert.equal(requests.length, 1);
assert.equal(requests[0].init.credentials, "same-origin");
// The faces as the dice system sent them: an `exploded` face and the ones after it are one die.
const face = (value, exploded = false) => ({ value, sides: 6, exploded });
const exploded = { roll_string: "3d6+1", modifier: 1, total: 30, classes: ["megacrit", "crit"],
  dice: [face(6, true), face(2), face(4), face(6, true), face(6, true), face(5)] };
answer(0, { records: [entry(3, { color_user_id: 9, ...exploded }), entry(2)], cursor: "c2" });
await tick();
assert.deepEqual(labels(log), ["Strike", "Strike"]);
// Each die is one number, an exploded one summed as on the character page, highest first; its
// throws are its tooltip and visually hidden text for screen readers.
const detail = log.list.children[0].children[2];
assert.equal(detail.textContent, "3d6+1 · 17 (6 + 6 + 5), 8 (6 + 2), 4");
const dieNodes = detail.children.filter((node) => node.tagName);
// The core classes no single die (D13): without a `dice.classify` provider they are plain, and the
// roll's `classes` rank the row.
assert.deepEqual(dieNodes.map((die) => [die.className, die._text, die.title]),
  [["table-dice-log__die is-plain", "17", "6 + 6 + 5"], ["table-dice-log__die is-plain", "8", "6 + 2"],
    ["table-dice-log__die is-plain", "4", undefined]]);
assert.ok(log.list.children[0].classes.has("is-megacrit"));
assert.deepEqual(dieNodes.map((die) => die.children.map((hidden) => [hidden.className, hidden.textContent])),
  [[["table-dice-log__throws", " (6 + 6 + 5)"]], [["table-dice-log__throws", " (6 + 2)"]], []]);
assert.equal(log.list.children[1].children[2].textContent, "1d6 · 4");
// A history row has its player's colour, as it had live; a campaign roll has none.
assert.equal(log.list.children[0].style.values["--roll-color"], "#ff6b6b");
assert.equal(log.list.children[1].style.values["--roll-color"], undefined);
assert.equal(log.older.hidden, false);

// A live roll is the history entry: shown at once, counted while closed, never refetched.
const live = { type: "dice.rolled", ...entry(4), by_user_id: 1, color_user_id: 9,
  actor: { provider: "test", kind: "character", id: "5" }, header: "<img src=x onerror=alert(1)>", description: "<script>bad()</script>",
  total: 6, player_color: "#000000" };
const untouched = log.list.children[0];
log.addLive(live);
assert.equal(requests.length, 1, "a live roll needs no history request");
assert.equal(log.list.children.length, 3);
assert.equal(log.list.children[1], untouched, "rows of other rolls are kept, not rebuilt");
assert.equal(log.list.children[0].children[1].textContent, live.header);
assert.equal(log.list.children[0].children[4].textContent, live.description);
assert.equal(log.list.children[0].style.values["--roll-color"], "#ff6b6b");
assert.equal(log.announcement.textContent, `Aldric: ${live.header} 6`);
log.addLive(live);
assert.deepEqual(states.at(-1), { available: true, open: false, unread: 1 }, "a repeated roll counts once");

log.toggle();
assert.equal(log.element.hidden, false);
assert.deepEqual(states.at(-1), { available: true, open: true, unread: 0 });
log.addLive({ ...live, roll_id: "r5", at: live.at + 1000, roller: null, header: "" });
assert.equal(states.at(-1).unread, 0, "nothing is unread while the log is open");
assert.equal(log.list.children[0].children[0].children[0].textContent, "GM");
assert.equal(log.announcement.textContent, "GM: Roll 6", "an empty header reads as the row does");
log.close.click();
assert.equal(log.element.hidden, true);
assert.equal(dismissed, 1, "closing with X hands the focus back");

log.older.click();
assert.equal(requests[1].url, "https://example.test/table/1/dice-log/?cursor=c2");
answer(1, { records: [entry(1, { header: "Older" })], cursor: null });
await tick();
assert.equal(labels(log).at(-1), "Older");
assert.equal(log.older.hidden, true);

// A reconnect pages back until it meets the rolls shown before; the old cursor stays.
log.setEnabled(true);
assert.equal(requests[2].url, "/table/1/dice-log/", "the newest page has no cursor");
answer(2, { records: [entry(9, { header: "Missed" }), entry(8)], cursor: "c8" });
await tick();
assert.equal(requests[3].url, "https://example.test/table/1/dice-log/?cursor=c8");
answer(3, { records: [entry(7), entry(6), entry(5)], cursor: "c5" });
await tick();
assert.equal(requests.length, 4, "the gap is closed once a page reaches the known rolls");
// r5 came live before and again in the history: one row.
assert.equal(log.list.children.length, 9);
assert.equal(labels(log)[0], "Missed");
assert.deepEqual(log.order, ["r9", "r8", "r7", "r6", "r5", "r4", "r3", "r2", "r1"], "newest first, by at");
assert.equal(log.older.hidden, true, "the history below was complete and stays so");

// A longer gap drops the old rolls, so "older" continues right below the new ones.
log.setEnabled(true);
for (let page = 0; page < 5; page++) {
  const top = 100 - page * 2;
  answer(4 + page, { records: [entry(top), entry(top - 1)], cursor: `c${top - 1}` });
  await tick();
}
assert.equal(requests.length, 9, "at most five pages close a gap");
assert.deepEqual(log.list.children.length, 10);
assert.equal(log.nextCursor, "c91");
assert.equal(log.older.hidden, false);

// Disable for a master/unauthorized state, discarding stale rows and cancelling an in-flight page.
log.setEnabled(true);
log.setEnabled(false);
answer(9, { records: [entry(200)], cursor: null });
await tick();
assert.equal(log.element.hidden, true);
assert.equal(log.list.children.length, 0);
assert.deepEqual(states.at(-1), { available: false, open: false, unread: 0 });

// A failed load offers an actual retry control.
log.setEnabled(true);
requests[10].resolve({ ok: false, status: 403, redirected: false, type: "basic",
  headers: { get: () => "application/json" }, json: async () => ({ error: "denied" }) });
await tick();
assert.equal(log.retry.hidden, false);
log.retry.click();
answer(11, { records: [], cursor: null });
await tick();
assert.equal(log.retry.hidden, true);
assert.equal(log.status.textContent, "No rolls yet");

// Table state gates the panel before any request; live rolls still feed the existing DiceTray.
const gates = [];
const fake = fakeTable({
  diceLog: { setEnabled: (enabled) => gates.push(enabled), addLive: (roll) => gates.push(roll.roll_id) },
  store: fakeStore({ me: { user_id: 1, is_gm: false } }),
  dice: { roll: () => Promise.resolve() },
});
fake._syncDiceLog(true);
fake._syncDiceLog(false);
// An anonymous viewer reads the log too.
fake.store.me.user_id = null;
fake._syncDiceLog(false);
fake._onDiceRolled(live);
assert.deepEqual(gates, [false, true, true, "r4"]);

let animations = 0;
fakeTable({ dice: { roll: () => { animations++; return Promise.resolve(); } } })._onDiceRolled(live);
assert.equal(animations, 1, "without an entitled log, only DiceTray handles the live roll");
