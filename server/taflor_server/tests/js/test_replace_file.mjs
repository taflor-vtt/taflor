// The GM's "Replace file…" of an image or map: the menu entry, and the dialog that sends the new
// file (ReplaceDialog.js). The server's part is in test_replace_file.py.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.HTMLElement ??= Element;
globalThis.window.requestAnimationFrame ??= () => 0;
globalThis.window.cancelAnimationFrame ??= () => {};
URL.createObjectURL = (blob) => `blob:${blob.name}`;
URL.revokeObjectURL = () => {};

const { fakeHost, fakeStore, fakeTable } = await import("./fakes.mjs");
const { ReplaceDialog, sameRatio } = await import("../../static/table/js/ReplaceDialog.js");

const LABEL = "Replace file…";
const FILES = { uploadUrl: "/u/", clothUrl: "/c/", replaceUrl: "/o/{id}/file/", maxUploadMb: 50 };
const file = (name = "new.png", type = "image/png") => ({ name, type, size: 10 });
const tick = () => new Promise((resolve) => setTimeout(resolve));

function row(id, kind, extra = {}) {
  return {
    id, kind,
    data: { id, kind, x: 0, y: 0, width: 100, height: 80, rotation: 0, layer: "objects", name: "Vale", hidden: false, locked: false, controlled_by: [], z: 1, url: "/media/old.png", data: {}, ...extra },
  };
}

function tableFor({ gm = true, files = FILES } = {}) {
  const store = fakeStore({
    me: { user_id: 1, is_gm: gm }, table: { id: 1 }, capabilities: ["core", "players"],
    objects: [row("image", "image"), row("map", "map", { layer: "map" }), row("blank", "image", { url: null }), row("note", "note", { url: null })],
  });
  const table = fakeTable({ store, host: fakeHost({ role: gm ? "gm" : "player", host: { files } }) });
  table._attachKinds();
  return table;
}

const items = (table, id) => (table.tableMenu.menuAt(table.store.get(id), 0, 0)?.items ?? []).filter((item) => item.label === LABEL);

function dialog({ after = { width: 200, height: 200 }, sizeProblem = () => null } = {}) {
  return new ReplaceDialog({
    root: new Element("div"),
    sizeProblem,
    sizes: { url: async () => ({ width: 100, height: 100 }), file: async () => after },
  });
}

test("the GM's menu of one image or map offers it, where the host takes it", () => {
  const table = tableFor();
  assert.deepEqual(["image", "map", "blank", "note"].map((id) => items(table, id).length), [1, 1, 0, 0]);
  // Its own group without a library that keeps it, else next to "Keep as …".
  assert.equal(items(table, "image")[0].separator, true);
  table.keepActions = () => [{ label: "Keep as Handout", run() {} }];
  assert.equal(items(table, "image")[0].separator, false);
  table.selection.set(["image", "map"]);
  assert.equal(items(table, "image").length, 0);
  assert.equal(items(tableFor({ gm: false }), "image").length, 0);
  const { replaceUrl: _missing, ...without } = FILES;
  assert.equal(items(tableFor({ files: without }), "image").length, 0);
});

test("the table sends the file, takes the answer and says so", async () => {
  const table = tableFor();
  const sent = [];
  const upserted = [];
  const said = [];
  table.host.files.replace = async (id, picked) => (sent.push([id, picked.name]), { id, url: "/media/new.png" });
  table.store.upsert = (object) => upserted.push(object.url);
  table.hud.notify = (text) => said.push(text);
  table.replaceDialog = dialog();
  items(table, "map")[0].action();
  assert.equal(table._modalOpen(), true);
  table.replaceDialog.pick(file());
  await table.replaceDialog.submit();
  await tick();
  assert.deepEqual([sent, upserted, said], [[["map", "new.png"]], ["/media/new.png"], ["The file has been replaced."]]);
  assert.equal(table._modalOpen(), false);
});

test("another aspect ratio warns, about grid and fog on a map only", async () => {
  for (const [map, after, warning] of [
    [true, { width: 200, height: 200 }, /^$/],
    [true, { width: 200, height: 300 }, /grid and the fog.*hidden from players/],
    [false, { width: 200, height: 300 }, /height changes\.$/],
  ]) {
    const instance = dialog({ after: /** @type {any} */ (after) });
    instance.open({ name: "", url: "/old.png", map }, async () => {});
    assert.equal(instance.okButton.disabled, true);
    await instance.pick(file());
    assert.match(instance.warning.textContent, warning);
    assert.equal(instance.hint.hidden, Boolean(instance.warning.textContent));
    assert.equal(instance.okButton.disabled, false);
    instance.cancel();
  }
  assert.equal(sameRatio({ width: 100, height: 67 }, { width: 300, height: 200 }), true);
  assert.equal(sameRatio({ width: 1000, height: 1000 }, { width: 1000, height: 1010 }), false);
});

test("a wrong or too large file is refused before it is sent", async () => {
  const instance = dialog({ sizeProblem: (picked) => (picked.name === "big.png" ? "too large" : null) });
  let sent = 0;
  const done = instance.open({ name: "", url: "/old.png", map: false }, async () => { sent += 1; });
  for (const [picked, text] of [[file("a.mp3", "audio/mpeg"), "Choose a picture."], [file("big.png"), "too large"]]) {
    await instance.pick(file());
    await instance.pick(picked);
    assert.equal(instance.error.textContent, text);
    assert.equal(instance.okButton.disabled, true);
    await instance.submit();
  }
  instance.cancel();
  assert.deepEqual([await done, sent, instance.isOpen], [false, 0, false]);
});

test("a refusal keeps the dialog open with the reason; it stays open while the file is on its way", async () => {
  const instance = dialog();
  let answer = () => {};
  const done = instance.open({ name: "", url: "/old.png", map: false }, () => new Promise((resolve, reject) => { answer = (error) => (error ? reject(error) : resolve(null)); }));
  await instance.pick(file());
  let run = instance.submit();
  instance.cancel();
  assert.deepEqual([instance.isOpen, instance.okButton.disabled, instance.acceptsDrop], [true, true, false]);
  answer(new Error("This game is being exported."));
  await run;
  assert.deepEqual([instance.isOpen, instance.error.textContent, instance.okButton.disabled], [true, "This game is being exported.", false]);
  run = instance.submit();
  answer(null);
  await run;
  assert.equal(await done, true);
});

test("a pasted picture goes to the open dialog, not to an upload", async () => {
  const instance = dialog();
  instance.open({ name: "", url: "/old.png", map: false }, async () => {});
  const stopped = [];
  instance._onPaste(/** @type {any} */ ({ clipboardData: { files: [file("pasted.png")] }, preventDefault: () => stopped.push("default"), stopImmediatePropagation: () => stopped.push("others") }));
  assert.deepEqual([instance.file?.name, stopped], ["pasted.png", ["default", "others"]]);
  instance.cancel();
});
