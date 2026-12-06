// The "Add" menu's labels (S4-F5): with every bundled plugin started on the table and every kind's
// `attach` run, as on the page, no entry the GM or a player sees reads like a raw label key. A
// plugin's entry carries its label as text (`ui.addMenu.contribute` translates it, and a kind's
// `attach` passes `t(key)`); the core's entries are keys the menu translates.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { mountPlugin, readManifest } = await import("../../../../testkit/index.js");
const { AddMenu } = await import("../../static/table/js/AddMenu.js");
const { OFFLINE_PLUGIN_IDS } = await import("../../static/table/js/plugins/offline.js");
const { registries } = await import("../../static/table/js/plugins/registry.js");

const PLUGINS = new URL("../../plugins/", import.meta.url);

/** A label key as the catalogues spell them: dotted words, no spaces ("add.dice", "gminfo.add"). */
const RAW_KEY = /^[A-Za-z][\w-]*(\.[\w-]+)+$/;

/** The labels of the menu's entries, as shown. */
function labels(menu) {
  const walk = (element) => element.children.flatMap((child) => {
    if (child.tagName === "BUTTON") return [{ id: child.dataset.entry, text: child.children.map((part) => part.textContent).join("").trim() }];
    return walk(child);
  });
  return walk(menu.element);
}

test("no Add menu entry, the GM's or a player's, shows a raw label key", async () => {
  const table = fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 } }), uploader: { enabled: () => true } });
  const menu = new AddMenu(new Element("div"), new Element("button"), [], { onFiles() {} });
  table.addMenu = menu;
  table._mountCore();
  // Every bundled plugin the offline pages start, with the table's mount points and tools.
  const mounted = [];
  for (const id of OFFLINE_PLUGIN_IDS) {
    const dir = new URL(`${id}/`, PLUGINS).pathname;
    mounted.push(await mountPlugin(readManifest(dir), { dir, bundled: true, registries, mounts: table.mounts, tools: table.tools }));
  }
  const failed = [];
  const error = console.error;
  console.error = (...args) => failed.push(args.map(String).join(" "));
  try {
    table._attachKinds();
  } finally {
    console.error = error;
  }
  try {
    assert.deepEqual(failed, [], "every kind attaches");
    const seen = new Set();
    const check = (who) => {
      const shown = labels(menu);
      assert.ok(shown.length > 0, `${who} sees entries`);
      for (const { id, text } of shown) {
        seen.add(id);
        assert.ok(text && !RAW_KEY.test(text), `${who}: the entry ${id} shows ${JSON.stringify(text)}`);
      }
    };
    check("the GM");
    // A player whom the GM lets create everything sees the plugins' entries for players too.
    const everything = Object.fromEntries(["note", "paths:path", "dice:die", "measure:measure", "markers:marker"].map((kind) => [kind, { create: true, style: true, text: true }]));
    table.access.update({ me: { user_id: 2, is_gm: false }, permissions: everything });
    table.mounts.applyAccess(table.access);
    check("a player");
    // The plugins' entries are among them.
    for (const id of ["dice:dice", "gminfo:gminfo", "paths:path", "measure:measure", "markers:marker"]) assert.ok(seen.has(id), `${id} is in the menu`);
  } finally {
    table._detachKinds?.();
    for (const one of mounted.reverse()) await one.unmount();
  }
});
