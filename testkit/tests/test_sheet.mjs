// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// connectSheet (src/taflor-sheet.js), the page's side of the sheet protocol: against the table's
// own SheetChannel, frame to table and back, as a sandboxed sheet page talks to the table.
import assert from "node:assert/strict";
import test from "node:test";

import { connectSheet, SheetError } from "../index.js";
import { SheetChannel } from "../../server/taflor_server/static/table/js/sheets/channel.js";

const TABLE = "https://table.example";
const ACTOR = "6f1c0e5a-1111-4222-8333-944455556666";
const ref = { provider: "docs", kind: "actor", id: ACTOR };

/** A window that delivers `message` events to its listeners, a tick later as browsers do. */
function fakeWindow(origin) {
  const listeners = new Set();
  return {
    location: { origin, href: `${origin}/` },
    addEventListener: (type, fn) => type === "message" && listeners.add(fn),
    removeEventListener: (_type, fn) => listeners.delete(fn),
    setTimeout: (fn, ms) => setTimeout(fn, ms).unref(),
    clearTimeout: (id) => clearTimeout(id),
    deliver(event) {
      setImmediate(() => [...listeners].forEach((fn) => fn(event)));
    },
    listeners,
  };
}

/**
 * The table's window and a sandboxed frame's, wired as the browser does: the frame's messages
 * come from origin "null", the table's from its own.
 */
function wire({ sync, token = null } = {}) {
  const table = fakeWindow(TABLE);
  const page = fakeWindow("null");
  // The frame's window as the table sees it (frame.contentWindow), and the table's as the page does.
  const contentWindow = { postMessage: (data) => page.deliver({ source: page.parent, origin: TABLE, data: structuredClone(data) }) };
  page.parent = { postMessage: (data) => table.deliver({ source: contentWindow, origin: "null", data: structuredClone(data) }) };
  const seen = { notices: [] };
  const channel = new SheetChannel({
    frame: /** @type {any} */ ({ contentWindow }),
    ref,
    token,
    sandboxed: true,
    url: "/plugin-frames/pbta/1.0.0/frames/actor.html",
    origins: [],
    plugin: "pbta",
    sync,
    capabilities: () => new Set(["dice", "docs"]),
    context: () => ({ lang: "en", theme: { skin: "", tokens: {} } }),
    onNotice: (message) => seen.notices.push(message),
    window: /** @type {any} */ (table),
  });
  return { table, page, channel, seen, contentWindow };
}

/** A socket that answers like the server. */
function serverSync() {
  const sent = [];
  return {
    sent,
    request: async (message) => {
      sent.push(message);
      if (message.type === "doc.get") return { type: "doc.got", doc: { id: message.id, parent: null, revision: 3, data: { name: "Mara" } } };
      if (message.type === "roll") return { type: "dice.rolled", total: 8, label: message.label };
      return { type: "error", code: "internal.error", message: "?" };
    },
    send: () => true,
    on: () => () => {},
  };
}

test("connect, then a document, a roll and a refused roll, each paired with its answer", async () => {
  const sync = serverSync();
  const { page, channel, seen } = wire({ sync, token: "tok-1" });
  const connecting = connectSheet({ caps: ["refresh"], window: /** @type {any} */ (page) });
  channel.hello();
  const sheet = await connecting;
  assert.deepEqual([sheet.ref, sheet.token, sheet.lang, sheet.origin], [ref, "tok-1", "en", TABLE]);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(channel.state, "ready");

  const doc = await sheet.get(ACTOR);
  assert.equal(doc.data.name, "Mara");
  const { roll } = await sheet.roll("2d6", { label: "Act" });
  assert.equal(roll.total, 8);
  assert.deepEqual(sync.sent.at(-1), { type: "roll", expression: "2d6", label: "Act", actor: ref, token: "tok-1" });
  const refused = sheet.request("roll.request", { spec: "2d6", label: "", actorRef: { ...ref, id: "6f1c0e5a-1111-4222-8333-000000000000" } });
  await assert.rejects(refused, (error) => error instanceof SheetError && error.code === "role.denied");

  const refreshed = new Promise((resolve) => sheet.on("refresh", resolve));
  channel.refresh("hp");
  assert.equal((await refreshed).reason, "hp");
  sheet.send("notice", { message: "Saved" });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(seen.notices, ["Saved"]);
  sheet.disconnect();
  channel.dispose();
});

test("a hello from anyone but the parent, or naming another origin, is not taken", async () => {
  const page = fakeWindow("null");
  const posted = [];
  page.parent = { postMessage: (data, origin) => posted.push([data.type, origin]) };
  const connecting = connectSheet({ window: /** @type {any} */ (page) });
  const hello = { proto: "taflor-sheet", v: 1, type: "hello", versions: [1], origin: TABLE, lang: "en", theme: { skin: "", tokens: {} }, ref };
  page.deliver({ source: {}, origin: TABLE, data: hello });
  page.deliver({ source: page.parent, origin: "https://evil.example", data: hello });
  page.deliver({ source: page.parent, origin: TABLE, data: { ...hello, versions: [2] } });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(posted, []);
  page.deliver({ source: page.parent, origin: TABLE, data: hello });
  const sheet = await connecting;
  assert.deepEqual(posted, [["ready", TABLE]]);
  sheet.disconnect();
});
