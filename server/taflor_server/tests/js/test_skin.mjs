// The table's skin (skin.js, SPEC §7.6, parity C2): the page's `host.theme.skin` restyles the table
// once its plugin registers it, and goes when the plugin stops. An unknown id keeps the core's look.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import test from "node:test";

await import("./dom.mjs");
const { mountPlugin, readManifest } = await import("../../../../testkit/index.js");
const { Table } = await import("../../static/table/js/Table.js");
const { ImageObject } = await import("../../static/table/js/objects/ImageObject.js");
const { Registries } = await import("../../static/table/js/plugins/registry.js");
const { TableSkin } = await import("../../static/table/js/skin.js");
const { offlineClientHost } = await import("../../static/table/js/clientHost.js");

const HARBOUR = fileURLToPath(new URL("../../../../docs/examples/plugins/harbour-skin/", import.meta.url));

/** A page: its head and the table's root, with inline custom properties as the browser keeps them. */
function page() {
  const head = { links: /** @type {any[]} */ ([]), append(/** @type {any} */ link) { this.links.push(link); link.parent = this; } };
  const document = {
    head,
    createElement: (/** @type {string} */ tag) => ({
      tag,
      dataset: /** @type {Record<string, string>} */ ({}),
      remove() { head.links.splice(head.links.indexOf(this), 1); },
    }),
  };
  const properties = new Map();
  const root = {
    ownerDocument: document,
    dataset: /** @type {Record<string, string>} */ ({}),
    style: {
      setProperty: (/** @type {string} */ name, /** @type {string} */ value) => properties.set(name, value),
      removeProperty: (/** @type {string} */ name) => properties.delete(name),
    },
  };
  return { root, head, properties };
}

const TOKENS = { "--table-accent": "#2f8f9d", "--table-panel-rgb": "16, 32, 40" };

function warnings() {
  const lines = /** @type {string[]} */ ([]);
  return { lines, console: { warn: (/** @type {string} */ line) => lines.push(line) } };
}

test("a registered skin applies its tokens, stylesheet and data-skin; its removal takes them off", () => {
  const skins = new Registries().registry("skins");
  const { root, head, properties } = page();
  const off = skins.register("harbour-skin:harbour", { label: "skin.harbour", stylesheet: "/static/table/plugins/harbour-skin/harbour.css?v=1", tokens: TOKENS }, "harbour-skin");
  const out = warnings();
  const skin = new TableSkin(/** @type {any} */ (root), skins, "harbour-skin:harbour", out);
  assert.deepEqual(Object.fromEntries(properties), TOKENS);
  assert.equal(root.dataset.skin, "harbour-skin--harbour");
  assert.deepEqual(head.links.map((link) => [link.rel, link.href, link.dataset.skin]), [["stylesheet", "/static/table/plugins/harbour-skin/harbour.css?v=1", "harbour-skin--harbour"]]);
  skin.settle();
  assert.deepEqual(out.lines, []);
  // The plugin stops: the core's look is back.
  off();
  assert.equal(properties.size, 0);
  assert.equal(root.dataset.skin, undefined);
  assert.deepEqual(head.links, []);
  // It starts again: the skin is back.
  skins.register("harbour-skin:harbour", { label: "skin.harbour", tokens: TOKENS }, "harbour-skin");
  assert.deepEqual(Object.fromEntries(properties), TOKENS);
  assert.deepEqual(head.links, [], "this def has no stylesheet");
  skin.destroy();
  assert.equal(properties.size, 0);
  assert.equal(root.dataset.skin, undefined);
});

test("the bar of a sandbox or a preview takes the skin's tokens, and the stylesheet stays the table's", () => {
  const skins = new Registries().registry("skins");
  const table = page();
  const bar = page();
  skins.register("harbour-skin:harbour", { label: "skin.harbour", stylesheet: "/static/harbour.css", tokens: TOKENS }, "harbour-skin");
  new TableSkin(/** @type {any} */ (table.root), skins, "harbour-skin:harbour");
  const skin = new TableSkin(/** @type {any} */ (bar.root), skins, "harbour-skin:harbour", { stylesheet: false });
  assert.deepEqual(Object.fromEntries(bar.properties), TOKENS);
  assert.equal(bar.root.dataset.skin, "harbour-skin--harbour");
  assert.deepEqual(bar.head.links, []);
  assert.equal(table.head.links.length, 1);
  skin.destroy();
  assert.equal(bar.properties.size, 0);
});

