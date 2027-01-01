// The GM's uploads: what the name dialog accepts (UploadDialog.js), what the Uploader sends per
// file, and what the ClientHost's `files.upload` puts in the request and keeps of the answer.
import assert from "node:assert/strict";
import test from "node:test";

const stored = new Map();
globalThis.window = {
  addEventListener() {},
  removeEventListener() {},
  localStorage: {
    getItem: (key) => stored.get(key) ?? null,
    setItem: (key, value) => stored.set(key, String(value)),
    removeItem: (key) => stored.delete(key),
  },
};
/** Just enough DOM for the dialogs: elements with children, attributes, classes and listeners. */
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parent = null;
    this.attributes = {};
    this.dataset = {};
    this.style = { setProperty() {} };
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.readOnly = false;
    this.value = "";
    this.textContent = "";
    const classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => classes.add(name)),
      remove: (...names) => names.forEach((name) => classes.delete(name)),
      toggle: (name, on) => (on ?? !classes.has(name) ? classes.add(name) : classes.delete(name)),
      contains: (name) => classes.has(name),
    };
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
  prepend(...nodes) { for (const node of nodes) node.parent = this; this.children.unshift(...nodes); }
  after(node) { node.parent = this.parent; this.parent.children.splice(this.parent.children.indexOf(this) + 1, 0, node); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  replaceWith(node) { this.parent.children[this.parent.children.indexOf(this)] = node; }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  focus() { globalThis.document.activeElement = this; }
  select() {}
  scrollIntoView() {}
  getClientRects() { return [{}]; }
  querySelectorAll() { return []; }
}
globalThis.document = {
  documentElement: { lang: "en" },
  activeElement: null,
  addEventListener() {},
  removeEventListener() {},
  visibilityState: "visible",
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
};
globalThis.HTMLElement = Element;
// Previews: object URLs of the fake files, revoked when the dialog closes.
const revoked = [];
URL.createObjectURL = (blob) => `blob:${blob.name}`;
URL.revokeObjectURL = (url) => revoked.push(url);

const { defaultName, fileKind, KEEP_NONE, KeepAsPrompt, keepValue, MAX_NAME, nameProblem, rememberedKeep, UploadDialog } = await import(
  "../../static/table/js/UploadDialog.js"
);
// The size formats made (one decimal, as the Uploader's), counted: the Uploader makes its own
// only on first use, once for the whole run, whichever test refuses a file first (S5-R2).
let sizeFormats = 0;
const NumberFormat = Intl.NumberFormat;
Intl.NumberFormat = function (locales, options) {
  if (options?.minimumFractionDigits === 1 && options?.maximumFractionDigits === 1) sizeFormats += 1;
  return new NumberFormat(locales, options);
};
const { guardFileDrops, Uploader } = await import("../../static/table/js/Uploader.js");
const sizeFormatsAtImport = sizeFormats;
const { readClientHost } = await import("../../static/table/js/clientHost.js");

const file = (name, type, size = 10) => ({ name, type, size });

