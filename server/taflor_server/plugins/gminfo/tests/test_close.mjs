// Escape on the table closes one thing at a time, the most transient first, and the GM info card
// (which no press on the table closes any more) last (Table._onEscape, GmInfos.closeByEscape).
// With the focus on the card read beside the map, every other key is the table's, and Delete
// deletes nothing (GmInfoCard.keysPass, Table._keyOnTable).
import assert from "node:assert/strict";
import test from "node:test";

import { fakeTable } from "../../../tests/js/fakes.mjs";

globalThis.window ??= /** @type {any} */ ({ addEventListener() {}, setTimeout, clearTimeout });
globalThis.HTMLElement ??= class {};
/** Just enough DOM: nodes with a parent chain and `closest` by a predicate. */
class FakeNode {
  constructor({ parent = null, matches = () => false, scrolls = false } = {}) {
    this.parentElement = parent;
    this.matches = matches;
    this.scrollHeight = scrolls ? 1000 : 10;
    this.clientHeight = 10;
  }
  closest(selector) {
    for (let node = this; node; node = node.parentElement) if (node.matches(selector)) return node;
    return null;
  }
}
globalThis.Node ??= FakeNode;
globalThis.Element ??= FakeNode;
globalThis.getComputedStyle ??= () => ({ overflowY: "auto" });
// The plugin's modules import `@taflor/api`, which the testkit resolves once it is loaded.
await import("../../../../../testkit/index.js");
const { GmInfos } = await import("../GmInfos.js");
const { GmInfoCard } = await import("../GmInfoCard.js");
const { cardChrome, cardEscape } = await import("../main.js");
// The ruler is the measure plugin's tool (S4-E9a): its entry in the chain, over a stand-in ruler.
const { rulerTool } = await import("../../measure/ruler.js");

/**
 * Put the measure plugin's ruler tool into the table's chain, as its plugin does.
 * @param {any} table
 * @param {any} ruler  the stand-in RulerTool
 */
function withRuler(table, ruler) {
  const tools = table.tools.forPlugin({ id: "measure", bundled: true });
  tools.register(rulerTool(() => ruler, tools));
  return tools;
}

/**
 * A table with a GM info card, the tools of the Escape order and a log of what closed.
 * @param {{measuring?: boolean, ruler?: boolean, panel?: boolean, card?: "open" | "editing" | null}} [state]
 */
function escapeTable({ measuring = false, ruler = false, panel = false, card = "open" } = {}) {
  const closed = [];
  const gmInfos = {
    openId: card ? "pin" : null,
    card: { isOpen: !!card, editing: card === "editing" },
    close() {
      if (!this.card.isOpen) return false;
      closed.push("card");
      this.card.isOpen = false;
      this.openId = null;
      return true;
    },
  };
  gmInfos.closeByEscape = GmInfos.prototype.closeByEscape;
  const table = fakeTable({
    transformer: { isActive: false, cancel: () => closed.push("handle drag") },
    mapPanel: { fitting: false, cancelFit: () => closed.push("fit") },
    characterPanel: { get isOpen() { return panel; }, close: () => { closed.push("panel"); panel = false; } },
  });
  // The plugin's step in the Escape order (its `attach` registers it so).
  table.tools.register("gminfo:gminfo-card", cardEscape(table, /** @type {any} */ (gmInfos)), "gminfo");
  const rulers = withRuler(table, {
    get isMeasuring() { return measuring; },
    cancel: () => { closed.push("measurement"); measuring = false; },
    setActive: (/** @type {boolean} */ on) => { if (!on) closed.push("ruler"); },
  });
  if (ruler || measuring) rulers.activate("ruler");
  table.selection.on("change", () => closed.push(`selection ${table.selection.size}`));
  /** One real Escape through the table's key handler; whether it took it. */
  const escape = (fields = {}) => {
    const event = { key: "Escape", code: "Escape", target: null, defaultPrevented: false, ...fields,
      preventDefault() { this.defaultPrevented = true; } };
    table._onKeyDown(/** @type {any} */ (event));
    return event.defaultPrevented;
  };
  return { table, gmInfos, closed, escape };
}

