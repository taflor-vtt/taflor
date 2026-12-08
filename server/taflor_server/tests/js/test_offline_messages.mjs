// The plugins' namespaced messages on an offline page (SPEC §6.6): the manifests' `messages` of
// the lock entries (`bundled.PAGE_MANIFEST_FIELDS`) become what OfflineSync, the page's
// authority, takes and checks (`startOfflinePlugins` declares them).
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });

const { offlineMessages } = await import("../../static/table/js/plugins/offline.js");
const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");

/** A lock entry with its manifest fields, as the page config carries it. */
const entry = (id, messages) => ({
  id,
  version: "1.0.0",
  url: null,
  integrity: null,
  settings: {},
  manifest: { kind: "client", ...(messages ? { messages } : {}) },
});

const PLUGINS = [
  entry("sea-pack", [
    { name: "gull-cry", mode: "relay", to: "others", roles: ["gm", "player"], schema: "messages/gull-cry.json", rate: "2/s" },
    { name: "tide", mode: "query", roles: ["gm"], schema: "messages/tide.json" },
  ]),
  entry("markers"),
];

test("offlineMessages: each declared message under x.<id>.<name>, without its schema", () => {
  assert.deepEqual(offlineMessages(PLUGINS), {
    "x.sea-pack.gull-cry": { mode: "relay", to: "others", roles: ["gm", "player"], rate: "2/s" },
    "x.sea-pack.tide": { mode: "query", roles: ["gm"] },
  });
  assert.deepEqual(offlineMessages([]), {});
});

test("OfflineSync takes the declared messages: relayed, and refused as the server refuses them", async () => {
  const sync = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false } });
  /** @type {any[]} */
  const sent = [];
  sync._reply = (message) => sent.push(message);
  /** @type {any[]} */
  const shared = [];
  sync._share = (message, to) => shared.push([message, to]);
  await assert.rejects(sync.sendMessage("x.sea-pack.gull-cry", 1), (/** @type {any} */ error) => error.code === "message.unregistered");

  sync.declareMessages(offlineMessages(PLUGINS));
  assert.equal(await sync.sendMessage("x.sea-pack.gull-cry", { loud: true }), undefined);
  // To the others: not back to the sender.
  assert.deepEqual(shared.at(-1), [{ type: "x.sea-pack.gull-cry", payload: { loud: true }, by: 2 }, { gm: true, players: true }]);
  // Two a second.
  await sync.sendMessage("x.sea-pack.gull-cry", 2);
  await assert.rejects(sync.sendMessage("x.sea-pack.gull-cry", 3), (/** @type {any} */ error) => error.code === "rate.limited");
  await assert.rejects(sync.sendMessage("x.sea-pack.tide", null), (/** @type {any} */ error) => error.code === "message.unregistered");
  await assert.rejects(sync.sendMessage("x.markers.gull-cry", null), (/** @type {any} */ error) => error.code === "message.unregistered");
  assert.deepEqual(sent.map((message) => [message.type, message.code]), [
    ["error", "message.unregistered"],
    ["error", "rate.limited"],
    ["error", "message.unregistered"],
    ["error", "message.unregistered"],
  ]);
});
