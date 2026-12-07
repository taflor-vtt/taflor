// The panel's pages follow their token's health (Table._followPanelVitals): which page shows a
// token's health (`vitalsPage`), and that only that page is asked to reload (`refreshPage`).
import assert from "node:assert/strict";
import test from "node:test";

import { CharacterPanel, vitalsPage } from "../../static/table/js/CharacterPanel.js";

const token = (id, source) => ({ id, kind: "token", data: { source } });
const ref = (kind, id) => ({ provider: "host", kind, id });

test("a foe's and a pet's page by the token, a character's by its source", () => {
  assert.equal(vitalsPage(token("t1", ref("foe", "9"))), "foe:t1");
  assert.equal(vitalsPage(token("t2", ref("pet", "4"))), "pet:t2");
  assert.equal(vitalsPage(token("t3", ref("character", "5"))), "character:5");
  assert.equal(vitalsPage(token("t4", ref("npc", "6"))), "character:6");
});

test("other objects show no health in the panel", () => {
  assert.equal(vitalsPage(token("t5", null)), null);
  assert.equal(vitalsPage(token("t6", ref("vehicle", "2"))), null);
  assert.equal(vitalsPage({ id: "n1", kind: "note", data: { source: ref("character", "5") } }), null);
});

test("only the page shown or loading is asked to reload", () => {
  const posted = [];
  const frame = (name) => ({ contentWindow: { postMessage: (message) => posted.push([name, message.type]) } });
  const panel = {
    _frames: new Map(),
    frame: frame("shown"),
    _pending: frame("pending"),
    _loadedKey: "character:5",
    _pendingKey: "foe:t1",
  };
  const refresh = (page) => CharacterPanel.prototype.refreshPage.call(panel, page);
  globalThis.window = { location: { origin: "https://taflor.example" } };
  try {
    refresh("character:5");
    refresh("foe:t1");
    refresh("character:6");
    refresh("pet:t1");
  } finally {
    delete globalThis.window;
  }
  assert.deepEqual(posted, [
    ["shown", "table-panel-refresh"],
    ["pending", "table-panel-refresh"],
  ]);
});
