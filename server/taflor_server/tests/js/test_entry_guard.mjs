// The table page's entry guard (static/table/js/entryGuard.js), a classic script: run in a context
// of its own with a fake page, sessionStorage and clock, then the entry script's `load` or `error`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

import { Element } from "./dom.mjs";

const SOURCE = readFileSync(new URL("../../static/table/js/entryGuard.js", import.meta.url), "utf8");

/** A sessionStorage, or one that throws like a browser's that is switched off. */
function storage({ off = false } = {}) {
  const items = new Map();
  return {
    items,
    getItem: (key) => (items.has(key) ? items.get(key) : null),
    setItem: (key, value) => {
      if (off) throw new Error("SecurityError");
      items.set(key, String(value));
    },
    removeItem: (key) => items.delete(key),
  };
}

/**
 * A table page with the guard loaded: `fire("load" | "error", id)` sends the event to the
 * document's listeners as a script `id` would, `elapse(ms)` runs the timers that are due by then.
 */
function page({ store = storage(), storageOff = false, labels = null, now = 1_000_000, path = "/table/1/" } = {}) {
  const listeners = { load: [], error: [] };
  const timers = [];
  const clock = { now };
  const root = new Element("div");
  const config = new Element("script");
  config.textContent = JSON.stringify(labels ? { labels } : {});
  const reloads = [];
  const window = {
    location: { pathname: path, reload: () => reloads.push(clock.now) },
    setTimeout: (callback, delay) => timers.push({ at: clock.now + delay, callback }),
  };
  Object.defineProperty(window, "sessionStorage", {
    get() {
      if (storageOff) throw new Error("SecurityError");
      return store;
    },
  });
  const document = {
    body: new Element("body"),
    createElement: (tag) => new Element(tag),
    getElementById: (id) => {
      if (id === "table-root") return root;
      if (id === "table-config") return config;
      if (id === "table-entry-failed") return root.children.find((child) => child.id === id) ?? null;
      return null;
    },
    addEventListener: (type, listener, capture) => {
      assert.equal(capture, true, "script events don't bubble: the guard must listen while they go down");
      listeners[type].push(listener);
    },
  };
  const context = vm.createContext({ window, document, Element, JSON, Date: { now: () => clock.now }, Boolean, String });
  vm.runInContext(SOURCE, context);
  return {
    store,
    root,
    reloads,
    fire(type, id = "table-entry") {
      const target = new Element("script");
      target.id = id;
      for (const listener of listeners[type]) listener({ type, target });
    },
    elapse(ms) {
      clock.now += ms;
      for (const timer of timers.splice(0).sort((a, b) => a.at - b.at)) {
        if (timer.at <= clock.now) timer.callback();
        else timers.push(timer);
      }
    },
    notice: () => root.children.find((child) => child.id === "table-entry-failed") ?? null,
  };
}

/** The notice's text and button, as the user sees them. */
function noticeTexts(notice) {
  const card = notice.children[0];
  return { role: card.getAttribute("role"), text: card.children[0].textContent, button: card.children[1].textContent };
}

test("a failed entry reloads the page once, after a moment, and notes it for the tab", () => {
  const first = page();
  first.fire("error");
  assert.deepEqual(first.reloads, [], "no reload before the network had a moment");
  first.elapse(1000);
  assert.deepEqual(first.reloads, [1_001_000]);
  assert.equal(first.notice(), null);
  assert.deepEqual(JSON.parse(first.store.getItem("table.entryReload")), { path: "/table/1/", at: 1_000_000 });
});

test("when the reload fails too, the page shows the notice instead of reloading again", () => {
  const store = storage();
  page({ store }).fire("error");
  const second = page({ store, now: 1_005_000, labels: { "entry.failed": "Der Tisch wurde nicht vollständig geladen.", "version.reload": "Jetzt neu laden" } });
  second.fire("error");
  second.elapse(60_000);
  assert.deepEqual(second.reloads, []);
  assert.deepEqual(noticeTexts(second.notice()), { role: "alert", text: "Der Tisch wurde nicht vollständig geladen.", button: "Jetzt neu laden" });
  assert.ok(second.root.classList.contains("table-root"), "the notice has the table's colours");
  // A second error of the same page adds no second notice.
  second.fire("error");
  assert.equal(second.root.children.length, 1);
  // Its button reloads, by the user's hand.
  second.notice().children[0].children[1].click();
  assert.deepEqual(second.reloads, [1_065_000]);
});

test("a load that works removes the note, so a later failure reloads once again", () => {
  const store = storage();
  page({ store }).fire("error");
  const reloaded = page({ store, now: 1_002_000 });
  reloaded.fire("load");
  assert.equal(store.getItem("table.entryReload"), null);
  const later = page({ store, now: 1_010_000 });
  later.fire("error");
  later.elapse(1000);
  assert.equal(later.reloads.length, 1);
});

test("an old note, or one of another page, doesn't hold the reload back", () => {
  const store = storage();
  store.setItem("table.entryReload", JSON.stringify({ path: "/table/1/", at: 1_000_000 - 61_000 }));
  const stale = page({ store });
  stale.fire("error");
  stale.elapse(1000);
  assert.equal(stale.reloads.length, 1);
  store.setItem("table.entryReload", JSON.stringify({ path: "/table/2/", at: 1_000_000 }));
  const other = page({ store });
  other.fire("error");
  other.elapse(1000);
  assert.equal(other.reloads.length, 1);
  store.setItem("table.entryReload", "{not json");
  const garbled = page({ store });
  garbled.fire("error");
  garbled.elapse(1000);
  assert.equal(garbled.reloads.length, 1);
});

test("without sessionStorage the page can't tell its reloads apart: the notice at once, in English", () => {
  for (const options of [{ storageOff: true }, { store: storage({ off: true }) }]) {
    const blind = page(options);
    blind.fire("error");
    blind.elapse(60_000);
    assert.deepEqual(blind.reloads, []);
    assert.deepEqual(noticeTexts(blind.notice()), {
      role: "alert",
      text: "The table didn't load completely. Check your connection and reload the page.",
      button: "Reload now",
    });
  }
});

test("other scripts' events are none of the guard's business", () => {
  const quiet = page();
  quiet.fire("error", "plugin-script");
  quiet.fire("load", "table-entry");
  quiet.elapse(60_000);
  assert.deepEqual(quiet.reloads, []);
  assert.equal(quiet.notice(), null);
});