test("a name is mandatory and at most 120 characters; it starts as the file name", () => {
  assert.equal(nameProblem(""), "upload.nameMissing");
  assert.equal(nameProblem("   "), "upload.nameMissing");
  assert.equal(nameProblem("x".repeat(MAX_NAME + 1)), "upload.nameTooLong");
  assert.equal(nameProblem(` ${"x".repeat(MAX_NAME)} `), null);
  assert.equal(defaultName(file("Old letter.final.png", "image/png"), false), "Old letter.final");
  assert.equal(defaultName(file("README", "image/png"), false), "README");
  // A pasted picture is always "image.png": its name is typed, like one whose name says nothing.
  assert.equal(defaultName(file("image.png", "image/png"), true), "");
  // Clipboards, screenshot tools, cameras, phones and messengers: the name is typed.
  for (const name of [
    "image.png", "image (1).png", "Bild 3.png", "Screenshot 2026-11-21 at 10.22.33.png", "Screen Shot 2020-01-01 at 1.02.03 PM.png",
    "Bildschirmfoto vom 2026-11-21 um 10.22.33.png", "Screenshot from 2026-11-21 10-22-33.png", "IMG_0042.JPG", "DSC01234.jpg",
    "untitled.webp", "Unbenannt.png", "IMG_20231121_101010.jpg", "PXL_20231121_101010123.jpg", "MVIMG_20231121_101010.jpg",
    "IMG-20231121-WA0001.jpg", "Screenshot_20231121-101010.png", "Screenshot_2023-11-21-10-10-10-123_com.android.chrome.jpg",
    "Screenshot_20231121_101010_com.whatsapp.png", "WhatsApp Image 2023-11-21 at 10.10.10.jpeg", "WhatsApp Image 2023-11-21 at 10.10.10 (1).jpeg",
  ]) {
    assert.equal(defaultName(file(name, "image/png"), false), "", name);
  }
  for (const name of ["Imagery of the vale", "Photo of the inn", "Scan of the letter", "Bild Taverne", "Bild am Meer", "Bild_Taverne.final", "Foto_hafen.v2", "map 3", "Handout 1", "Screenshot of the map", "img_taverne"]) {
    assert.equal(defaultName(file(`${name}.png`, "image/png"), false), name);
  }
  assert.equal(defaultName(file(`${"y".repeat(200)}.jpg`, "image/jpeg"), false).length, MAX_NAME);
  assert.deepEqual(["image/webp", "audio/ogg", "video/webm", "application/pdf", ""].map((type) => fileKind({ type })), [
    "image", "audio", "video", "other", "other",
  ]);
});

/**
 * An Uploader with fake host files that record each upload; `ask` stands for the dialog, `old` for
 * a server that doesn't know `hidden`.
 */
function uploader({ ask, fail = new Set(), old = false } = {}) {
  const calls = [];
  const uploaded = [];
  const notices = [];
  const errors = [];
  /** What happened to the objects, in order: "uploaded" and "not hidden". */
  const steps = [];
  const files = {
    maxUploadMb: 50,
    async upload(f, x, y, options) {
      calls.push({ file: f.name, x, y, ...options });
      if (fail.has(f.name)) throw new Error("The image could not be read");
      return { object: { id: f.name, kind: "image", name: options.name, hidden: !old && options.hidden }, notice: f.type.startsWith("audio") ? "not kept" : undefined };
    },
  };
  const element = { addEventListener() {}, classList: { add() {}, remove() {} } };
  const instance = new Uploader({
    viewport: /** @type {any} */ (element),
    camera: /** @type {any} */ ({ center: () => ({ x: 0, y: 0 }) }),
    files: /** @type {any} */ (files),
    enabled: () => true,
    onUploaded: (object) => (uploaded.push(object), steps.push(`uploaded ${object.id}`)),
    onNotHidden: (object) => steps.push(`not hidden ${object.id}`),
    onError: (message) => errors.push(message),
    onBusy() {},
    onNotice: (message) => notices.push(message),
    ask,
  });
  return { instance, calls, uploaded, notices, errors, steps };
}