test("the bars' colours are the skin's tokens first (sandbox.css, preview.css)", () => {
  // Each Bootstrap variable of a colour sits inside a `--table-*` token's fallback.
  for (const name of ["sandbox.css", "preview.css"]) {
    const css = readFileSync(new URL(`../../static/table/css/${name}`, import.meta.url), "utf8");
    const bare = [...css.matchAll(/(.{0,40})var\((--bs-[a-z-]+)/g)].filter(([, before, variable]) => !/var\(--table-[a-z-]+, $/.test(before) && variable !== "--bs-body-font-family");
    assert.deepEqual(bare.map(([match]) => match.trim()), [], name);
    assert.ok(css.includes("var(--table-accent"), name);
    // `--table-accent-text` is text in the accent's colour: on an accent background it would be
    // accent on accent.
    assert.ok(!css.includes("--table-accent-text"), name);
  }
  // Text on the accent (the current view, the call to action) is the panel's colour, as the table's.
  const sandbox = readFileSync(new URL("../../static/table/css/sandbox.css", import.meta.url), "utf8");
  for (const selector of ['.sandbox-bar__views a[aria-current="page"]', ".sandbox-bar .sandbox-bar__cta"]) {
    const rule = sandbox.slice(sandbox.indexOf(`${selector} {`)).split("}")[0];
    assert.match(rule, /background: var\(--table-accent,/, selector);
    assert.match(rule, /\n  color: rgb\(var\(--table-panel-rgb, var\(--bs-body-bg-rgb, 22, 26, 34\)\)\);/, selector);
  }
});

test("a skin that registers after the table was made applies then; other skins change nothing", () => {
  const skins = new Registries().registry("skins");
  const { root, properties } = page();
  const out = warnings();
  const skin = new TableSkin(/** @type {any} */ (root), skins, "harbour-skin:harbour", out);
  assert.equal(properties.size, 0);
  skins.register("harbour-skin:other", { label: "skin.other", tokens: { "--table-accent": "#000000" } }, "harbour-skin");
  assert.equal(properties.size, 0, "another skin is not the page's");
  skins.register("harbour-skin:harbour", { label: "skin.harbour", tokens: TOKENS }, "harbour-skin");
  assert.equal(properties.get("--table-accent"), "#2f8f9d");
  skin.settle();
  assert.deepEqual(out.lines, []);
});

test("an unknown skin keeps the core's look and is said once, after the plugins started", () => {
  const skins = new Registries().registry("skins");
  const { root, head, properties } = page();
  const out = warnings();
  const skin = new TableSkin(/** @type {any} */ (root), skins, "elsewhere:nothing", out);
  assert.deepEqual(out.lines, [], "the plugins may still register it");
  skin.settle();
  skin.settle();
  assert.deepEqual(out.lines, ["[table] the skin elsewhere:nothing is not registered: the table keeps its own look"]);
  assert.equal(properties.size, 0);
  assert.equal(root.dataset.skin, undefined);
  assert.deepEqual(head.links, []);
});

test("no skin: the core's look, nothing followed, nothing said", () => {
  const skins = new Registries().registry("skins");
  const { root, properties } = page();
  const out = warnings();
  const skin = new TableSkin(/** @type {any} */ (root), skins, "", out);
  skins.register("harbour-skin:harbour", { label: "skin.harbour", tokens: TOKENS }, "harbour-skin");
  skin.settle();
  assert.equal(properties.size, 0);
  assert.deepEqual(out.lines, []);
});

test("the harbour-skin example applies through the loader, its stylesheet as the plugin's asset", async () => {
  const registries = new Registries();
  const mounted = await mountPlugin(readManifest(HARBOUR), { dir: HARBOUR, registries });
  try {
    const { root, head, properties } = page();
    new TableSkin(/** @type {any} */ (root), registries.registry("skins"), "harbour-skin:harbour", warnings());
    assert.equal(properties.get("--table-accent"), "#2f8f9d");
    assert.equal(properties.get("--table-heading-font"), '"IM Fell English", Georgia, serif');
    assert.match(head.links[0].href, /harbour-skin\/harbour\.css\?v=0\.1\.0$/);
    assert.equal(root.dataset.skin, "harbour-skin--harbour");
  } finally {
    await mounted.unmount();
  }
});

test("offlineClientHost takes the page's skin (preview, sandbox)", () => {
  const sync = { me: { user_id: 1, role: "gm" } };
  assert.deepEqual(offlineClientHost(/** @type {any} */ (sync)).theme, { skin: "" });
  assert.deepEqual(offlineClientHost(/** @type {any} */ (sync), { skin: "harbour-skin:harbour" }).theme, { skin: "harbour-skin:harbour" });
});

test("changed runs when the skin comes or goes after the table was made, not for others", () => {
  const skins = new Registries().registry("skins");
  const { root } = page();
  let changes = 0;
  const off = skins.register("harbour-skin:harbour", { label: "skin.harbour", tokens: TOKENS }, "harbour-skin");
  new TableSkin(/** @type {any} */ (root), skins, "harbour-skin:harbour", { ...warnings(), changed: () => (changes += 1) });
  assert.equal(changes, 0, "the table draws with it from the start");
  skins.register("harbour-skin:other", { label: "skin.other" }, "harbour-skin");
  assert.equal(changes, 0);
  off();
  assert.equal(changes, 1);
  skins.register("harbour-skin:harbour", { label: "skin.harbour", tokens: TOKENS }, "harbour-skin");
  assert.equal(changes, 2);
});

test("a skin change draws every map's fog again, with the colours it paints with now", () => {
  /** @type {string[]} */
  const calls = [];
  const map = Object.assign(Object.create(ImageObject.prototype), {
    _fog: { invalidate: () => calls.push("invalidate") },
    renderFog: () => calls.push("render"),
  });
  const bare = Object.assign(Object.create(ImageObject.prototype), { _fog: null, renderFog: () => calls.push("bare") });
  const note = { redrawFog: () => calls.push("note") };
  const table = Object.assign(Object.create(Table.prototype), { store: { all: () => [map, bare, note] } });
  table._refreshFog();
  assert.deepEqual(calls, ["invalidate", "render"], "only maps with a fog layer, and nothing else");
});
