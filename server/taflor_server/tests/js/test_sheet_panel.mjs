// The character panel with the sheet protocol (SPEC §7.14): which sheet a source opens, PhaseSix's
// panels without `host.sheets.v1` exactly as before, and with it the v1 sequence of PhaseSix's
// panel_embed.js replayed for a character frame and a foe frame. The page's messages are those
// panel_embed.js sends; the results are compared with its legacy messages.
import assert from "node:assert/strict";
import test from "node:test";

import { Element } from "./dom.mjs";

const TABLE = "https://table.example";
const listeners = new Set();
globalThis.window = /** @type {any} */ ({
  ...globalThis.window,
  location: { origin: TABLE, href: `${TABLE}/table/1/` },
  addEventListener: (type, fn) => type === "message" && listeners.add(fn),
  removeEventListener: (_type, fn) => listeners.delete(fn),
  // Real timers that don't keep the test running (the ready wait is 10 s).
  setTimeout: (fn, ms) => setTimeout(fn, ms).unref(),
  clearTimeout: (id) => clearTimeout(id),
});
globalThis.KeyboardEvent = /** @type {any} */ (class {
  constructor(type, init) {
    Object.assign(this, { type, ...init });
  }
});

const { CharacterPanel, loadSheetModule, sheetTarget } = await import("../../static/table/js/CharacterPanel.js");
const { registries } = await import("../../static/table/js/plugins/registry.js");
const { manifestSheets } = await import("../../static/table/js/plugins/loader.js");

const PHASESIX = {
  has: (kind) => ["character", "foe", "pet", "vehicle"].includes(kind),
  page: (kind, id) => `/table/panels/${kind}/${id}/`,
  origins: [],
  kinds: [],
};
const ref = (kind, id, provider = "phasesix") => ({ provider, kind, id });
/** panel_embed.js's legacy portrait: the button's data-portrait-image as it is (relative), and its modal. */
const LEGACY_PORTRAIT = {
  type: "table-panel-portrait",
  characterId: 5,
  name: "Aldric",
  imageUrl: "/media/cache/a1/b2/aldric.webp",
  modal: { modalUrl: "/characters/5/portrait/", modalTitle: "Aldric", modalSizeClass: "modal-lg" },
};
/** Its v1 `portrait` resolves that URL against the frame's page, on the table's origin. */
const V1_IMAGE = `${TABLE}${LEGACY_PORTRAIT.imageUrl}`;

/** A panel with PhaseSix's sheets, its frames' windows and what reached the table. */
function panelFor({ v1 = false, sheets = { ...PHASESIX, v1 }, tokens = {}, mayAccess = false, sync = null } = {}) {
  const root = new Element("div");
  globalThis.document.body.append(root);
  const seen = { notices: [], portraits: [], keys: [], access: [] };
  const panel = new CharacterPanel({
    root,
    sheets,
    onPortrait: (id, portrait, source) => seen.portraits.push([String(id), portrait, source ?? null]),
    onNotice: (message) => seen.notices.push(message),
    protocol: {
      sync,
      capabilities: () => new Set(["dice"]),
      context: () => ({ lang: "de", theme: { skin: "", tokens: {} } }),
      tokenData: (id) => tokens[id] ?? null,
      mayAccess: () => mayAccess,
      onAccess: (source, name) => seen.access.push([source, name]),
    },
  });
  return { panel, root, seen };
}

/**
 * Load the frame the panel just started: it gets a window that records what the table posts,
 * then its load event. Returns that window, whose `send` posts as the page.
 */
async function loadFrame(panel) {
  const frame = panel._pending;
  const posted = [];
  const page = {
    postMessage: (message, targetOrigin) => posted.push({ message, targetOrigin }),
  };
  frame.contentWindow = page;
  frame.dispatchEvent = (event) => seen(frame).push(event);
  for (const listener of frame.listeners.load) listener();
  await loadSheetModule();
  await settle();
  const send = (data) => {
    for (const listener of [...listeners]) listener({ source: page, origin: TABLE, data });
  };
  return { frame, posted, send, page };
}

const events = new WeakMap();
const seen = (frame) => {
  if (!events.has(frame)) events.set(frame, []);
  return events.get(frame);
};
const settle = () => new Promise((resolve) => setTimeout(resolve, 10));
const v1 = (type, payload = {}) => ({ proto: "taflor-sheet", v: 1, type, ...payload });