test("each confirmed file goes up with its name; the server's notice stays apart", async () => {
  const files = [file("map.png", "image/png"), file("letter.jpg", "image/jpeg"), file("drone.ogg", "audio/ogg")];
  const results = [];
  const { instance, calls, uploaded, notices } = uploader({
    ask: async (asked, pasted, upload) => {
      assert.deepEqual(asked.map((f) => f.name), ["map.png", "letter.jpg", "drone.ogg"]);
      assert.equal(pasted, false);
      const entries = [
        { file: asked[0], name: "Cellar" },
        { file: asked[1], name: "Old letter" },
        { file: asked[2], name: "Drone" },
      ];
      for (const [index, entry] of entries.entries()) results.push(await upload(entry, index).then(() => "ok", (error) => error.message));
      return true;
    },
  });
  await instance.uploadFiles(files, { x: 100, y: 50 });
  assert.deepEqual(calls, [
    { file: "map.png", x: 100, y: 50, name: "Cellar", keep: null, hidden: false },
    { file: "letter.jpg", x: 132, y: 82, name: "Old letter", keep: null, hidden: false },
    { file: "drone.ogg", x: 164, y: 114, name: "Drone", keep: null, hidden: false },
  ]);
  assert.deepEqual(results, ["ok", "ok", "ok"]);
  assert.deepEqual(uploaded.map((object) => object.name), ["Cellar", "Old letter", "Drone"]);
  assert.ok(uploaded.every((object) => !("notice" in object)));
  assert.deepEqual(notices, ["not kept"]);
});

test("a failing file reports to the dialog; files above the limit never reach it", async () => {
  const seen = [];
  const { instance, errors } = uploader({
    fail: new Set(["broken.png"]),
    ask: async (asked, pasted, upload) => {
      assert.equal(pasted, true);
      for (const [index, f] of asked.entries()) {
        seen.push(await upload({ file: f, name: "Screenshot" }, index).then(() => "ok", (error) => error.message));
      }
      return true;
    },
  });
  await instance.uploadFiles([file("broken.png", "image/png"), file("huge.png", "image/png", 51 * 1024 * 1024), file("image.png", "image/png")], { x: 0, y: 0 }, true);
  assert.deepEqual(seen, ["The image could not be read", "ok"]);
  assert.equal(errors.length, 1);
  assert.match(errors[0], /huge\.png is too large/);
});

test("the size format is made on first use, not at import, and once", async () => {
  assert.equal(sizeFormatsAtImport, 0);
  const { instance, errors } = uploader();
  await instance.uploadFiles([file("huge.png", "image/png", 51 * 1024 * 1024)], { x: 0, y: 0 });
  await instance.uploadFiles([file("big.png", "image/png", 60.25 * 1024 * 1024)], { x: 0, y: 0 });
  assert.equal(sizeFormats, 1);
  assert.equal(errors.length, 2);
  assert.match(errors[0], /huge\.png/);
  assert.match(errors[0], /51\.0/);
  assert.match(errors[1], /60\.3/);
});

test("without the dialog (sandbox, offline) files go up as before, without a name", async () => {
  const { instance, calls } = uploader();
  await instance.uploadFiles([file("a.png", "image/png")], { x: 0, y: 0 });
  assert.deepEqual(calls, [{ file: "a.png", x: 0, y: 0, name: "", keep: null, hidden: false }]);
});

test("a host without files takes no uploads", () => {
  const element = { addEventListener() {}, classList: { add() {}, remove() {} } };
  const instance = new Uploader({
    viewport: /** @type {any} */ (element),
    camera: /** @type {any} */ ({ center: () => ({ x: 0, y: 0 }) }),
    files: null,
    enabled: () => true,
    onUploaded() {},
    onError() {},
    onBusy() {},
  });
  assert.equal(instance.enabled(), false);
});