test("Escape closes one thing at a time: measurement, ruler, panel, selection, then the card", () => {
  const { table, closed, escape } = escapeTable({ measuring: true, ruler: true, panel: true });
  table.selection.set(["token"]);
  closed.length = 0;
  for (let press = 0; press < 5; press++) assert.equal(escape(), true, `press ${press + 1} is taken`);
  assert.deepEqual(closed, ["measurement", "ruler", "panel", "selection 0", "card"]);
  assert.equal(escape(), false, "nothing left: the Escape is not taken");
});

test("a selection of just the open pin came with the card: Escape closes the card first", () => {
  const { table, closed, escape } = escapeTable();
  table.selection.set(["pin"]);
  closed.length = 0;
  escape();
  assert.deepEqual(closed, ["card"], "the pin stays selected");
  escape();
  assert.deepEqual(closed, ["card", "selection 0"]);
});

test("the card's form keeps what was typed: Escape on the table deselects and leaves it", () => {
  const { table, gmInfos, closed, escape } = escapeTable({ card: "editing" });
  table.selection.set(["pin"]);
  closed.length = 0;
  escape();
  assert.deepEqual(closed, ["selection 0"]);
  assert.equal(escape(), false);
  assert.equal(gmInfos.card.isOpen, true);
});

test("an Escape a menu, picker, the panel or the card already took closes nothing on the table", () => {
  const { table, closed, escape } = escapeTable({ panel: true });
  table.selection.set(["token"]);
  closed.length = 0;
  escape({ defaultPrevented: true });
  assert.deepEqual(closed, []);
});

// ---- Keys with the focus on the card ----

/** The card on the viewport: the article (a dialog), its scrolling text, its × and a token. */
function cardDom() {
  const viewport = new FakeNode();
  const card = new FakeNode({ parent: viewport, matches: (selector) => selector.includes("[role='dialog']") });
  const text = new FakeNode({ parent: card, scrolls: true });
  const close = new FakeNode({ parent: card, matches: (selector) => selector.startsWith("button") });
  const inside = (node) => { for (let n = node; n; n = n.parentElement) if (n === card) return true; return false; };
  return { viewport, card, text, close, inside };
}

/** A key event at `target`; what stopped or prevented it. */
function keyEvent(key, target, fields = {}) {
  return { key, code: key.startsWith("Arrow") ? key : `Key${key.toUpperCase()}`, target, repeat: false, ctrlKey: false, metaKey: false,
    altKey: false, shiftKey: false, isComposing: false, defaultPrevented: false, stopped: false,
    preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, ...fields };
}

test("read beside the map, the card passes the table its keys: Escape stays its own, the form and buttons keep theirs", () => {
  const dom = cardDom();
  const closed = [];
  const card = Object.assign(Object.create(GmInfoCard.prototype), {
    element: { contains: dom.inside }, editing: false, actions: { close: () => closed.push("card") },
    _text: { clientHeight: 400, scrolled: 0, scrollBy({ top }) { this.scrolled += top; } }, _restoring: null,
  });
  for (const key of ["ArrowRight", "m", "r", "Delete", " "]) {
    for (const target of [dom.card, dom.text]) {
      const event = keyEvent(key, target);
      card._onKey(event);
      assert.equal(event.stopped, false, `${key} reaches the table`);
    }
  }
  const page = keyEvent("PageDown", dom.text);
  card._onKey(page);
  assert.deepEqual([page.defaultPrevented, card._text.scrolled], [true, 360], "PageDown scrolls the text");
  const onButton = keyEvent("m", dom.close);
  card._onKey(onButton);
  assert.equal(onButton.stopped, true, "a key on the card's button stays there");
  card.editing = true;
  const typed = keyEvent("m", dom.card);
  card._onKey(typed);
  assert.equal(typed.stopped, true, "with the form open nothing is the table's");
  card.editing = false;
  const escape = keyEvent("Escape", dom.text);
  card._onKey(escape);
  assert.deepEqual([closed, escape.stopped], [["card"], true], "Escape closes the card and nothing behind it");
});