test("without host.sheets.v1: the four keys, characters by the source, foes, pets and vehicles by the token", () => {
  const sheets = { ...PHASESIX, v1: false };
  const character = sheetTarget(ref("character", "5"), "t1", sheets);
  assert.deepEqual([character.key, character.url, character.token, character.alias, character.v1], ["character:5", "/table/panels/character/5/", null, "character", false]);
  assert.equal(sheetTarget(ref("npc", "6"), "t2", sheets).key, "character:6");
  for (const [kind, alias] of [["foe", "foe"], ["plot_foe", "foe"], ["world_foe", "foe"], ["pet", "pet"], ["vehicle", "vehicle"]]) {
    const target = sheetTarget(ref(kind, "9"), "t3", sheets);
    assert.deepEqual([target.key, target.url, target.token, target.sandboxed], [`${alias}:t3`, `/table/panels/${alias}/t3/`, "t3", false]);
  }
  // A foe without its token has no panel; a kind the host doesn't name, none either.
  assert.equal(sheetTarget(ref("foe", "9"), null, sheets), null);
  assert.equal(sheetTarget(ref("journal", "1"), "t4", sheets), null);
});

test("PhaseSix without the flag: no hello, the legacy messages both ways, nothing of the protocol loaded for it", async () => {
  const { panel, seen: got } = panelFor({ v1: false });
  panel.open("5", "Aldric", ref("character", "5"));
  const { frame, posted, send } = await loadFrame(panel);
  assert.deepEqual(posted, []);
  assert.equal(panel._frames.size, 0);
  send({ type: "table-panel-key", key: "Escape" });
  send({ type: "table-panel-notice", message: "No stamina" });
  send(LEGACY_PORTRAIT);
  assert.equal(seen(frame).length, 1);
  assert.deepEqual(got.notices, ["No stamina"]);
  // The legacy URL as the page sends it, relative.
  assert.deepEqual(got.portraits, [["5", { name: "Aldric", image_url: LEGACY_PORTRAIT.imageUrl }, null]]);
  panel.refreshPage("character:5");
  assert.deepEqual(posted, [{ message: { type: "table-panel-refresh" }, targetOrigin: TABLE }]);
  // v1 messages from a host frame without the flag are nobody's.
  send(v1("notice", { message: "v1" }));
  assert.deepEqual(got.notices, ["No stamina"]);
});

test("with the flag, PhaseSix's v1 sequence for a character frame has the legacy sequence's results", async () => {
  const character = ref("character", "5");
  const legacy = panelFor({ v1: false });
  legacy.panel.open("5", "Aldric", character);
  const old = await loadFrame(legacy.panel);
  old.send({ type: "table-panel-key", key: "Escape" });
  old.send({ type: "table-panel-notice", message: "No stamina" });
  old.send(LEGACY_PORTRAIT);

  const { panel, seen: got } = panelFor({ v1: true });
  panel.open("5", "Aldric", character);
  const { frame, posted, send } = await loadFrame(panel);
  // hello, to the frame's own origin, with the character's source and no token.
  assert.equal(posted.length, 1);
  assert.equal(posted[0].targetOrigin, TABLE);
  assert.deepEqual(posted[0].message, v1("hello", { versions: [1], origin: TABLE, lang: "de", theme: { skin: "", tokens: {} }, ref: character }));
  // panel_embed.js: ready with refresh, then Escape, a notice and the portrait with actorRef.
  send(v1("ready", { caps: ["refresh"] }));
  send(v1("key", { key: "Escape" }));
  send(v1("notice", { message: "No stamina" }));
  send(v1("portrait", { actorRef: character, name: "Aldric", imageUrl: V1_IMAGE }));
  assert.equal(seen(frame).length, seen(old.frame).length);
  assert.equal(seen(frame)[0].key, "Escape");
  assert.deepEqual(got.notices, legacy.seen.notices);
  // What reaches onPortrait: the legacy run's URL relative, as panel_embed.js sends it, the v1
  // run's absolute. Both name the same picture on the table's origin.
  assert.deepEqual(legacy.seen.portraits.map(([id, portrait]) => [id, portrait]), [["5", { name: "Aldric", image_url: LEGACY_PORTRAIT.imageUrl }]]);
  assert.deepEqual(got.portraits.map(([id, portrait]) => [id, portrait]), [["5", { name: "Aldric", image_url: V1_IMAGE }]]);
  assert.equal(new URL(legacy.seen.portraits[0][1].image_url, TABLE).href, got.portraits[0][1].image_url);
  assert.deepEqual(got.portraits[0][2], character);
  // A portrait for another actor is refused.
  send(v1("portrait", { actorRef: ref("character", "6"), name: "Other", imageUrl: "https://table.example/media/b.png" }));
  assert.equal(got.portraits.length, 1);
  // The refresh back is v1 only, never the legacy message as well.
  panel.refreshPage("character:5");
  assert.deepEqual(posted.slice(1).map((entry) => entry.message), [v1("refresh", { reason: "vitals" })]);
});