test("the host's upload sends the name only when given and drops the notice from the object", async () => {
  const requests = [];
  globalThis.fetch = async (url, init) => {
    requests.push({ url, fields: Object.fromEntries([...init.body.entries()].map(([key, value]) => [key, typeof value === "string" ? value : "<file>"])) });
    return {
      ok: true,
      status: 201,
      type: "basic",
      redirected: false,
      headers: { get: () => "application/json" },
      json: async () => ({ id: "o1", name: "Drone", notice: "Only images are kept" }),
    };
  };
  let readOnly = false;
  const { files } = readClientHost({ csrf_token: "x", host: { files: { uploadUrl: "/up/" } } }, { readOnly: () => readOnly });
  const blob = new Blob(["x"], { type: "audio/ogg" });
  const answer = await files.upload(/** @type {any} */ (blob), 1.4, 2.6, { name: " Drone " });
  assert.deepEqual(answer, { object: { id: "o1", name: "Drone" }, notice: "Only images are kept" });
  await files.upload(/** @type {any} */ (blob), 0, 0);
  await files.upload(/** @type {any} */ (blob), 0, 0, { hidden: true });
  await files.upload(/** @type {any} */ (blob), 0, 0, { hidden: false });
  // A read-only table (a locked master table) refuses before anything goes out.
  readOnly = true;
  await assert.rejects(files.upload(/** @type {any} */ (blob), 0, 0), /read-only/);
  assert.equal(requests.length, 4);
  assert.deepEqual(requests.map((request) => request.fields), [
    { file: "<file>", x: "1", y: "3", name: "Drone" },
    { file: "<file>", x: "0", y: "0" },
    { file: "<file>", x: "0", y: "0", hidden: "true" },
    { file: "<file>", x: "0", y: "0" },
  ]);
});

test("the host's upload sends what to keep and returns what the library kept apart from the object", async () => {
  const requests = [];
  globalThis.fetch = async (url, init) => {
    requests.push(Object.fromEntries([...init.body.entries()].map(([key, value]) => [key, typeof value === "string" ? value : "<file>"])));
    return {
      ok: true,
      status: 201,
      type: "basic",
      redirected: false,
      headers: { get: () => "application/json" },
      json: async () => ({ id: "o1", name: "Poster", kept: { kind: "handout", id: 4, name: "Poster" } }),
    };
  };
  const { files } = readClientHost({ csrf_token: "x", host: { files: { uploadUrl: "/up/" } } }, { readOnly: () => false });
  const blob = new Blob(["x"], { type: "image/png" });
  const answer = await files.upload(/** @type {any} */ (blob), 0, 0, { name: "Poster", keep: { library: "adventure", kind: "handout" } });
  assert.deepEqual(answer, { object: { id: "o1", name: "Poster" }, kept: { kind: "handout", id: 4, name: "Poster" } });
  assert.deepEqual(requests, [{ file: "<file>", x: "0", y: "0", name: "Poster", keep_library: "adventure", keep_as: "handout" }]);
});

/** A promise and the functions that settle it. */
function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((ok, fail) => {
    resolve = ok;
    reject = fail;
  });
  return { promise, resolve, reject };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

test("more files while the dialog is open join it; while it uploads they are refused", async () => {
  const dialog = new UploadDialog({ root: new Element("div") });
  const sent = [];
  const upload = (batch) => async (entry, index) => sent.push(`${batch}:${entry.name}:${index}`);
  const first = dialog.open([file("Cellar.png", "image/png")], {}, upload("drop"));
  // A paste before "Add": the pasted picture is a row of its own, its name empty and focused.
  const second = dialog.open([file("image.png", "image/png")], { pasted: true }, upload("paste"));
  assert.equal(first, second);
  assert.deepEqual(dialog.rows.map((row) => row.input.value), ["Cellar", ""]);
  assert.equal(document.activeElement, dialog.rows[1].input);
  dialog.rows[1].input.value = "Sketch";
  await dialog._confirm();
  assert.deepEqual(sent, ["drop:Cellar:0", "paste:Sketch:0"]);
  assert.equal(await first, "done");
  assert.equal(dialog.isOpen, false);
  assert.deepEqual(revoked, ["blob:Cellar.png", "blob:image.png"]);

  // While its files are on their way, another batch is refused and the dialog stays as it is.
  const slow = deferred();
  const running = dialog.open([file("Hall.png", "image/png")], {}, () => slow.promise);
  const run = dialog._confirm();
  assert.equal(dialog.phase, "running");
  assert.equal(await dialog.open([file("image.png", "image/png")], { pasted: true }, upload("late")), "busy");
  assert.equal(dialog.rows.length, 1);
  slow.resolve();
  await run;
  assert.equal(await running, "done");
  assert.deepEqual(sent, ["drop:Cellar:0", "paste:Sketch:0"]);
});

