// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// memorySync(): OfflineSync as the authority, with its messages, the writes asked of it, settle().
import assert from "node:assert/strict";
import test from "node:test";

import { memorySync } from "../index.js";

const note = { id: "n1", kind: "note", x: 0, y: 0, width: 100, height: 100, data: { text: "hi" } };

test("it answers like the server: state on connect, upserts for changes", async () => {
  const sync = memorySync({ objects: [note], table: { name: "Harbour" } });
  sync.connect();
  await sync.settle();
  const [state] = sync.messages;
  assert.equal(state.type, "state");
  assert.equal(state.table.name, "Harbour");
  assert.deepEqual(state.table.ext, {}, "completed like the server's table");
  assert.deepEqual(state.objects.map((object) => object.id), ["n1"]);
  const id = await sync.create("note", { x: 10, y: 10, width: 80, height: 80, data: { text: "new" } });
  sync.update("n1", { data: { text: "changed" } });
  await sync.settle();
  assert.deepEqual(sync.messages.map((message) => message.type), ["state", "object.upserted", "object.upserted"]);
  assert.equal(sync.objects.get(String(id))?.data.text, "new");
  assert.equal(sync.objects.get("n1")?.data.text, "changed");
  assert.deepEqual(sync.calls.map(([method]) => method), ["create", "update"]);
  assert.deepEqual(sync.calls[1], ["update", "n1", { data: { text: "changed" } }]);
  // Only what OfflineSync can do is recorded.
  for (const missing of ["setExt", "send", "query"]) assert.equal(/** @type {any} */ (sync)[missing], undefined, missing);
});

test("it checks roles like the server; a refused write is still recorded", async () => {
  const sync = memorySync({ role: "player", userId: 2, objects: [note] });
  sync.connect();
  const id = await sync.create("token", { x: 0, y: 0, width: 100, height: 100 });
  await sync.settle();
  assert.equal(id, null);
  assert.equal(sync.messages.at(-1)?.type, "error");
  assert.deepEqual(sync.calls.map(([method]) => method), ["create"]);
  assert.equal(sync.me.role, "player");
});

test("the recorded arguments are copies, the seeds too", () => {
  const objects = [structuredClone(note)];
  const sync = memorySync({ objects });
  const patch = { data: { text: "a" } };
  sync.update("n1", patch);
  patch.data.text = "b";
  assert.equal(sync.calls[0][2].data.text, "a");
  assert.notEqual(sync.objects.get("n1"), objects[0]);
});