test("with the flag, a foe frame keyed by its token: one change, one refresh; a change under data.ext, none", async () => {
  const foe = ref("foe", "77");
  const token = { id: "t9", kind: "token", x: 0, y: 0, name: "Grunt", data: { health: { value: 5, max: 5 }, ext: {} } };
  const { panel, seen: got } = panelFor({ v1: true, tokens: { t9: token } });
  panel.openFoe("t9", "Grunt", foe);
  const { posted, send } = await loadFrame(panel);
  assert.deepEqual(posted[0].message.ref, foe);
  assert.equal(posted[0].message.token, "t9");
  send(v1("ready", { caps: ["refresh"] }));
  send(v1("notice", { message: "Hit!" }));
  assert.deepEqual(got.notices, ["Hit!"]);
  const after = { ...token, data: { ...token.data, health: { value: 3, max: 5 } } };
  panel.followToken("t9", after);
  // The vitals path of the same change (Table._followPanelVitals) adds nothing for this page.
  panel.refreshPage("foe:t9");
  await settle();
  assert.deepEqual(posted.slice(1).map((entry) => entry.message.type), ["refresh"]);
  panel.followToken("t9", { ...after, data: { ...after.data, ext: { "x.plugin": 1 } } });
  panel.followToken("t9", { ...after, data: { ...after.data, ext: { "x.plugin": 1 } }, x: 40 });
  await settle();
  assert.deepEqual(posted.slice(1).map((entry) => entry.message.type), ["refresh"]);
  // Any other change of its data is one more, after the 250 ms between two refreshes.
  panel.followToken("t9", { ...after, x: 40, data: { ...after.data, ext: { "x.plugin": 1 }, protection_used: 1 } });
  await new Promise((resolve) => setTimeout(resolve, 300));
  assert.deepEqual(posted.slice(1).map((entry) => entry.message.type), ["refresh", "refresh"]);
});

test("a token without data when its frame was attached: its first data is one refresh", async () => {
  const tokens = {};
  const { panel } = panelFor({ v1: true, tokens });
  panel.openFoe("t9", "Grunt", ref("foe", "77"));
  const { posted, send } = await loadFrame(panel);
  send(v1("ready", { caps: ["refresh"] }));
  panel.followToken("t9", { id: "t9", kind: "token", data: { health: { value: 3, max: 5 } } });
  await settle();
  assert.deepEqual(posted.slice(1).map((entry) => entry.message.type), ["refresh"]);
  panel.followToken("t9", { id: "t9", kind: "token", data: { health: { value: 3, max: 5 } } });
  await new Promise((resolve) => setTimeout(resolve, 300));
  assert.deepEqual(posted.slice(1).map((entry) => entry.message.type), ["refresh"]);
});

test("without the flag a foe's page keeps today's refresh: its health, as the legacy message", async () => {
  const { panel } = panelFor({ v1: false, tokens: { t9: { data: { health: 1 } } } });
  panel.openFoe("t9", "Grunt", ref("foe", "77"));
  const { posted } = await loadFrame(panel);
  panel.followToken("t9", { data: { health: 2 } });
  panel.refreshPage("foe:t9");
  assert.deepEqual(posted.map((entry) => entry.message), [{ type: "table-panel-refresh" }]);
});