test("Hide from players holds for every file, also dropped and retried ones, and starts off each time", async () => {
  const dialog = new UploadDialog({ root: new Element("div") });
  let broken = true;
  const { instance, calls } = uploader({
    ask: (files, pasted, upload) =>
      dialog.open(files, { pasted }, async (entry, index) => {
        if (entry.name === "Scan" && broken) throw new Error("The image could not be read");
        return upload(entry, index);
      }),
  });
  const first = instance.uploadFiles([file("Map.png", "image/png"), file("Drone.ogg", "audio/ogg")], { x: 0, y: 0 });
  assert.equal(dialog.hiddenInput.checked, false);
  dialog.hiddenInput.checked = true;
  // A file that joins the open dialog keeps the choice and follows it.
  instance.uploadFiles([file("Scan.png", "image/png")], { x: 0, y: 0 });
  assert.equal(dialog.hiddenInput.checked, true);
  await dialog._confirm();
  assert.equal(dialog.hiddenInput.disabled, false);
  broken = false;
  await dialog._confirm();
  await first;
  assert.deepEqual(calls.map((call) => [call.file, call.hidden]), [["Map.png", true], ["Drone.ogg", true], ["Scan.png", true]]);
  // The next dialog starts visible again.
  const second = instance.uploadFiles([file("Inn.png", "image/png")], { x: 0, y: 0 });
  assert.equal(dialog.hiddenInput.checked, false);
  await dialog._confirm();
  await second;
  assert.equal(calls.at(-1).hidden, false);
});

test("an object a server should have hidden and didn't is reported, once it is on the table", async () => {
  const ask = (hidden) => async (files, _pasted, upload) => {
    for (const [index, f] of files.entries()) await upload({ file: f, name: f.name, hidden }, index);
  };
  const files = [file("Map.png", "image/png"), file("Drone.ogg", "audio/ogg")];
  for (const [old, hidden, expected] of [
    [true, true, ["uploaded Map.png", "not hidden Map.png", "uploaded Drone.ogg", "not hidden Drone.ogg"]],
    [true, false, ["uploaded Map.png", "uploaded Drone.ogg"]],
    [false, true, ["uploaded Map.png", "uploaded Drone.ogg"]],
  ]) {
    const { instance, steps } = uploader({ ask: ask(hidden), old });
    await instance.uploadFiles(files, { x: 0, y: 0 });
    assert.deepEqual(steps, expected, `old ${old}, hidden ${hidden}`);
  }
});

test("a run that ends late never changes a newer dialog", async () => {
  const dialog = new UploadDialog({ root: new Element("div") });
  const slow = deferred();
  const old = dialog.open([file("Hall.png", "image/png")], {}, () => slow.promise);
  const run = dialog._confirm();
  // The dialog is closed under the running upload (only a run could, so force it) and opened
  // again for other files.
  dialog._finish("cancelled");
  assert.equal(await old, "cancelled");
  const fresh = dialog.open([file("Crypt.png", "image/png")], {}, async () => {});
  slow.reject(new Error("too late"));
  await run;
  assert.equal(dialog.isOpen, true);
  assert.equal(dialog.phase, "editing");
  assert.deepEqual(dialog.rows.map((row) => [row.input.value, row.state, row.status.hidden]), [["Crypt", "new", true]]);
  dialog.cancel();
  assert.equal(await fresh, "cancelled");
});

