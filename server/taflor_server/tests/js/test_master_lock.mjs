// A master plot's table opens locked (MasterLock.js), from the page load on: the card unlocks it,
// the pill locks it again, and nothing of it shows on other tables. With it, what the sync does when the table
// becomes read-only: nothing made before is lost, nothing new goes out.
import assert from "node:assert/strict";
import test from "node:test";

/** Just enough DOM for the card and the pill. */
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this.hidden = false;
    this.className = "";
    this.textContent = "";
    this.classList = { add() {} };
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  append(...children) { this.children.push(...children); }
  prepend(...children) { this.children.unshift(...children); }
  remove() {}
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  contains(node) { return node === this || this.children.some((child) => child.contains?.(node)); }
  focus() { globalThis.document.activeElement = this; }
  click() { for (const listener of this.listeners.click ?? []) listener({}); }
}
globalThis.document = {
  documentElement: { lang: "en" },
  activeElement: null,
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
  addEventListener() {},
};
globalThis.window = { setTimeout, clearTimeout, addEventListener() {}, removeEventListener() {} };
globalThis.WebSocket = { OPEN: 1 };

const { Access } = await import("../../static/table/js/access.js");
const { ObjectStore } = await import("../../static/table/js/ObjectStore.js");
const { fakeTable } = await import("./fakes.mjs");
// The markers plugin places markers (S4-E9c): its kind's `attach` brings the marker tool.
await (await import("./bundled.mjs")).startBundled("markers");
const { attach: attachMarkers } = await import("../../plugins/markers/main.js");
const { MarkerStylePicker } = await import("../../plugins/markers/MarkerStylePicker.js");
const { MasterLock } = await import("../../static/table/js/MasterLock.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");

const GM = { user_id: 1, is_gm: true };
const shown = (lock) => [!lock.element.hidden, !lock.card.hidden, !lock.pill.hidden];

test("a master table opens locked, unlocks with the card and locks again with the pill", () => {
  const access = new Access({ me: GM });
  const root = new Element("div");
  root.append(new Element("div"));
  const lock = new MasterLock({ root, access });
  assert.deepEqual(shown(lock), [false, false, false], "nothing before the table is known");
  assert.equal(root.children[0], lock.element, "first in the tab order, before the table and the HUD");

  // The page did not say so: the state's capabilities without `players` lock it.
  lock.begin(true);
  assert.deepEqual([access.locked, access.readOnly, access.seesHidden], [true, true, true]);
  assert.deepEqual(shown(lock), [true, true, false]);
  assert.equal(lock.card.attributes["aria-labelledby"], "table-masterlock-title");

  // The keyboard stays on the button that takes the pressed one's place.
  lock.unlockButton.focus();
  lock.unlockButton.click();
  assert.deepEqual([access.locked, access.mayManage], [false, true]);
  assert.deepEqual(shown(lock), [true, false, true]);
  assert.equal(document.activeElement, lock.lockButton);

  lock.lockButton.click();
  assert.deepEqual([access.locked, access.mayManage], [true, false]);
  assert.deepEqual(shown(lock), [true, true, false]);
  assert.equal(document.activeElement, lock.unlockButton);

  // A lock set elsewhere shows too: the card follows the access object.
  access.setLocked(false);
  assert.deepEqual(shown(lock), [true, false, true]);
});

test("the page's lock holds before the state, which confirms or lifts it", () => {
  // As the page builds it: no state yet, so no user and no role.
  const access = new Access({ role: "gm" });
  const lock = new MasterLock({ root: new Element("div"), access, locked: true });
  assert.deepEqual([access.locked, access.readOnly], [true, true]);
  assert.deepEqual(shown(lock), [true, true, false], "the card is there from the page load");

  access.update({ me: GM });
  lock.begin(true);
  assert.deepEqual([access.locked, access.role], [true, "gm"]);
  assert.deepEqual(shown(lock), [true, true, false]);

  // Unlocked before the state arrived: the user's choice stands.
  const early = new Access({ role: "gm" });
  const earlyLock = new MasterLock({ root: new Element("div"), access: early, locked: true });
  earlyLock.unlockButton.click();
  early.update({ me: GM });
  earlyLock.begin(true);
  assert.equal(early.locked, false);
  assert.deepEqual(shown(earlyLock), [true, false, true]);

  // A state that says otherwise wins over the page.
  const other = new Access({ role: "gm" });
  const otherLock = new MasterLock({ root: new Element("div"), access: other, locked: true });
  other.update({ me: GM });
  otherLock.begin(false);
  assert.equal(other.locked, false);
  assert.deepEqual(shown(otherLock), [false, false, false]);
});

test("other tables, and a master's visitors, are never locked by it", async (t) => {
  for (const [name, me, role, master] of [
    ["a campaign's GM", GM, null, false],
    ["a campaign's player", { user_id: 2, is_gm: false }, null, false],
    ["a master's preview", { user_id: null, is_gm: false, role: "preview" }, "preview", true],
  ]) {
    await t.test(name, () => {
      const access = new Access({ me, role });
      const lock = new MasterLock({ root: new Element("div"), access });
      lock.begin(master);
      lock.setLocked(true);
      assert.equal(access.locked, false);
      assert.deepEqual(shown(lock), [false, false, false]);
    });
  }
});