test("with the focus on the card the arrows pan, M measures, and Delete deletes no selection", () => {
  const dom = cardDom();
  const panned = [];
  const ruler = [];
  let deleted = 0;
  const table = fakeTable({
    viewport: { contains: (node) => node === dom.viewport || dom.inside(node) },
    overlay: { contains: () => false },
  });
  table.chrome.add(cardChrome(/** @type {any} */ ({ card: { element: { contains: dom.inside }, isOpen: true, keysPass: (target) => dom.inside(target) && target !== dom.close } })));
  table._setPanKey = (code, on) => panned.push([code, on]);
  table._setKeyPanFast = () => {};
  withRuler(table, { isMeasuring: false, cancel() {}, setActive: (/** @type {boolean} */ on) => ruler.push(on) });
  table.deleteSelection = () => deleted++;
  // The card is a dialog and its text scrolls: neither holds the arrows back.
  const arrow = keyEvent("ArrowRight", dom.text);
  table._onKeyDown(arrow);
  assert.deepEqual(panned, [["ArrowRight", true]]);
  assert.equal(arrow.defaultPrevented, true);
  table._onKeyDown(keyEvent("m", dom.card));
  assert.deepEqual(ruler, [true]);
  for (const selected of [["pin"], ["token"]]) {
    table.selection.set(selected);
    for (const key of ["Delete", "Backspace"]) table._onKeyDown(keyEvent(key, dom.text, { code: key }));
  }
  assert.equal(deleted, 0, "neither its own pin nor a selected token");
  // On the map itself Delete still deletes.
  table._onKeyDown(keyEvent("Delete", dom.viewport, { code: "Delete" }));
  assert.equal(deleted, 1);
});

test("a new GM info whose form closes unsaved isn't kept; a saved, an older or a filled one is", () => {
  globalThis.document ??= /** @type {any} */ ({ activeElement: null });
  /** A GmInfos with its card's form open on `openId`, and what got deleted. */
  const infos = (/** @type {string} */ openId, /** @type {string | null} */ unsaved, data = {}) => {
    const deleted = [];
    const objects = new Map([[openId, { id: openId, pin: null, data: { name: "", data }, setOpen() {} }]]);
    const self = /** @type {any} */ ({
      openId,
      _unsaved: unsaved,
      card: {
        isOpen: true,
        editing: true,
        element: { contains: () => false },
        hide() {
          this.isOpen = false;
          this.editing = false;
        },
      },
      table: { sync: { delete: (/** @type {string} */ id) => deleted.push(id) }, selection: { remove() {} }, viewport: { focus() {} } },
      get: (/** @type {string} */ id) => objects.get(id),
      _watchChrome() {},
      schedule() {},
    });
    self.close = GmInfos.prototype.close;
    self._discardUnsaved = GmInfos.prototype._discardUnsaved;
    return { self, deleted };
  };
  // × or Escape on the form of one just added: it goes.
  const added = infos("new", "new");
  added.self.close();
  assert.deepEqual(added.deleted, ["new"]);
  assert.equal(added.self._unsaved, null);
  // Cancel ends the form (formEnded false): it goes, and its card closes.
  const cancelled = infos("new", "new");
  cancelled.self.card.editing = false;
  cancelled.self._discardUnsaved("new");
  assert.deepEqual(cancelled.deleted, ["new"]);
  assert.equal(cancelled.self.card.isOpen, false);
  // Saved once (formEnded true clears `_unsaved`), an older one, one with text: kept.
  for (const [what, kept] of /** @type {const} */ ([["saved", infos("new", null)], ["older", infos("old", "new")], ["filled", infos("new", "new", { text: "Trap" })]])) {
    kept.self.close();
    assert.deepEqual(kept.deleted, [], what);
  }
});