test("failed files are tried again alone; Close says not everything arrived; other files are left out", async () => {
  const dialog = new UploadDialog({ root: new Element("div") });
  const sent = [];
  let broken = true;
  const upload = async (entry) => {
    sent.push(entry.name);
    if (entry.name === "Scan" && broken) throw new Error("The image could not be read");
  };
  const result = dialog.open([file("Map.png", "image/png"), file("Scan.png", "image/png"), file("notes.pdf", "application/pdf")], {}, upload);
  assert.deepEqual(dialog.rows.map((row) => row.state), ["new", "new", "refused"]);
  await dialog._confirm();
  assert.deepEqual(sent, ["Map", "Scan"]);
  assert.equal(dialog.phase, "failed");
  assert.equal(dialog.okButton.textContent, "Try again");
  broken = false;
  await dialog._confirm();
  assert.deepEqual(sent, ["Map", "Scan", "Scan"]);
  // All that could go arrived, the PDF could never go: the caller hears "done".
  assert.equal(await result, "done");

  const failing = dialog.open([file("Scan.png", "image/png")], {}, async () => { throw new Error("no"); });
  await dialog._confirm();
  dialog.cancel();
  assert.equal(await failing, "failed");
  await flush();
});

/** Where pictures can be kept: two kinds of one library, as `library.keepTargets` gives them. */
const adventure = { id: "adventure", label: "Adventure", keep: [] };
const targets = [
  { library: adventure, kind: { kind: "handout", label: "Handout", objects: ["image"] } },
  { library: adventure, kind: { kind: "location", label: "Map", objects: ["image"] } },
];
/** The keep choice above the rows: its legend and its options' words, values and checked one. */
const choiceOf = (dialog) => {
  const [legend, segments] = dialog.choices.element.children;
  return {
    legend: legend.textContent,
    options: segments.children.map((label) => label.children[1].textContent),
    checked: dialog.choices.inputs.find((input) => input.checked)?.value,
  };
};
const pick = (dialog, value) => {
  const input = dialog.choices.inputs.find((item) => item.value === value);
  input.checked = true;
  input.listeners.change[0]();
};

test("a host's preselect: false starts the dialog with the next kind, or with Don't keep; a remembered choice still wins", () => {
  stored.clear();
  const careful = (/** @type {any} */ target) => ({ ...target, kind: { ...target.kind, preselect: false } });
  // Without the switch, as before 0.12.0: the first kind.
  assert.equal(rememberedKeep(targets), keepValue(targets[0]));
  assert.equal(rememberedKeep([careful(targets[0]), targets[1]]), keepValue(targets[1]));
  assert.equal(rememberedKeep([careful(targets[0])]), KEEP_NONE, "the standalone characters library: Don't keep");
  stored.set("table:keep-as", keepValue(targets[0]));
  assert.equal(rememberedKeep([careful(targets[0])]), keepValue(targets[0]), "the device remembers the last confirmed choice");
  stored.clear();
});

test("the dialog offers to keep the pictures, as the first kind unless the device remembers another", async () => {
  stored.clear();
  const dialog = new UploadDialog({ root: new Element("div") });
  const sent = [];
  const upload = async (entry) => {
    sent.push([entry.name, entry.keep]);
    return { kept: entry.keep ? { name: entry.name } : undefined };
  };
  const done = dialog.open([file("Poster.png", "image/png"), file("drone.ogg", "audio/ogg")], { keep: targets }, upload);
  assert.deepEqual(choiceOf(dialog), {
    legend: "Keep in Adventure",
    options: ["Handout", "Map", "Don't keep"],
    checked: keepValue(targets[0]),
  });
  assert.equal(dialog.body.children[0], dialog.choices.element);
  // One picture: no choice of its own.
  assert.equal(dialog.rows[0].select, null);
  await dialog._confirm();
  // The picture is kept as a handout, the audio file never.
  assert.deepEqual(sent, [["Poster", { library: "adventure", kind: "handout" }], ["drone", null]]);
  assert.equal(await done, "done");
  assert.deepEqual(dialog.rows.map((row) => row.status.textContent), ["Added and kept as Handout", "Added"]);

  // "As map": sent so, and remembered for the next upload once confirmed.
  const map = dialog.open([file("Harbour.png", "image/png")], { keep: targets }, upload);
  pick(dialog, keepValue(targets[1]));
  await dialog._confirm();
  await map;
  assert.deepEqual(sent.at(-1), ["Harbour", { library: "adventure", kind: "location" }]);
  const next = dialog.open([file("Crypt.png", "image/png")], { keep: targets }, upload);
  assert.equal(choiceOf(dialog).checked, keepValue(targets[1]));
  // "Don't keep": the picture goes on the table only.
  pick(dialog, KEEP_NONE);
  await dialog._confirm();
  await next;
  assert.deepEqual(sent.at(-1), ["Crypt", null]);
  assert.deepEqual(dialog.rows.map((row) => row.status.textContent), ["Added"]);
  const after = dialog.open([file("Hall.png", "image/png")], { keep: targets }, upload);
  assert.equal(choiceOf(dialog).checked, KEEP_NONE);
  // Cancelled: the choice is not remembered.
  pick(dialog, keepValue(targets[0]));
  dialog.cancel();
  await after;
  dialog.open([file("Hall.png", "image/png")], { keep: targets }, upload);
  assert.equal(choiceOf(dialog).checked, KEEP_NONE);
  dialog.cancel();
  stored.clear();
});

