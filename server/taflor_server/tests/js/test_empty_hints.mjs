// Hints in empty pickers (since 1.1.0, `host.hints`, TableHost.empty_hints): read leniently from
// the page config, shown with links that open in a new tab when the token picker, a library or
// the prop picker lists nothing without a search, and the core's neutral text without one.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.HTMLElement ??= Element;
globalThis.ResizeObserver ??= /** @type {any} */ (class { observe() {} });
const { emptyHint, noHints, readHints } = await import("../../static/table/js/hints.js");
const { readClientHost } = await import("../../static/table/js/clientHost.js");
const { TokenPicker } = await import("../../static/table/js/TokenPicker.js");
const { LibraryPicker } = await import("../../static/table/js/LibraryPicker.js");
const { PropPicker } = await import("../../static/table/js/PropPicker.js");

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const CHARACTERS = { url: "/g/harbour/characters/", label: "Characters" };
const HINTS = readHints({
  tokens: { text: "Tokens come from the characters.", links: [CHARACTERS] },
  tokenKinds: { character: { text: "Create characters first.", links: [CHARACTERS] } },
  library: { text: "Any library is empty." },
  libraries: { npcs: { text: "Create NPCs first.", links: [CHARACTERS] } },
  props: { text: "Ask the administrator." },
});

/** The hint's text and its links as [label, href, target, rel]. */
function shown(root) {
  const box = root.querySelector(".table-empty-hint");
  assert.ok(box, "a hint is shown");
  return {
    text: box.querySelector(".table-empty-hint__text").textContent,
    links: box.querySelectorAll("a").map((a) => [a.textContent, a.href, a.target, a.rel]),
  };
}

test("hints are read leniently: no text, no hint; a link without a label or a safe URL is left out", () => {
  const hints = readHints({
    tokens: { text: " ", links: [CHARACTERS] },
    tokenKinds: { character: { text: "Kind", links: [{ url: "javascript:alert(1)", label: "x" }, { url: "/a/", label: "" }, CHARACTERS] }, "": { text: "no id" }, npc: "text" },
    libraries: [{ text: "a list" }],
    props: { text: "Props", links: "none" },
  });
  assert.equal(hints.tokens, null);
  assert.deepEqual([...hints.tokenKinds], [["character", { text: "Kind", links: [{ url: "http://localhost/g/harbour/characters/", label: "Characters" }] }]]);
  assert.equal(hints.libraries.size, 0);
  assert.deepEqual(hints.props, { text: "Props", links: [] });
  assert.deepEqual(readHints(undefined), noHints());
});

test("the client host carries the page's hints, and none without", () => {
  const config = (host) => ({ table_id: 1, ws_url: "ws://x/", csrf_token: "t", identity: { me: { userId: 1, role: "gm", name: "GM" } }, host });
  assert.equal(readClientHost(config({})).hints, undefined);
  assert.equal(readClientHost(config({ hints: { props: { text: "Ask." } } })).hints?.props?.text, "Ask.");
});

test("a hint's links open in a new tab and say so; without a hint the core's text shows", () => {
  const box = emptyHint(HINTS.tokens, "fallback");
  assert.deepEqual(shown(wrap(box)), {
    text: "Tokens come from the characters.",
    links: [["Characters", "http://localhost/g/harbour/characters/", "_blank", "noopener noreferrer"]],
  });
  assert.equal(box.querySelector("a").getAttribute("aria-label"), "Characters (opens in a new tab)");
  const plain = emptyHint(null, "Nothing here yet.");
  assert.equal(plain.textContent, "Nothing here yet.");
  assert.equal(plain.querySelector("a"), null);
});

/** `node` in a fresh parent, so `shown` finds it by its class. */
function wrap(node) {
  const parent = new Element("div");
  parent.append(node);
  return parent;
}

/** A token picker whose provider lists `kinds` and no sources. */
function tokenPicker(hints, kinds = []) {
  const tokens = { list: async () => ({ kinds, sources: [] }), portrait: async () => null };
  const camera = { center: () => ({ x: 0, y: 0 }), screenToWorld: () => ({ x: 0, y: 0 }) };
  return new TokenPicker({ root: new Element("div"), viewport: new Element("div"), camera, sync: { create() {} }, tokens, onError: assert.fail, hints });
}

test("the empty token picker shows the host's hint for all kinds, for the chosen kind, or the core's text", async () => {
  const kinds = [
    { provider: "characters", kind: "character", label: "Characters", group: "", filters: [{ id: "played_by", label: "Played by", choices: [["gm", "GM"]] }] },
    { provider: "docs", kind: "monster", label: "Monster", group: "", filters: [] },
  ];
  const picker = tokenPicker(HINTS, kinds);
  await picker.load();
  assert.equal(shown(picker.list).text, "Tokens come from the characters.");
  picker.kind = "character";
  await picker.load();
  assert.deepEqual(shown(picker.list).links.map(([label]) => label), ["Characters"]);
  assert.equal(shown(picker.list).text, "Create characters first.");
  picker.kind = "monster";
  await picker.load();
  assert.equal(shown(picker.list).text, "There is nothing to place as a token yet.");
  // A search or a filter that finds nothing says so, without a hint.
  picker.kind = "character";
  picker.filters = { played_by: "gm" };
  await picker.load();
  assert.equal(picker.list.textContent, "No matching characters");
  picker.filters = {};
  picker.search.value = "zz";
  await picker.load();
  assert.equal(picker.list.textContent, "No matching characters");

  const neutral = tokenPicker(undefined);
  await neutral.load();
  assert.equal(shown(neutral.list).text, "There is nothing to place as a token yet.");
  assert.deepEqual(shown(neutral.list).links, []);
});

/** A library picker over `libraries` that are all empty. */
function libraryPicker(hints, libraries) {
  const library = { providers: libraries, browse: async () => [], add: async () => [] };
  return new LibraryPicker({ root: new Element("div"), library, onAdded() {}, onError: assert.fail, hints });
}

test("an empty library shows its own hint, else the hint of any library, else the core's text", async () => {
  const picker = libraryPicker(HINTS, [{ id: "npcs", label: "NPCs", keep: [] }, { id: "world", label: "World", keep: [] }]);
  picker.open({ x: 0, y: 0 });
  await flush();
  assert.equal(shown(picker.list).text, "Create NPCs first.");
  picker.select("world");
  await flush();
  assert.equal(shown(picker.list).text, "Any library is empty.");
  picker.close();

  const neutral = libraryPicker(undefined, [{ id: "npcs", label: "NPCs", keep: [] }]);
  neutral.open({ x: 0, y: 0 });
  await flush();
  assert.equal(shown(neutral.list).text, "There is nothing to add here yet.");
});

test("the empty prop picker shows the host's hint, else the core's text", async () => {
  const picker = (hints) =>
    new PropPicker({
      root: new Element("div"),
      viewport: new Element("div"),
      camera: /** @type {any} */ ({}),
      sync: /** @type {any} */ ({}),
      layer: /** @type {any} */ ({}),
      props: { list: async () => [] },
      onError: assert.fail,
      hints,
    });
  const hinted = picker(HINTS);
  await hinted.load();
  assert.equal(shown(hinted.grid).text, "Ask the administrator.");
  const neutral = picker(undefined);
  await neutral.load();
  assert.equal(shown(neutral.grid).text, "No objects for this world yet");
});