test("a docs actor and a host source of the same kind open different sheets", () => {
  const entry = {
    id: "pbta",
    version: "1.0.0",
    frames_url: "/plugin-frames/pbta/1.0.0/",
    manifest: { kind: "system", sheets: [{ kind: "actor", url: "frames/actor.html?ref={ref}" }, { kind: "bad", url: "../escape.html" }] },
  };
  const defs = manifestSheets(entry);
  assert.deepEqual(defs.map((def) => def.kind), ["actor"]);
  const off = registries.registry("sheetKinds").register("pbta:actor", defs[0], "pbta");
  try {
    const sheets = { ...PHASESIX, kinds: [{ provider: "phasesix", kind: "actor", url: "/table/actor/{id}/", by: "source" }] };
    const docs = sheetTarget(ref("actor", "6f1c0e5a-1111-4222-8333-944455556666", "docs"), "t1", sheets);
    const host = sheetTarget(ref("actor", "12"), "t2", sheets);
    assert.equal(docs.url, `/plugin-frames/pbta/1.0.0/frames/actor.html?ref=${encodeURIComponent(JSON.stringify(ref("actor", "6f1c0e5a-1111-4222-8333-944455556666", "docs")))}`);
    assert.deepEqual([docs.sandboxed, docs.v1, docs.plugin, docs.token, docs.alias], [true, true, "pbta", "t1", null]);
    assert.deepEqual([host.url, host.sandboxed, host.token, host.alias], ["/table/actor/12/", false, null, null]);
    assert.notEqual(docs.key, host.key);
    // Without the plugin a docs actor has no sheet: the host's four keys never open documents.
    off();
    assert.equal(sheetTarget(ref("character", "x", "docs"), "t1", sheets), null);
  } finally {
    off();
  }
});

test("a plugin's sheet loads in a sandboxed frame, and its access button shows only where the table offers the dialog", async () => {
  const target = {
    key: "sheet:docs/actor@t1", url: "/plugin-frames/pbta/1.0.0/frames/actor.html", ref: ref("actor", "d1", "docs"),
    token: "t1", alias: null, sandboxed: true, v1: true, origins: [], plugin: "pbta",
  };
  const gm = panelFor({ mayAccess: true });
  gm.panel.openSheet(target, "Mara");
  assert.equal(gm.panel._pending.getAttribute("sandbox"), "allow-scripts allow-forms allow-popups");
  assert.equal(gm.panel.accessButton.hidden, false);
  gm.panel.accessButton.click();
  assert.deepEqual(gm.seen.access, [[target.ref, "Mara"]]);
  // Not for a player, not for a host's sheet.
  const player = panelFor({ mayAccess: false });
  player.panel.openSheet(target, "Mara");
  assert.equal(player.panel.accessButton.hidden, true);
  gm.panel.open("5", "Aldric", ref("character", "5"));
  assert.equal(gm.panel.accessButton.hidden, true);
  assert.equal(gm.panel._pending.getAttribute("sandbox"), null);
});

test("the title follows the name of the token the sheet was opened for, before and after its page loads", async () => {
  const target = {
    key: "sheet:docs/actor@t1", url: "/plugin-frames/pbta/1.0.0/frames/actor.html", ref: ref("actor", "d1", "docs"),
    token: "t1", alias: null, sandboxed: true, v1: true, origins: [], plugin: "pbta",
  };
  const { panel } = panelFor();
  panel.openSheet(target, "Character (new)");
  assert.equal(panel.title.textContent, "Character (new)");
  // The document is renamed while its page loads: the title says so at once and keeps it.
  panel.followToken("t1", { id: "t1", kind: "token", name: "Dremmer", data: {} });
  assert.equal(panel.title.textContent, "Dremmer");
  await loadFrame(panel);
  assert.equal(panel.title.textContent, "Dremmer");
  // And again once it is shown, with the frame's accessible title.
  panel.followToken("t1", { id: "t1", kind: "token", name: "Wren", data: {} });
  assert.equal(panel.title.textContent, "Wren");
  assert.equal(panel.element.getAttribute("aria-label"), "Wren");
  assert.match(panel.frame.title, /Wren/);
  // Another token's name, or none, leaves it alone.
  panel.followToken("t2", { id: "t2", kind: "token", name: "Rook", data: {} });
  panel.followToken("t1", { id: "t1", kind: "token", data: {} });
  assert.equal(panel.title.textContent, "Wren");
});

