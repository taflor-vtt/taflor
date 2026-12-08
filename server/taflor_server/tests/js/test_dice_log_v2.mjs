// The dice log with a v2 server (SPEC §8.5): live `dice.rolled` and history entries share their
// hex `roll_id`, so a roll shows once; rows are ordered by `at`, newest first; a system roll's
// `classes` rank its row like the tray's card.
import assert from "node:assert/strict";
import test from "node:test";

/** Just enough DOM for the log's rows. */
class Element {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.parent = null;
    this.hidden = false;
    this._text = "";
    this.classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => this.classes.add(name)),
      toggle: (name, on) => (on ? this.classes.add(name) : this.classes.delete(name)),
    };
    this.style = { values: {}, setProperty: (key, value) => (this.style.values[key] = value) };
  }
  set className(value) { this.classes = new Set(String(value).split(" ").filter(Boolean)); }
  get className() { return [...this.classes].join(" "); }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  append(...children) {
    for (const child of children) {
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
  setAttribute() {}
  addEventListener() {}
}

globalThis.document = { createElement: (tag) => new Element(tag), createElementNS: (_ns, tag) => new Element(tag), documentElement: { lang: "en" } };
const { DiceLog } = await import("../../static/table/js/DiceLog.js");

/** The host's roll log: every page request waits for `answer`. */
function fakeRolls() {
  const calls = [];
  return {
    calls,
    page: (cursor) => new Promise((resolve) => calls.push({ cursor, resolve })),
    answer: async (index, page) => {
      calls[index].resolve(page);
      await new Promise((resolve) => setImmediate(resolve));
    },
  };
}

const T = 1796480000000;
/** A roll log entry of a system roll, as the server keeps and sends it. */
const entry = (id, at, extra = {}) => ({
  roll_id: id, at, roller: null, actor: null, color_user_id: 2, by_user_id: 2, header: `Roll ${id.slice(0, 4)}`,
  description: "", roll_string: "1d20", modifier: 0, total: 12, classes: [], dice: [{ value: 12, sides: 20, exploded: false }],
  ...extra,
});
/** The same roll as it arrives live. */
const live = (roll) => ({ type: "dice.rolled", ...roll, skin: "light", effects: {}, effect_tint: "event", player_color: null });
const hex = (n) => n.toString(16).padStart(32, "0");

const rowOf = (log, id) => log.rows.get(id);
const ids = (log) => log.list.children.map((row) => [...log.rows].find(([, r]) => r === row)?.[0]);

test("a live v2 roll with a hex id and classes shows up in the log, ranked by its classes", async () => {
  const rolls = fakeRolls();
  const log = new DiceLog({ root: new Element("div"), rolls });
  log.setEnabled(true);
  assert.equal(rolls.calls[0].cursor, undefined, "the newest page asks without a cursor");
  await rolls.answer(0, { records: [], cursor: null });

  const id = hex(0xabc123);
  const crit = entry(id, T, {
    header: "Attack", roll_string: "1d6!+1d20", total: 28, classes: ["crit"],
    dice: [{ value: 6, sides: 6, exploded: true }, { value: 5, sides: 6, exploded: false }, { value: 17, sides: 20, exploded: false }],
  });
  log.addLive(live(crit));
  assert.deepEqual(ids(log), [id]);
  const row = rowOf(log, id);
  assert.ok(row.classes.has("is-crit"), "the row has the roll's rank");
  const [head, label, detail, total] = row.children;
  assert.equal(label.textContent, "Attack");
  assert.equal(total.textContent, "28");
  assert.ok(total.classes.has("is-crit"));
  assert.equal(head.children.at(-1).textContent, "Critical success!");
  // The exploded die is one number with its throws; no d6 rules: the d20's 17 is no megacrit.
  assert.equal(detail.textContent, "1d6!+1d20 · 11 (6 + 5), 17");
  const dice = detail.children.filter((node) => node.tagName);
  assert.deepEqual(dice.map((die) => die.className), ["table-dice-log__die is-plain", "table-dice-log__die is-plain"]);
  assert.equal(log.entries.get(id).classes[0], "crit", "the entry keeps the classes");
  assert.equal(log.unread, 1);

  // A plain system roll gets no tag; one the system calls a fail is ranked so.
  log.addLive(live(entry(hex(2), T + 1000, { classes: ["fail"] })));
  assert.ok(rowOf(log, hex(2)).classes.has("is-fail"));
  assert.equal(rowOf(log, hex(2)).children[0].children.length, 2, "roller and time, no tag");
});

test("history and live rolls don't duplicate and stay in order", async () => {
  const rolls = fakeRolls();
  const log = new DiceLog({ root: new Element("div"), rolls });
  log.setEnabled(true);
  const [a, b, c, d, e] = [1, 2, 3, 4, 5].map(hex);
  await rolls.answer(0, { records: [entry(b, T + 2000), entry(a, T + 1000)], cursor: "p2" });
  assert.deepEqual(ids(log), [b, a]);

  // Live rolls come on top, even one whose server time ties with a history row.
  log.addLive(live(entry(c, T + 3000)));
  log.addLive(live(entry(c, T + 3000)));
  assert.deepEqual(ids(log), [c, b, a], "a repeated live roll is one row");
  assert.equal(log.unread, 1);

  // A reconnect reloads the newest page while another roll arrives live.
  log.setEnabled(true);
  log.addLive(live(entry(e, T + 5000)));
  await rolls.answer(1, { records: [entry(d, T + 4000), entry(c, T + 3000), entry(b, T + 2000)], cursor: "p3" });
  assert.equal(rolls.calls.length, 2, "the page reached the rolls shown before");
  assert.deepEqual(ids(log), [e, d, c, b, a], "one row per roll_id, newest first by at");
  assert.equal(log.nextCursor, "p2", "older pages continue where they did");

  // An older page goes below, and a roll it repeats stays one row.
  void log.loadOlder();
  assert.equal(rolls.calls[2].cursor, "p2");
  await rolls.answer(2, { records: [entry(a, T + 1000), entry(hex(0), T)], cursor: null });
  assert.deepEqual(ids(log), [e, d, c, b, a, hex(0)]);
  assert.equal(log.nextCursor, null);
  assert.equal(log.older.hidden, true);
});

test("a page that isn't a roll log page is a load error, not a crash", async () => {
  const rolls = fakeRolls();
  const log = new DiceLog({ root: new Element("div"), rolls });
  log.setEnabled(true);
  await rolls.answer(0, { rolls: [entry(hex(1), T)], next_before: 1 });
  assert.equal(log.errorAction, "latest");
  assert.equal(log.retry.hidden, false);
});

test("a row names who rolled: the character, the player rolling as themselves, else the GM", async () => {
  const rolls = fakeRolls();
  // Ann (7) is a player of the table. The GM (1) and a user who joined since (9) aren't on the list.
  const players = new Map([[7, "Ann"]]);
  const log = new DiceLog({ root: new Element("div"), rolls, playerName: (id) => players.get(id) });
  log.setEnabled(true);
  const actor = { provider: "docs", kind: "actor", id: "d4718b98" };
  // From the history: a player's roll as herself, as `dice.roll_message` builds it (no name, no
  // source, her own colour).
  await rolls.answer(0, { records: [entry(hex(1), T, { by_user_id: 7, color_user_id: 7 })], cursor: null });
  const rollerOf = (id) => rowOf(log, id).children[0].children[0].textContent;
  assert.equal(rollerOf(hex(1)), "Ann");

  const cases = [
    // The same live, and the screen reader's line says it too.
    [hex(2), { by_user_id: 7, color_user_id: 7 }, "Ann"],
    // Her roll for her character names the character.
    [hex(3), { roller: "Ann the Quick", actor, by_user_id: 7, color_user_id: 7 }, "Ann the Quick"],
    // The GM rolls as themselves, and for an NPC.
    [hex(4), { by_user_id: 1, color_user_id: 1 }, "GM"],
    [hex(5), { roller: "Harbour master", actor, by_user_id: 1, color_user_id: null }, "Harbour master"],
    // Her roll for a token hidden from this reader comes without name, source and colour: it
    // doesn't name her.
    [hex(6), { roller: null, actor: null, by_user_id: 7, color_user_id: null }, "GM"],
    // A player the page doesn't know yet, and a host's roll without a user.
    [hex(7), { by_user_id: 9, color_user_id: 9 }, "GM"],
    [hex(8), { by_user_id: null, color_user_id: null }, "GM"],
  ];
  for (const [id, fields, name] of cases) {
    log.addLive(live(entry(id, T + 1000, { header: "Search", total: 4, ...fields })));
    assert.equal(rollerOf(id), name, JSON.stringify(fields));
    assert.equal(log.announcement.textContent, `${name}: Search 4`);
  }
});
