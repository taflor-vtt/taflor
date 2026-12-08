// The host's libraries (SPEC §6.9, §8.6): the page config as the client reads it, the requests
// the ClientHost's library sends, the picker (browse, folders, add) and "Keep as …" on the table.
import assert from "node:assert/strict";
import test from "node:test";

const stored = new Map();
globalThis.window = {
  addEventListener() {},
  removeEventListener() {},
  setTimeout: (fn, ms) => setTimeout(fn, ms),
  clearTimeout: (id) => clearTimeout(id),
  localStorage: {
    getItem: (key) => stored.get(key) ?? null,
    setItem: (key, value) => stored.set(key, String(value)),
    removeItem: (key) => stored.delete(key),
  },
};
/** Just enough DOM for the picker: elements with children, attributes, classes and listeners. */
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.style = { setProperty() {} };
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.textContent = "";
    const classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => classes.add(name)),
      remove: (...names) => names.forEach((name) => classes.delete(name)),
      toggle: (name, on) => ((on ?? !classes.has(name)) ? classes.add(name) : classes.delete(name)),
      contains: (name) => classes.has(name),
    };
  }
  set className(value) { this.classList.add(...String(value).split(/\s+/).filter(Boolean)); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  append(...nodes) { for (const node of nodes) if (typeof node === "object") this.children.push(node); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  click() { for (const listener of this.listeners.click || []) listener({}); }
  focus() { globalThis.document.activeElement = this; }
  /** Every element below with the tag (only "button" is asked for). */
  querySelectorAll(tag) {
    const found = [];
    const walk = (node) => {
      for (const child of node.children) {
        if (child.tagName === tag.toUpperCase()) found.push(child);
        walk(child);
      }
    };
    walk(this);
    return found;
  }
  /** The text of the element and everything in it. */
  get text() { return [this.textContent, ...this.children.map((child) => child.text)].join(""); }
}
globalThis.document = {
  documentElement: { lang: "en" },
  activeElement: null,
  addEventListener() {},
  removeEventListener() {},
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
};

const { alreadyKept, FOLDER, isLibraryEntry, keepLabel, keepTargets, keptByLibraries, keptInfo, libraryErrorText, readLibraries } = await import(
  "../../static/table/js/library.js"
);
const { HttpError } = await import("../../static/table/js/http.js");
const { addHidden, entryIcon, LibraryPicker } = await import("../../static/table/js/LibraryPicker.js");
const { offlineClientHost, readClientHost } = await import("../../static/table/js/clientHost.js");
const { icon } = await import("../../static/table/js/objects/icons.js");
const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");
const { fakeHost, fakeStore, fakeTable } = await import("./fakes.mjs");

const ADVENTURE = {
  id: "adventure",
  label: "Adventure",
  keep: [
    { kind: "handout", label: "Handout", objects: ["image"] },
    { kind: "location", label: "Location", objects: ["image"] },
  ],
};
const WORLD = { id: "world", label: "World", keep: [] };
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const refusal = (code, status = 400) => new HttpError("server text", status, { error: "server text", code });

test("the page config's libraries are read leniently: what is missing gets its default", () => {
  assert.deepEqual(readLibraries(null), []);
  assert.deepEqual(readLibraries([ADVENTURE, WORLD]), [ADVENTURE, WORLD]);
  assert.deepEqual(readLibraries([{ id: "pack" }, { label: "no id" }, { id: "x", label: "X", keep: [{ kind: "page" }, { label: "no kind" }] }]), [
    { id: "pack", label: "pack", keep: [] },
    { id: "x", label: "X", keep: [{ kind: "page", label: "page" }] },
  ]);
  assert.equal(isLibraryEntry({ id: "a", name: "A", kind: "image" }), true);
  assert.equal(isLibraryEntry({ id: "", name: "A", kind: "image" }), false);
  assert.equal(isLibraryEntry({ id: "a", kind: "image" }), false);
});

test("an object is kept where a keep kind takes its kind; the library is named when several keep", () => {
  const pack = { id: "pack", label: "Pack", keep: [{ kind: "page", label: "Page" }] };
  assert.deepEqual(keepTargets([ADVENTURE, WORLD], "image").map((target) => target.kind.kind), ["handout", "location"]);
  assert.deepEqual(keepTargets([ADVENTURE, WORLD], "note"), []);
  // A keep kind without `objects` takes any object.
  assert.deepEqual(keepTargets([ADVENTURE, pack], "note").map((target) => target.library.id), ["pack"]);
  // A battlemap (the map layer): only the kinds that keep battlemaps (since 0.12.0); without the
  // switch, as before.
  const characters = { id: "characters", label: "Characters", keep: [{ kind: "character", label: "Character", objects: ["image"], battlemaps: /** @type {const} */ (false) }] };
  assert.deepEqual(keepTargets([ADVENTURE, characters], "image", "objects").map((target) => target.kind.kind), ["handout", "location", "character"]);
  assert.deepEqual(keepTargets([ADVENTURE, characters], "image", "map").map((target) => target.kind.kind), ["handout", "location"]);
  assert.deepEqual(readLibraries([{ ...characters, keep: [{ kind: "character", preselect: false, battlemaps: false }, { kind: "x", preselect: true, battlemaps: "no" }] }])[0].keep, [
    { kind: "character", label: "character", preselect: false, battlemaps: false },
    { kind: "x", label: "x" },
  ]);
  const [first] = keepTargets([ADVENTURE, pack], "image");
  assert.equal(keepLabel(first, false), "Keep as Handout…");
  assert.equal(keepLabel(first, true), "Keep in Adventure as Handout…");
});

test("the codes of §6.9 are said in words; other refusals keep the server's text", () => {
  assert.equal(libraryErrorText(refusal("role.denied", 403), "add"), "Only the game master can use the library.");
  assert.equal(libraryErrorText(refusal("role.viewer", 403), "browse"), "Only the game master can use the library.");
  assert.equal(libraryErrorText(refusal("object.unknown", 404), "browse"), "This library is not available at this table.");
  assert.match(libraryErrorText(refusal("object.unknown", 404), "add"), /^This entry is no longer in the library/);
  assert.equal(libraryErrorText(refusal("object.unknown", 404), "keep"), "This object is no longer on the table.");
  assert.equal(libraryErrorText(refusal("capability.missing"), "add"), "This table does not offer what this entry adds.");
  assert.equal(libraryErrorText(refusal("payload.too_large"), "add"), "A file of this entry is larger than this table takes.");
  assert.equal(libraryErrorText(refusal("payload.invalid"), "keep"), "server text");
  assert.equal(libraryErrorText(new Error("Could not reach the server"), "browse"), "Could not reach the server");
});

test("an object kept before is refused with the library's text and a link to what it kept", () => {
  window.location = { href: "https://table.example/tables/3/" };
  const kept = (url) => new HttpError('This is kept already as "Poster".', 409, { error: "x", code: "keep.already", kept: { name: "Poster", url } });
  assert.deepEqual(alreadyKept(kept("/media/handouts/poster.png")), {
    message: 'This is kept already as "Poster".',
    name: "Poster",
    url: "https://table.example/media/handouts/poster.png",
  });
  assert.equal(alreadyKept(kept("https://host.example/plots/4/")).url, "https://host.example/plots/4/");
  // No link for what isn't a web address, nor without one.
  for (const url of ["javascript:alert(1)", "data:text/html,x", undefined, 5]) {
    assert.equal(alreadyKept(kept(url)).url, null, String(url));
  }
  assert.equal(alreadyKept(new HttpError("x", 409, { code: "keep.already" })).url, null);
  // Any other refusal is not this one.
  assert.equal(alreadyKept(refusal("payload.invalid")), null);
  assert.equal(alreadyKept(new Error("offline")), null);
});

test("keptInfo: the name and the web link of what a library kept, from whatever the host sent", () => {
  window.location = { href: "https://table.example/tables/3/" };
  assert.deepEqual(keptInfo({ name: " Letter ", url: "/plots/4/", id: 7 }), { name: "Letter", url: "https://table.example/plots/4/" });
  assert.deepEqual(keptInfo({ name: 4, url: "javascript:alert(1)" }), { name: "", url: null });
  for (const kept of [null, undefined, "Letter", ["Letter"]]) assert.deepEqual(keptInfo(kept), { name: "", url: null });
});

test("what the libraries kept when the page was built is where the table's kept objects start", () => {
  window.location = { href: "https://table.example/tables/3/" };
  const [adventure, world, pack] = readLibraries([
    { ...ADVENTURE, kept: { o1: { name: "Letter", url: "/media/letter.png" }, o2: { name: "" }, o3: "x", "": { name: "No id" } } },
    { ...WORLD, kept: { o4: { name: "Harbour", url: "javascript:alert(1)" } } },
    { id: "pack", kept: ["o5"] },
  ]);
  assert.deepEqual(adventure.kept, { o1: { name: "Letter", url: "https://table.example/media/letter.png" }, o2: { name: "", url: null } });
  assert.deepEqual(world.kept, { o4: { name: "Harbour", url: null } });
  // A library that says nothing (no hook, as before 0.7.0) has no `kept`.
  assert.equal("kept" in pack, false);
  assert.equal("kept" in readLibraries([ADVENTURE])[0], false);
  assert.deepEqual([...keptByLibraries([adventure, world, pack]).entries()], [
    ["o1", { name: "Letter", url: "https://table.example/media/letter.png" }],
    ["o2", { name: "", url: null }],
    ["o4", { name: "Harbour", url: null }],
  ]);
  assert.equal(keptByLibraries([]).size, 0);
});

test("the host's library browses, adds and keeps on the library URLs, as JSON with the CSRF token", async () => {
  const requests = [];
  const answers = [
    { entries: [{ id: "handout:1", name: "Letter", kind: "handout" }, { name: "broken" }] },
    { objects: [{ id: "o1" }, { id: "o2" }] },
    { kept: { kind: "handout", id: 4 }, object: { id: "o9", meta: { standin: { plot_item: {} } } } },
  ];
  globalThis.fetch = async (url, init = {}) => {
    requests.push({ url, method: init.method || "GET", headers: init.headers, body: init.body ? JSON.parse(init.body) : null });
    const json = answers.shift();
    return { ok: true, status: 200, type: "basic", redirected: false, headers: { get: () => "application/json" }, json: async () => json };
  };
  let readOnly = false;
  const config = { csrf_token: "tok", host: { library: { url: "/api/v1/tables/7/library/{provider}/", providers: [ADVENTURE] } } };
  const library = readClientHost(config, { readOnly: () => readOnly }).library;
  assert.deepEqual(library.providers, [ADVENTURE]);
  // Entries without a name are left out.
  assert.deepEqual(await library.browse("adventure", { q: "let", path: "3" }), [{ id: "handout:1", name: "Letter", kind: "handout" }]);
  assert.deepEqual(await library.add("adventure", { entry: "handout:1", x: 10.4, y: -3.6, q: "let", path: "3", hidden: true }), [{ id: "o1" }, { id: "o2" }]);
  answers.unshift({ objects: [] }, { objects: [] });
  // The GM's count goes with the add (S060: it was dropped); none without one.
  await library.add("adventure", { entry: "foe:2", x: 0, y: 0, count: 32 });
  await library.add("adventure", { entry: "foe:2", x: 0, y: 0, count: undefined });
  assert.deepEqual(await library.keep("adventure", { object: "o9", kind: "handout", name: "Letter" }), {
    object: { id: "o9", meta: { standin: { plot_item: {} } } },
    kept: { name: "", url: null },
  });
  assert.deepEqual(requests.map((request) => [request.method, request.url]), [
    ["GET", "/api/v1/tables/7/library/adventure/?q=let&path=3"],
    ["POST", "/api/v1/tables/7/library/adventure/add/"],
    ["POST", "/api/v1/tables/7/library/adventure/add/"],
    ["POST", "/api/v1/tables/7/library/adventure/add/"],
    ["POST", "/api/v1/tables/7/library/adventure/keep/"],
  ]);
  assert.deepEqual(requests[1].body, { entry: "handout:1", x: 10, y: -4, q: "let", path: "3", hidden: true });
  assert.deepEqual(requests[2].body, { entry: "foe:2", x: 0, y: 0, q: "", path: "", hidden: false, count: 32 });
  assert.deepEqual(requests[3].body, { entry: "foe:2", x: 0, y: 0, q: "", path: "", hidden: false });
  assert.deepEqual(requests[4].body, { object: "o9", kind: "handout", name: "Letter" });
  assert.deepEqual(requests[1].headers, { Accept: "application/json", "Content-Type": "application/json", "X-CSRFToken": "tok" });
  // Read-only (a locked master table): adding and keeping are refused before they go out.
  readOnly = true;
  await assert.rejects(library.add("adventure", { entry: "handout:1", x: 0, y: 0 }), /read-only/);
  await assert.rejects(library.keep("adventure", { object: "o9", kind: "handout", name: "Letter" }), /read-only/);
  assert.equal(requests.length, 5);
  // Without a library in the page, or one without providers: none.
  assert.equal(readClientHost({}).library, undefined);
  assert.equal(readClientHost({ host: { library: { url: "/l/{provider}/", providers: [] } } }).library, undefined);
});

test("an offline table has no library", () => {
  const sync = new OfflineSync({ table: { id: 1 } });
  assert.equal(offlineClientHost(sync).library, undefined);
});

/** A picker over a fake host library whose answers the test sets per library and path. */
function picker({ libraries = [ADVENTURE, WORLD], entries = {}, add } = {}) {
  const calls = [];
  const added = [];
  const errors = [];
  const library = {
    providers: libraries,
    async browse(library, where) {
      calls.push(["browse", library, where]);
      const answer = entries[`${library}:${where.path}`];
      if (answer instanceof Error) throw answer;
      return (answer || []).filter((entry) => !where.q || entry.name.toLowerCase().includes(where.q.toLowerCase()));
    },
    async add(library, request) {
      calls.push(["add", library, request]);
      return add ? add(request) : [{ id: "new", x: 0, y: 0, width: 10, height: 10 }];
    },
  };
  const root = new Element("div");
  const instance = new LibraryPicker({ root, library, onAdded: (objects) => added.push(objects), onError: (text) => errors.push(text) });
  return { instance, calls, added, errors };
}

const cards = (instance) => instance.list.querySelectorAll("button");

test("the picker browses each library with its own search and folder, and adds under them", async () => {
  stored.clear();
  const letter = { id: "handout:1", name: "Letter", kind: "handout", image_url: "/m/letter.png" };
  const chapter = { id: "plot:3", name: "Chapter one", kind: FOLDER, path: "3" };
  const ghouls = { id: "foe:2", name: "Ghoul", kind: "foe", count: 3 };
  const { instance, calls, added } = picker({
    entries: { "adventure:": [chapter, letter], "adventure:3": [ghouls], "world:": [{ id: "text:5", name: "The vale", kind: "text" }] },
  });
  instance.open({ x: 40, y: 60 });
  await flush();
  assert.equal(instance.tabList.hidden, false);
  assert.deepEqual(cards(instance).map((card) => card.getAttribute("aria-label")), ["Open Chapter one", "Add Letter"]);
  assert.equal(instance.trail.hidden, true);
  // A folder opens with an empty search; the trail leads back.
  cards(instance)[0].click();
  await flush();
  assert.deepEqual(calls.at(-1), ["browse", "adventure", { q: "", path: "3" }]);
  assert.equal(instance.trail.hidden, false);
  assert.equal(instance.trail.text, "Adventure›Chapter one");
  const [card] = cards(instance);
  assert.equal(card.getAttribute("aria-label"), "Place 3 × Ghoul");
  assert.match(card.text, /foe/);
  // The other library keeps its own place, and so does this one.
  instance.select("world");
  await flush();
  assert.deepEqual(calls.at(-1), ["browse", "world", { q: "", path: "" }]);
  instance.select("adventure");
  await flush();
  assert.deepEqual(calls.at(-1), ["browse", "adventure", { q: "", path: "3" }]);
  // Added under the folder it was listed in, hidden by default; the dialog closes.
  cards(instance)[0].click();
  await flush();
  assert.deepEqual(calls.at(-1), ["add", "adventure", { entry: "foe:2", x: 40, y: 60, q: "", path: "3", hidden: true, count: 3 }]);
  assert.equal(added.length, 1);
  assert.equal(instance.isOpen, false);
  // Back at the top, from the trail.
  instance.open({ x: 0, y: 0 });
  await flush();
  instance.trail.children[0].click();
  await flush();
  assert.deepEqual(calls.at(-1), ["browse", "adventure", { q: "", path: "" }]);
  assert.equal(instance.trail.hidden, true);
});

test("an entry with a count gets a field from 1 to 99: the card and Enter place that many", async () => {
  stored.clear();
  const ghouls = { id: "foe:2", name: "Ghoul", kind: "foe", count: 3 };
  const letter = { id: "handout:1", name: "Letter", kind: "handout" };
  const { instance, calls, errors } = picker({ libraries: [ADVENTURE], entries: { "adventure:": [ghouls, letter] } });
  instance.open({ x: 5, y: 6 });
  await flush();
  // Only the entry with a count has the field, starting at its count.
  const inputs = () => instance.list.querySelectorAll("input");
  assert.equal(inputs().length, 1);
  const [field] = inputs();
  assert.equal(field.type, "number");
  assert.equal(field.value, "3");
  assert.equal([field.min, field.max, field.step].join(","), "1,99,1");
  assert.equal(field.getAttribute("aria-label"), "How many Ghoul to place");
  // Its label is on screen too, and its words start the field's name.
  const [amount] = instance.list.querySelectorAll("label");
  assert.equal(amount.classList.contains("table-library-picker__amount"), true);
  assert.equal(amount.children[0].textContent, "How many");
  assert.equal(amount.children[1], field);
  assert.equal(cards(instance)[1].getAttribute("aria-label"), "Add Letter");
  // The card's label follows the field.
  field.value = "12";
  for (const listener of field.listeners.input) listener({});
  assert.equal(cards(instance)[0].getAttribute("aria-label"), "Place 12 × Ghoul");
  cards(instance)[0].click();
  await flush();
  assert.deepEqual(calls.at(-1), ["add", "adventure", { entry: "foe:2", x: 5, y: 6, q: "", path: "", hidden: true, count: 12 }]);

  // Outside 1 to 99, or no whole number: the field is marked, a toast says why, nothing is sent.
  for (const value of ["0", "100", "2.5", "", "x", "-3"]) {
    instance.open({ x: 5, y: 6 });
    await flush();
    const [again] = inputs();
    again.value = value;
    const sent = calls.length;
    const prevented = [];
    for (const listener of again.listeners.keydown) listener({ key: "Enter", preventDefault: () => prevented.push(true) });
    await flush();
    assert.equal(calls.length, sent, value);
    assert.equal(prevented.length, 1);
    assert.equal(again.classList.contains("is-invalid"), true, value);
    assert.equal(again.getAttribute("aria-invalid"), "true");
    assert.equal(errors.at(-1), "Place 1 to 99 at a time.");
    // Typing again clears the mark.
    for (const listener of again.listeners.input) listener({});
    assert.equal(again.classList.contains("is-invalid"), false);
    assert.equal(again.getAttribute("aria-invalid"), null);
  }
  // Enter with a good number places, and 1 and 99 are both fine.
  for (const value of ["1", "99"]) {
    instance.open({ x: 5, y: 6 });
    await flush();
    const [again] = inputs();
    again.value = value;
    for (const listener of again.listeners.keydown) listener({ key: "Enter", preventDefault() {} });
    await flush();
    assert.equal(calls.at(-1)[2].count, Number(value));
  }
  // An entry without a count sends none.
  instance.open({ x: 5, y: 6 });
  await flush();
  cards(instance)[1].click();
  await flush();
  assert.equal("count" in calls.at(-1)[2], false);
});

test("a count outside 1 to 99 offered by a library gets no field", async () => {
  stored.clear();
  const entries = [0, 100, 2.5, "3"].map((count, index) => ({ id: `foe:${index}`, name: `Foe ${index}`, kind: "foe", count }));
  const { instance } = picker({ libraries: [ADVENTURE], entries: { "adventure:": entries } });
  instance.open({ x: 0, y: 0 });
  await flush();
  assert.equal(instance.list.querySelectorAll("input").length, 0);
  assert.deepEqual(cards(instance).map((card) => card.getAttribute("aria-label")), ["Add Foe 0", "Add Foe 1", "Add Foe 2", "Add Foe 3"]);
});

test("the search is sent with the add, and Add hidden is remembered off", async () => {
  stored.clear();
  const { instance, calls } = picker({ libraries: [WORLD], entries: { "world:": [{ id: "image:1", name: "Map of the vale", kind: "image" }, { id: "image:2", name: "Inn", kind: "image" }] } });
  instance.open({ x: 0, y: 0 });
  // One library: no tabs.
  assert.equal(instance.tabList.hidden, true);
  instance.searchInput.value = "vale";
  for (const listener of instance.searchInput.listeners.input) listener({});
  for (const listener of instance.searchInput.listeners.keydown) listener({ key: "Enter", preventDefault() {} });
  await flush();
  assert.deepEqual(calls.at(-1), ["browse", "world", { q: "vale", path: "" }]);
  assert.equal(cards(instance).length, 1);
  instance.hiddenInput.checked = false;
  for (const listener of instance.hiddenInput.listeners.change) listener({});
  assert.equal(addHidden(), false);
  cards(instance)[0].click();
  await flush();
  assert.deepEqual(calls.at(-1), ["add", "world", { entry: "image:1", x: 0, y: 0, q: "vale", path: "", hidden: false }]);
  stored.clear();
});

test("an add typed and clicked within the search's delay names the search the list was loaded with", async () => {
  stored.clear();
  const { instance, calls, errors } = picker({ libraries: [WORLD], entries: { "world:": [{ id: "image:1", name: "Map of the vale", kind: "image" }, { id: "image:2", name: "Inn", kind: "image" }] } });
  instance.open({ x: 0, y: 0 });
  await flush();
  assert.equal(cards(instance).length, 2);
  instance.hiddenInput.checked = true;
  for (const listener of instance.hiddenInput.listeners.change) listener({});
  // "inn" is typed, and before the list follows it the GM clicks the map that is still shown.
  instance.searchInput.value = "inn";
  for (const listener of instance.searchInput.listeners.input) listener({});
  cards(instance)[0].click();
  await flush();
  assert.deepEqual(calls.at(-1), ["add", "world", { entry: "image:1", x: 0, y: 0, q: "", path: "", hidden: true }]);
  assert.deepEqual(errors, []);
  assert.equal(instance.isOpen, false);
  // The closed picker drops the waiting search; the typed one is the next list's.
  await new Promise((resolve) => setTimeout(resolve, 300));
  assert.equal(calls.filter(([kind]) => kind === "browse").length, 1);
  instance.open({ x: 0, y: 0 });
  await flush();
  assert.deepEqual(calls.at(-1), ["browse", "world", { q: "inn", path: "" }]);
  assert.deepEqual(instance.listed, { q: "inn", path: "" });
  stored.clear();
});

test("empty libraries, failed browses and refused adds are said in words; a gone entry reloads", async () => {
  const { instance, calls, errors } = picker({
    libraries: [ADVENTURE],
    entries: { "adventure:": [{ id: "handout:1", name: "Letter", kind: "handout" }] },
    add: () => {
      throw refusal("object.unknown", 404);
    },
  });
  instance.open({ x: 0, y: 0 });
  await flush();
  cards(instance)[0].click();
  await flush();
  await flush();
  assert.match(errors[0], /^This entry is no longer in the library/);
  assert.equal(instance.isOpen, true);
  assert.deepEqual(calls.map((call) => call[0]), ["browse", "add", "browse"]);

  const empty = picker({ libraries: [WORLD], entries: { "world:": [] } });
  empty.instance.open({ x: 0, y: 0 });
  await flush();
  assert.equal(empty.instance.list.text, "There is nothing to add here yet.");
  const failed = picker({ libraries: [WORLD], entries: { "world:": refusal("role.denied", 403) } });
  failed.instance.open({ x: 0, y: 0 });
  await flush();
  assert.equal(failed.instance.list.text, "Only the game master can use the library.");
  const missing = picker({ libraries: [WORLD], add: () => { throw refusal("capability.missing"); }, entries: { "world:": [{ id: "d", name: "Die", kind: "dice:die" }] } });
  missing.instance.open({ x: 0, y: 0 });
  await flush();
  cards(missing.instance)[0].click();
  await flush();
  assert.deepEqual(missing.errors, ["This table does not offer what this entry adds."]);
});

test("an entry without a picture shows the sign of its kind", () => {
  assert.equal(entryIcon(FOLDER), "book");
  assert.equal(entryIcon("location"), "image");
  assert.equal(entryIcon("text"), "note");
  assert.equal(entryIcon("foe"), "pawn");
  assert.equal(entryIcon("pack.widget"), "objects");
});

test("an entry's own icon and label win over its kind; an unknown icon is the generic one", async () => {
  // Every icon of the server's vocabulary (LIBRARY_ICONS) is drawn.
  const named = { image: "image", text: "note", foe: "pawn", map: "image", handout: "image", location: "image", folder: "book", note: "note", token: "pawn", generic: "objects" };
  for (const [name, drawn] of Object.entries(named)) assert.equal(entryIcon("Gegner", name), drawn, name);
  // A German kind alone gets the generic guess; with its icon it gets the right one.
  assert.equal(entryIcon("Gegner"), "objects");
  assert.equal(entryIcon("Gegner", "dragon"), "objects");
  assert.equal(entryIcon("foe", "dragon"), "objects");
  assert.equal(entryIcon("foe", ""), "pawn");

  const entries = [
    { id: "foe:1", name: "Wolf", kind: "foe", icon: "foe", label: "Szenengegner" },
    { id: "page:2", name: "Hafen", kind: "Seite", icon: "text" },
    { id: "x:3", name: "Truhe", kind: "x", icon: "dragon", label: "" },
  ];
  const { instance } = picker({ libraries: [WORLD], entries: { "world:": entries } });
  instance.open({ x: 0, y: 0 });
  await flush();
  const [wolf, page, chest] = cards(instance);
  const drawn = (card) => card.children[0].children[0].children[0].getAttribute("d");
  const path = (name) => icon(name).children[0].getAttribute("d");
  // The label is the shown text, the kind stays out of sight; without a label the kind shows.
  assert.equal(wolf.children[2].textContent, "Szenengegner");
  assert.equal(page.children[2].textContent, "Seite");
  assert.equal(chest.children[2].textContent, "x");
  assert.equal(drawn(wolf), path("pawn"));
  assert.equal(drawn(page), path("note"));
  assert.equal(drawn(chest), path("objects"));
});

test("Keep as … is offered to the GM for what a library keeps, asks the name and keeps it", async () => {
  const image = { id: "img", kind: "image", data: { id: "img", kind: "image", name: "Old map" } };
  const note = { id: "n", kind: "note", data: { id: "n", kind: "note", name: "Note" } };
  const kept = [];
  const notes = [];
  const library = {
    providers: [ADVENTURE, WORLD],
    async keep(id, request) {
      kept.push([id, request]);
      return {
        object: { id: "img", kind: "image", name: request.name, meta: { standin: { plot_item: { id: 4 } } } },
        kept: { name: "", url: null },
      };
    },
  };
  const upserts = [];
  const store = fakeStore({ me: { user_id: 1, is_gm: true }, objects: [image, note] });
  store.upsert = (object) => upserts.push(object);
  const prompts = [];
  const table = fakeTable({
    store,
    host: Object.assign(fakeHost(), { library }),
    keepAsPrompt: { open: async (name, title) => (prompts.push([name, title]), "The old map") },
    hud: { notify: (text, kind, _sticky, link) => notes.push(link ? [text, kind, link] : [text, kind]) },
  });
  table.libraries = [ADVENTURE, WORLD];
  assert.deepEqual(table.keepActions(image).map((action) => action.label), ["Keep as Handout…", "Keep as Location…"]);
  assert.deepEqual(table.keepActions(note), []);
  // The context menu offers the same, for one object only.
  assert.deepEqual(table.tableMenu.keepItems([image]).map((item) => [item.label, !!item.separator]), [["Keep as Handout…", true], ["Keep as Location…", false]]);
  assert.deepEqual(table.tableMenu.keepItems([image, note]), []);
  await table.keepInLibrary(image, { library: ADVENTURE, kind: ADVENTURE.keep[1] });
  assert.deepEqual(prompts, [["Old map", "Keep as Location"]]);
  assert.deepEqual(kept, [["adventure", { object: "img", kind: "location", name: "The old map" }]]);
  assert.equal(upserts[0].meta.standin.plot_item.id, 4);
  assert.deepEqual(notes, [["Kept The old map as Location.", "info"]]);
  // Kept: no keeping offered any more, the inspector shows it as kept.
  assert.deepEqual(table.keptObjects.get("img"), { name: "The old map", url: null });
  assert.deepEqual(table.keepActions(image), []);
  assert.deepEqual(table.tableMenu.keepItems([image]), []);
  table.keptObjects.clear();
  // The library's own name and link win: the inspector links to what it kept at once.
  library.keep = async () => ({ object: null, kept: { name: "Poster", url: "https://table.example/media/poster.png" } });
  await table.keepInLibrary(image, { library: ADVENTURE, kind: ADVENTURE.keep[0] });
  assert.deepEqual(table.keptObjects.get("img"), { name: "Poster", url: "https://table.example/media/poster.png" });
  assert.equal(upserts.length, 1);
  table.keptObjects.clear();
  // A refusal is said in words.
  library.keep = async () => { throw refusal("payload.invalid"); };
  await table.keepInLibrary(image, { library: ADVENTURE, kind: ADVENTURE.keep[0] });
  assert.deepEqual(notes.at(-1), ["server text", "error"]);
  // Kept before: the library's text, with a link to what it kept.
  window.location = { href: "https://table.example/tables/3/" };
  library.keep = async () => {
    throw new HttpError('This is kept already as "Poster".', 409, { code: "keep.already", kept: { name: "Poster", url: "/media/poster.png" } });
  };
  await table.keepInLibrary(image, { library: ADVENTURE, kind: ADVENTURE.keep[0] });
  assert.deepEqual(notes.at(-1), ['This is kept already as "Poster".', "info", { href: "https://table.example/media/poster.png", text: "Open" }]);
  // Learnt from the refusal: kept as the library says, with its link.
  assert.deepEqual(table.keptObjects.get("img"), { name: "Poster", url: "https://table.example/media/poster.png" });
  assert.deepEqual(table.keepActions(image), []);
  table.keptObjects.clear();
  // Players and hosts without a library get nothing.
  table.host = fakeHost();
  assert.deepEqual(table.keepActions(image), []);
  table.host = Object.assign(fakeHost(), { library });
  store.access.update({ me: { user_id: 2, is_gm: false } });
  assert.deepEqual(table.keepActions(image), []);
});