/** A socket that only brings messages, and a sheet opened by its document as the table opens it. */
function openedByDocument(name, id = "d1") {
  const handlers = new Set();
  const sync = { request: async () => ({ type: "error", code: "internal.error" }), send: () => true, on: (_event, fn) => (handlers.add(fn), () => handlers.delete(fn)) };
  const { panel } = panelFor({ sync });
  const open = (title, doc) => panel.openSheet({
    key: `sheet:docs/actor@${doc}`, url: `/plugin-frames/pbta/1.0.0/frames/actor.html?${doc}`, ref: ref("actor", doc, "docs"),
    token: null, alias: null, sandboxed: true, v1: true, origins: [], plugin: "pbta",
  }, title);
  open(name, id);
  return {
    panel,
    open,
    emit: (message) => [...handlers].forEach((fn) => fn(message)),
    title: () => [panel.title.textContent, panel.element.getAttribute("aria-label")],
  };
}

test("the title of a new character follows its document's name, before and after its page loads", async () => {
  const { panel, open, emit, title } = openedByDocument("Character (new)");
  emit({ type: "doc.got", doc: { id: "d1", name: "Character (new)", revision: 1 } });
  emit({ type: "doc.upserted", doc: { id: "d1", name: "Mara", revision: 2 } });
  assert.deepEqual(title(), ["Mara", "Mara"]);
  await loadFrame(panel);
  assert.deepEqual(title(), ["Mara", "Mara"]);
  emit({ type: "doc.upserted", doc: { id: "d1", name: "Mara Voss", revision: 3 } });
  assert.deepEqual(title(), ["Mara Voss", "Mara Voss"]);
  assert.match(panel.frame.title, /Mara Voss/);
  // A late answer, another document and messages without one leave it alone.
  emit({ type: "doc.got", doc: { id: "d1", name: "Mara", revision: 2 } });
  emit({ type: "doc.upserted", doc: { id: "d2", name: "Rook", revision: 9 } });
  emit({ type: "state" });
  assert.equal(title()[0], "Mara Voss");
  // After a lost connection the subscription brings it.
  emit({ type: "doc.subscribed", docs: [{ id: "d2", name: "Rook", revision: 9 }, { id: "d1", name: "Mara the Bold", revision: 4 }] });
  assert.equal(title()[0], "Mara the Bold");
  // Closed and opened again, the page stays loaded and reads nothing.
  panel.close();
  open("Mara the Bold", "d1");
  emit({ type: "doc.upserted", doc: { id: "d1", name: "Mara the Old", revision: 5 } });
  assert.equal(title()[0], "Mara the Old");
  // The next sheet starts anew, and the old document has no say in it.
  open("Wren", "d3");
  await loadFrame(panel);
  emit({ type: "doc.upserted", doc: { id: "d1", name: "Mara", revision: 6 } });
  emit({ type: "doc.got", doc: { id: "d3", name: "Wren", revision: 1 } });
  assert.equal(title()[0], "Wren");
});

test("a title that is a token's name stays until the document's name changes, and an empty one is filled", async () => {
  const ghoul = openedByDocument("Ghoul 3");
  await loadFrame(ghoul.panel);
  ghoul.emit({ type: "doc.got", doc: { id: "d1", name: "Ghoul", revision: 1 } });
  ghoul.emit({ type: "doc.upserted", doc: { id: "d1", name: "Ghoul", revision: 2 } });
  assert.equal(ghoul.title()[0], "Ghoul 3");
  ghoul.emit({ type: "doc.upserted", doc: { id: "d1", name: "Wight", revision: 3 } });
  assert.equal(ghoul.title()[0], "Wight");
  const embedded = openedByDocument("");
  embedded.emit({ type: "doc.got", doc: { id: "d1", name: "Rope", revision: 1 } });
  assert.equal(embedded.title()[0], "Rope");
});

test("a character's panel, opened by its source, keeps its title when a token changes", () => {
  const { panel } = panelFor();
  panel.open("5", "Aldric", ref("character", "5"));
  panel.followToken("t1", { id: "t1", kind: "token", name: "Aldric 2", data: {} });
  assert.equal(panel.title.textContent, "Aldric");
});