test("with several pictures each has its own keep choice, set by the one above until changed", async () => {
  stored.clear();
  const dialog = new UploadDialog({ root: new Element("div") });
  const sent = [];
  const done = dialog.open([file("Poster.png", "image/png")], { keep: targets }, async (entry) => {
    sent.push([entry.name, entry.keep?.kind ?? null]);
  });
  // A second picture joins: now both have a choice of their own.
  dialog.open([file("Harbour.png", "image/png")], {}, async (entry) => {
    sent.push([entry.name, entry.keep?.kind ?? null]);
  });
  const [poster, harbour] = dialog.rows;
  assert.ok(poster.select && harbour.select);
  assert.deepEqual(poster.select.children.map((option) => option.textContent), ["Handout", "Map", "Don't keep"]);
  assert.equal(poster.select.getAttribute("aria-label"), "Keep Poster");
  pick(dialog, keepValue(targets[1]));
  assert.deepEqual([poster.select.value, harbour.select.value], [keepValue(targets[1]), keepValue(targets[1])]);
  harbour.select.value = KEEP_NONE;
  await dialog._confirm();
  assert.equal(await done, "done");
  assert.deepEqual(sent, [["Poster", "location"], ["Harbour", null]]);
  assert.ok(poster.select.disabled && dialog.choices.inputs.every((input) => input.disabled));
  stored.clear();
});

test("a keep the library refused can be changed before Try again; a row's choice follows its name", async () => {
  stored.clear();
  const dialog = new UploadDialog({ root: new Element("div") });
  const sent = [];
  const done = dialog.open([file("Poster.png", "image/png")], { keep: targets }, async (entry) => {
    sent.push(entry.keep);
    if (entry.keep) throw new Error("This table belongs to no plot.");
  });
  pick(dialog, keepValue(targets[0]));
  await dialog._confirm();
  assert.equal(dialog.phase, "failed");
  assert.ok(dialog.choices.inputs.every((input) => !input.disabled));
  pick(dialog, KEEP_NONE);
  await dialog._confirm();
  assert.equal(await done, "done");
  assert.deepEqual(sent, [{ library: "adventure", kind: "handout" }, null]);

  dialog.open([file("Poster.png", "image/png"), file("Harbour.png", "image/png")], { keep: targets }, async () => {});
  const [poster] = dialog.rows;
  poster.input.value = "Wanted";
  poster.input.listeners.input[0]();
  assert.equal(poster.select.getAttribute("aria-label"), "Keep Wanted");
  dialog.cancel();
  stored.clear();
});