/** A SyncClient without its constructor: only what sending needs. */
function client(open) {
  const wire = [];
  const sync = Object.assign(Object.create(SyncClient.prototype), {
    readOnly: false,
    config: { upload_url: "/upload/", csrf_token: "" },
    socket: open ? { readyState: 1, send: (text) => wire.push(JSON.parse(text)) } : null,
    _pendingPreviews: new Map(),
    _lastPreview: new Map(),
    _previewTimer: 0,
    _queuedUpdates: new Map(),
    _queuedDeletes: new Set(),
    _queuedCreates: [],
    _emitQueued() {},
  });
  return { sync, wire };
}

test("on a master page nothing made before the first state reaches the sync", async () => {
  const { sync, wire } = client(false);
  let creates = 0;
  const create = sync.create;
  sync.create = (...args) => { creates += 1; return create.apply(sync, args); };
  // The page: locked by `identity.me.locked`, the socket still connecting, no state yet. Without
  // the lock the user would count as a player, who may add measures by default.
  assert.equal(new Access().may("measure:measure", "create"), true);
  const access = new Access({ role: "gm", locked: true });
  const store = new ObjectStore(access);
  const table = fakeTable({
    store,
    sync,
    uploader: { enabled: () => access.mayManage },
    looks: { get: () => ({}), remember() {} },
    pings: { take: () => true, show() {} },
    characterPanel: null,
  });
  const lock = new MasterLock({ root: new Element("div"), access, locked: true });
  table._applyAccess(); // what `start()` does before it connects
  assert.equal(sync.readOnly, true);
  assert.deepEqual(table._coreAddEntries().filter((entry) => entry.when()).map((entry) => entry.id), []);

  // The markers plugin's entries: no user id before the first state, and the table locked.
  const detachMarkers = attachMarkers(table);
  let pickers = 0;
  const open = MarkerStylePicker.prototype.open;
  MarkerStylePicker.prototype.open = async () => { pickers += 1; return { group: "position", style: "markers:pin" }; };
  try {
    const placeMarker = table.mounts.addMenu.get("markers:marker");
    assert.equal(access.userId, null, "no user id before the first state");
    assert.equal(placeMarker.when(access), false);
    assert.deepEqual(table.mounts.contextMenu.get("markers:marker-here").build({ at: { x: 0, y: 0 }, access }), []);

    // Direct calls, past the Add menu: each create path asks the access object itself (the
    // measure plugin's: its own test).
    table.addNote({ x: 0, y: 0 });
    table.openPicker("tokens");
    await placeMarker.run({ x: 0, y: 0 });
    assert.equal(pickers, 0, "the marker picker doesn't open");
    sync.update("a", { x: 1 });
    sync.delete("a");
    assert.equal(creates, 0);
    assert.deepEqual([sync._queuedCreates, [...sync._queuedUpdates], [...sync._queuedDeletes]], [[], [], []]);

    // The state arrives and the queue is flushed: nothing was waiting.
    store.apply({ type: "state", me: GM, capabilities: ["core"], table: { id: 1, name: "Master", settings: {}, ext: {} }, objects: [] });
    assert.equal(store.isMaster, true, "no players: a master plot's table");
    lock.begin(store.isMaster);
    table._applyAccess();
    sync.socket = { readyState: 1, send: (text) => wire.push(JSON.parse(text)) };
    sync._flushQueue();
    assert.deepEqual(wire, []);
    assert.deepEqual([access.role, access.locked, sync.readOnly], ["gm", true, true]);
    // With the user known but the table still locked, no marker either.
    assert.equal(placeMarker.when(access), false);
    await placeMarker.run({ x: 0, y: 0 });
    assert.deepEqual([pickers, creates, wire], [0, 0, []]);
  } finally {
    MarkerStylePicker.prototype.open = open;
    detachMarkers();
  }
});

test("locking keeps what was queued while offline and sends it on reconnect", () => {
  const { sync, wire } = client(false);
  sync.update("a", { x: 1 });
  sync.delete("b");
  sync.setReadOnly(true);
  // Made while locked: dropped, not queued.
  sync.update("c", { x: 3 });
  sync.delete("d");
  assert.deepEqual([[...sync._queuedUpdates.keys()], [...sync._queuedDeletes]], [["a"], ["b"]]);

  sync.socket = { readyState: 1, send: (text) => wire.push(JSON.parse(text)) };
  sync._flushQueue();
  assert.deepEqual(wire, [{ type: "object.delete", id: "b" }, { type: "object.update", id: "a", patch: { x: 1 } }]);
  sync.update("e", { x: 5 });
  assert.equal(wire.length, 2, "still locked: nothing new goes out");
});

test("locking sends the pending previews first, then nothing", async () => {
  const { sync, wire } = client(true);
  sync._lastPreview.set("a", performance.now());
  sync.preview("a", { x: 7 });
  assert.deepEqual(wire, [], "throttled: it waits for its tick");
  sync.setReadOnly(true);
  assert.deepEqual(wire, [{ type: "object.preview", id: "a", patch: { x: 7 } }]);
  sync.preview("a", { x: 8 });
  sync.update("a", { x: 8 });
  assert.equal(wire.length, 1);
  sync.setReadOnly(false);
  sync.update("a", { x: 9 });
  assert.deepEqual(wire.at(-1), { type: "object.update", id: "a", patch: { x: 9 } });
});
