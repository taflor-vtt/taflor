// The GM's access dialog of a document (Q12, sheets/DocAccessDialog.js): where the table offers
// it, and what one change sends over a fake socket.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.HTMLElement ??= /** @type {any} */ (Element);
globalThis.window.requestAnimationFrame ??= () => 0;

const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { fakeHost } = await import("../../../../testkit/src/host.js");
const { accessChange, DocAccessDialog } = await import("../../static/table/js/sheets/DocAccessDialog.js");

const DOC = "6f1c0e5a-1111-4222-8333-944455556666";
const ACCESS = {
  id: DOC,
  owner: null,
  default_access: 1,
  users: [{ user_id: 3, level: 2 }],
  members: [
    { user_id: 1, name: "Gwen", role: "gm" },
    { user_id: 2, name: "Pia", role: "player" },
    { user_id: 3, name: "Ole", role: "player" },
  ],
};

/** A socket that records each request and answers with `reply`. */
function fakeSocket(reply = (message) => ({ type: "doc.upserted", doc: { id: message.id } })) {
  const sent = [];
  return { sent, request: async (message) => (sent.push(message), reply(message)) };
}

/** A dialog over `access`, with what it sent and notified. */
async function dialogOver(access = ACCESS, socket = fakeSocket()) {
  const notices = [];
  const dialog = new DocAccessDialog({
    root: new Element("div"),
    docs: { access: async () => structuredClone(access) },
    request: socket.request,
    notify: (message) => notices.push(message),
  });
  await dialog.open(DOC, "Mara");
  return { dialog, socket, notices };
}

test("accessChange names only what changed, and a player back on the default gets 0", () => {
  const same = { owner: null, defaultAccess: 1, users: new Map([[2, null], [3, 2]]) };
  assert.equal(accessChange(ACCESS, same), null);
  assert.deepEqual(accessChange(ACCESS, { ...same, owner: 2 }), { type: "doc.access", id: DOC, owner: 2 });
  assert.deepEqual(accessChange(ACCESS, { ...same, defaultAccess: 0 }), { type: "doc.access", id: DOC, default_access: 0 });
  assert.deepEqual(
    accessChange(ACCESS, { ...same, users: new Map([[2, 3], [3, null]]) }),
    { type: "doc.access", id: DOC, users: { 2: 3, 3: 0 } },
  );
});

test("the dialog shows the owner, the default and the players, the GM not among them", async () => {
  const { dialog } = await dialogOver();
  assert.equal(dialog.isOpen, true);
  assert.equal(dialog.title.textContent, "Access to Mara");
  assert.equal(dialog.fields.owner.value, "");
  assert.deepEqual(dialog.fields.owner.options.map((option) => option.textContent), ["Nobody", "Gwen", "Pia", "Ole"]);
  assert.deepEqual(dialog.fields.defaultAccess.options.map((option) => option.textContent), ["No access", "Limited", "Observer", "Owner"]);
  assert.equal(dialog.fields.defaultAccess.value, "1");
  assert.deepEqual(dialog.fields.users.map((choice) => [choice.dataset.userId, choice.value]), [["2", ""], ["3", "2"]]);
});

test("a change reaches the server as one doc.access, and the dialog closes on the echo", async () => {
  const { dialog, socket } = await dialogOver();
  dialog.fields.owner.value = "2";
  dialog.fields.defaultAccess.value = "0";
  dialog.fields.users[0].value = "3";
  dialog.fields.users[1].value = "";
  await dialog.save();
  assert.deepEqual(socket.sent, [{ type: "doc.access", id: DOC, owner: 2, default_access: 0, users: { 2: 3, 3: 0 } }]);
  assert.equal(dialog.isOpen, false);
});

test("nothing changed: nothing sent; a refusal keeps the dialog open and is shown", async () => {
  const quiet = await dialogOver();
  await quiet.dialog.save();
  assert.deepEqual(quiet.socket.sent, []);
  assert.equal(quiet.dialog.isOpen, false);

  const refused = await dialogOver(ACCESS, fakeSocket(() => ({ type: "error", code: "role.denied", message: "Only the GM" })));
  refused.dialog.fields.defaultAccess.value = "2";
  await refused.dialog.save();
  assert.equal(refused.socket.sent.length, 1);
  assert.equal(refused.dialog.isOpen, true);
  assert.deepEqual(refused.notices, ["Only the GM"]);
});

/** A table of this role and capabilities with a docs token and a host token. */
function tableFor({ gm = true, docs = true } = {}) {
  const capabilities = docs ? ["core", "players", "docs"] : ["core", "players"];
  const store = fakeStore({
    me: { user_id: gm ? 1 : 2, is_gm: gm },
    table: { id: 1 },
    capabilities,
    objects: [
      { id: "doc", kind: "token", layer: "tokens", x: 0, y: 0, w: 1, h: 1, rotation: 0, z: 1, hidden: false, locked: false, data: { name: "Mara", controlled_by: [], source: { provider: "docs", kind: "actor", id: DOC } } },
      { id: "pc", kind: "token", layer: "tokens", x: 0, y: 0, w: 1, h: 1, rotation: 0, z: 2, hidden: false, locked: false, data: { name: "Aldric", controlled_by: [], source: { provider: "phasesix", kind: "character", id: 5 } } },
    ],
  });
  const host = fakeHost({ role: gm ? "gm" : "player", userId: gm ? 1 : 2, capabilities, host: docs ? { docs: { accessUrl: "/api/v2/tables/1/docs/{id}/access/" } } : {} });
  const opened = [];
  const table = fakeTable({ store, host, combat: { combatant: () => null }, sync: { request: async () => ({}), send: () => true, on: () => () => {} } });
  table.openDocAccess = async (id, name) => opened.push([id, name]);
  return { table, opened };
}

/** The labels of an object's menu. */
const menuOf = (table, id) => table.tableMenu.menuAt(table.store.objects.get(id), 0, 0)?.items.map((item) => item.label) ?? [];

test("the token menu offers Access to the GM, on docs tables and docs tokens only", async () => {
  const { table, opened } = tableFor();
  assert.equal(table.mayDocAccess(), true);
  assert.ok(menuOf(table, "doc").includes("Access"));
  assert.ok(!menuOf(table, "pc").includes("Access"));
  table.tableMenu.menuAt(table.store.objects.get("doc"), 0, 0).items.find((item) => item.label === "Access").action();
  assert.deepEqual(opened, [[DOC, "Mara"]]);

  for (const other of [tableFor({ gm: false }), tableFor({ docs: false })]) {
    assert.equal(other.table.mayDocAccess(), false);
    assert.ok(!menuOf(other.table, "doc").includes("Access"));
  }
});