test("several libraries are named in the choice; without a library that keeps pictures there is none", () => {
  const world = { id: "world", label: "World", keep: [] };
  const dialog = new UploadDialog({ root: new Element("div") });
  dialog.open([file("Poster.png", "image/png")], { keep: [targets[0], { library: world, kind: { kind: "page", label: "Page" } }] }, async () => {});
  assert.deepEqual(choiceOf(dialog), {
    legend: "Keep in a library",
    options: ["Handout in Adventure", "Page in World", "Don't keep"],
    checked: keepValue(targets[0]),
  });
  dialog.cancel();
  dialog.open([file("Poster.png", "image/png")], {}, async () => {});
  assert.equal(dialog.choices, null);
  assert.equal(dialog.rows[0].select, null);
  dialog.cancel();
  // Audio and video alone: nothing to keep, no choice.
  dialog.open([file("drone.ogg", "audio/ogg")], { keep: targets }, async () => {});
  assert.equal(dialog.choices, null);
  dialog.cancel();
});

test("Keep as asks the name under the library's words, the object's to start with", async () => {
  const root = new Element("div");
  const prompt = new KeepAsPrompt({ root });
  const submit = () => prompt.form.listeners.submit[0]({ preventDefault() {} });
  const named = prompt.open("Old letter", "Keep as Handout");
  assert.deepEqual([prompt.title.textContent, prompt.okButton.textContent, prompt.input.value], ["Keep as Handout", "Keep", "Old letter"]);
  prompt.input.value = "   ";
  submit();
  assert.equal(prompt.isOpen, true);
  assert.equal(prompt.input.getAttribute("aria-invalid"), "true");
  prompt.input.value = " The letter ";
  submit();
  assert.equal(await named, "The letter");
  const cancelled = prompt.open("", "Keep as Location");
  prompt.cancel();
  assert.equal(await cancelled, null);
});

test("a file dropped anywhere on the page but the board or the dialog is ignored; the table's own drags pass", () => {
  const listeners = {};
  guardFileDrops(/** @type {any} */ ({ addEventListener: (type, listener) => (listeners[type] ??= []).push(listener) }));
  const drag = (type, types, defaultPrevented = false) => {
    const event = { type, defaultPrevented, dataTransfer: { types, dropEffect: "move" }, prevented: false, preventDefault() { this.prevented = true; } };
    for (const listener of listeners[type]) listener(event);
    return event;
  };
  // A file over a panel, the HUD or another modal: not opened by the browser, refused.
  for (const type of ["dragover", "drop"]) {
    const event = drag(type, ["Files"]);
    assert.equal(event.prevented, true, type);
    assert.equal(event.dataTransfer.dropEffect, "none", type);
  }
  // The board took it already: its "copy" stays.
  const taken = drag("dragover", ["Files"], true);
  assert.equal(taken.dataTransfer.dropEffect, "move");
  // A die, a token or a prop being dragged: untouched.
  const die = drag("dragover", ["application/x-table-die"]);
  assert.deepEqual([die.prevented, die.dataTransfer.dropEffect], [false, "move"]);
});

test("a picture pasted into the upload dialog's name field joins it; a text paste stays text", async () => {
  const asked = [];
  const { instance } = uploader({ ask: async (files, pasted) => asked.push({ files: files.map((f) => f.name), pasted }) });
  const field = (inDialog) => Object.assign(new Element("input"), { closest: (selector) => (inDialog && selector === ".table-upload-dialog" ? {} : null) });
  const paste = (target, files, text = "") => {
    const event = { target, clipboardData: { files, getData: () => text }, prevented: false, preventDefault() { this.prevented = true; } };
    instance._onPaste(event);
    return event;
  };
  const shot = file("image.png", "image/png");
  assert.equal(paste(field(true), [shot]).prevented, true);
  await flush();
  assert.deepEqual(asked, [{ files: ["image.png"], pasted: true }]);
  // Text into the dialog's field, and a picture into another text field (the chat, a note): left alone.
  assert.equal(paste(field(true), [], "Taverne").prevented, false);
  assert.equal(paste(field(false), [shot]).prevented, false);
  await flush();
  assert.equal(asked.length, 1);
});
