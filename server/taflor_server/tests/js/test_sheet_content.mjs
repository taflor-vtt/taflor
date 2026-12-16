// Content packs for a system's sheet (SPEC §7.14 `hello.content`, `content.get`). The sheet is
// untrusted and the table page fetches with the user's session, so most of this is about what a
// page must not reach. The fetches go to a real HTTP server, as the URL parser and the redirect
// handling are part of the protection.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import test from "node:test";

import { CONTENT_MAX_BYTES, CONTENT_PARALLEL, CONTENT_WAITING_MAX, contentPacks, contentUrl, readContent } from "../../static/table/js/sheets/content.js";
import { SheetChannel } from "../../static/table/js/sheets/channel.js";

const PAGE = "https://table.example/7/";
const BASE = "/plugins/g/mine/pack/1.0.0/";
const pack = { id: "pack", version: "1.0.0", title: "Pack", base: BASE, asset: "abc123abc123" };
const ref = { provider: "docs", kind: "actor", id: "6f1c0e5a-1111-4222-8333-944455556666" };

const entry = (id, fields = {}) => ({ id, version: "1.0.0", url: null, integrity: null, settings: {}, scope: "instance", base: `/plugins/${id}/1.0.0/`, asset_version: "abc123abc123", ...fields });

/** Paths a hostile sheet may try: none is a file inside the pack. */
const ESCAPES = [
  "", "/", ".", "..", "../", "./data/a.json", "../other/a.json", "data/../../other/1.0.0/a.json", "data/../a.json", "data/..", "data//a.json", "data/a.json/",
  "/plugins/other/1.0.0/a.json", "/accounts/export.json", "//evil.example/a.json", "///evil.example/a.json",
  "..\\other\\a.json", "data\\..\\..\\a.json", "\\\\evil.example\\a.json",
  "%2e%2e/a.json", "%2e%2e%2fa.json", "data/%2e%2e/%2e%2e/a.json", "data%2fa.json", "%252e%252e/a.json", "data/%5c..%5ca.json",
  "a.json?x=1", "a.json#x", "?next=/a.json", "#a.json", "x?/../../a.json",
  ".\t./a.json", ".\n./a.json", "\t/evil.example/a.json", "data/\u0000.json", "data/a.json\u0000", "\u007f.json",
  ".install.json", "data/.hidden.json", ".git/config.json",
  `${"a".repeat(260)}.json`, "data/\ud800.json",
];
/** Not strings at all, objects that turn into a path included. */
const NO_PATHS = [null, undefined, 5, true, {}, ["data/a.json"], [".."], { toString: () => "data/a.json" }, new String("data/a.json")];

test("a path that isn't plainly a file inside the pack is refused before anything is fetched", async () => {
  let fetched = 0;
  const options = { page: PAGE, fetch: async () => ((fetched += 1), new Response("{}")) };
  for (const path of [...ESCAPES, ...NO_PATHS]) {
    assert.throws(() => contentUrl(pack, path, PAGE), { code: "payload.invalid" }, JSON.stringify(path));
    await assert.rejects(readContent([pack], { plugin: "pack", path }, options), { code: "payload.invalid" }, JSON.stringify(path));
  }
  assert.equal(fetched, 0);
});

test("only .json and .bin files, whatever case; scripts, pages, pictures and files without a type are refused", () => {
  for (const path of ["main.js", "page.html", "a.svg", "a.png", "README.md", "LICENSE", "a.json.html", "json", "data/bin", "a.", "a.constructor", "a.__proto__"]) {
    assert.throws(() => contentUrl(pack, path, PAGE), { code: "payload.invalid" }, path);
  }
  assert.equal(contentUrl(pack, "data/catalogue.json", PAGE).url, `https://table.example${BASE}data/catalogue.json?v=abc123abc123`);
  assert.equal(contentUrl(pack, "data/C.JSON", PAGE).type, "json");
  assert.equal(contentUrl(pack, "c.bin", PAGE).type, "bin");
});

test("what looks like a scheme or a host in a segment stays a name inside the pack", () => {
  for (const path of ["https:/a.json", "javascript:alert(1).json", "C:/a.json", "evil.example/a.json", "user@evil.example/a.json", "a;b=c.json", "a b/ü.json", "a&b=c.json"]) {
    const url = new URL(contentUrl(pack, path, PAGE).url);
    assert.equal(url.origin, "https://table.example", path);
    assert.ok(url.pathname.startsWith(BASE), path);
    assert.equal(decodeURIComponent(url.pathname.slice(BASE.length)), path);
    assert.equal(url.search, "?v=abc123abc123");
  }
});

test("only a pack the sheet was told of: no other plugin, no name of an object's own", async () => {
  const options = { page: PAGE, fetch: async () => assert.fail("fetched") };
  for (const plugin of ["other", "", "system", "pack ", "PACK", "../pack", "__proto__", "constructor"]) {
    await assert.rejects(readContent([pack], { plugin, path: "a.json" }, options), { code: "object.unknown" }, plugin);
  }
  for (const plugin of [null, undefined, 1, ["pack"], { id: "pack" }]) {
    await assert.rejects(readContent([pack], { plugin, path: "a.json" }, options), { code: "payload.invalid" });
  }
});

/** A server whose files are `routes` by path: `(request, response)`. Closed after the test. */
async function serve(t, routes) {
  const seen = [];
  const server = createServer((request, response) => {
    const { pathname } = new URL(request.url, "http://x");
    seen.push(pathname);
    const route = routes[pathname];
    if (route) route(request, response);
    else response.writeHead(404, { "Content-Type": "text/html" }).end("<h1>Not found</h1>");
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => (server.closeAllConnections(), server.close()));
  const page = `http://127.0.0.1:${server.address().port}/7/`;
  return { seen, page, read: (path) => readContent([pack], { plugin: "pack", path }, { page, fetch }) };
}
const json = (body) => (_request, response) => response.writeHead(200, { "Content-Type": "application/json; charset=utf-8" }).end(body);

test("a redirect is never followed, not even to another file of the pack", async (t) => {
  const to = (location) => (_request, response) => response.writeHead(302, { Location: location }).end();
  const { read, seen } = await serve(t, {
    [`${BASE}elsewhere.json`]: to("/private.json"),
    [`${BASE}inside.json`]: to(`${BASE}ok.json`),
    [`${BASE}host.json`]: to("http://127.0.0.1:1/x.json"),
    "/private.json": json('{"secret":true}'),
    [`${BASE}ok.json`]: json("{}"),
  });
  for (const path of ["elsewhere.json", "inside.json", "host.json"]) await assert.rejects(read(path), { code: "internal.error" }, path);
  assert.deepEqual(seen, [`${BASE}elsewhere.json`, `${BASE}inside.json`, `${BASE}host.json`]);
});

test("a missing file, a login page instead of the file and a server error each have their code", async (t) => {
  const { read } = await serve(t, {
    [`${BASE}login.json`]: (_request, response) => response.writeHead(200, { "Content-Type": "text/html" }).end("<form>"),
    [`${BASE}login.bin`]: (_request, response) => response.writeHead(200, { "Content-Type": "TEXT/HTML" }).end("<form>"),
    [`${BASE}broken.json`]: (_request, response) => response.writeHead(500, { "Content-Type": "application/json" }).end("{}"),
    [`${BASE}cut.json`]: (_request, response) => (response.writeHead(200, { "Content-Type": "application/json", "Content-Length": "100" }).write("{"), setImmediate(() => response.destroy())),
  });
  await assert.rejects(read("none.json"), { code: "object.unknown" });
  for (const path of ["login.json", "login.bin", "broken.json", "cut.json"]) await assert.rejects(read(path), { code: "internal.error" }, path);
});

test("1 MB comes whole; a file over the limit is refused, with and without a Content-Length", async (t) => {
  const text = JSON.stringify({ entries: Array.from({ length: 1100 }, (_, id) => ({ id, text: "ü".repeat(480) })) });
  const { read } = await serve(t, {
    [`${BASE}big.json`]: json(text),
    [`${BASE}said.bin`]: (_request, response) => response.writeHead(200, { "Content-Type": "application/octet-stream", "Content-Length": String(CONTENT_MAX_BYTES + 1) }).write("x"),
    [`${BASE}unsaid.bin`]: (_request, response) => {
      response.writeHead(200, { "Content-Type": "application/octet-stream" });
      const more = () => {
        while (!response.destroyed && response.write(Buffer.alloc(1 << 20)));
      };
      response.on("drain", more);
      more();
    },
    [`${BASE}most.bin`]: (_request, response) => response.writeHead(200, { "Content-Type": "application/octet-stream" }).end(Buffer.alloc(CONTENT_MAX_BYTES)),
  });
  const bytes = await read("big.json");
  assert.ok(bytes instanceof ArrayBuffer && bytes.byteLength > 1_000_000);
  assert.equal(new TextDecoder().decode(bytes), text);
  for (const path of ["said.bin", "unsaid.bin"]) await assert.rejects(read(path), { code: "payload.too_large" }, path);
  assert.equal((await read("most.bin")).byteLength, CONTENT_MAX_BYTES);
});

test("the packs are the entries the server marked, and only for the sheets of the game's system", () => {
  const entries = [
    entry("saga", { frames_url: "/plugin-frames/saga/1.0.0/" }),
    entry("pack", { content: { title: "Pack" }, base: BASE }),
    entry("other", {}),
    entry("bundled", { content: { title: "No folder" }, base: undefined }),
  ];
  assert.deepEqual(contentPacks(entries, "saga"), [pack]);
  for (const system of [null, "", "other", "pack", "nobody"]) assert.equal(contentPacks(entries, system), null);
  assert.deepEqual(contentPacks(entries.slice(0, 1), "saga"), []);
});

/** A channel on a fake frame whose requests are fetched by `fetch`. */
function channelFor({ content, fetch: fetchFile = async () => assert.fail("fetched") }) {
  const listeners = new Set();
  const posted = [];
  const contentWindow = { postMessage: (message, origin, transfer) => posted.push({ message, origin, transfer }) };
  const channel = new SheetChannel({
    frame: { contentWindow }, ref, token: null, sandboxed: true, url: "/f/a.html", origins: [], plugin: "saga", sync: null, content, fetch: fetchFile,
    capabilities: () => new Set(), context: () => ({ lang: "en", theme: { skin: "", tokens: {} } }),
    window: {
      location: { origin: "https://table.example", href: PAGE },
      addEventListener: (_type, fn) => listeners.add(fn), removeEventListener: (_type, fn) => listeners.delete(fn),
      setTimeout: () => 0, clearTimeout: () => {},
    },
  });
  const send = (type, payload) => listeners.forEach((fn) => fn({ source: contentWindow, origin: "null", data: { proto: "taflor-sheet", v: 1, type, ...payload } }));
  channel.hello();
  return { channel, posted, send, answered: async () => (await new Promise((resolve) => setTimeout(resolve, 20)), posted.slice(1)) };
}

test("hello says what there is and nothing of where it is; the file is transferred", async () => {
  const asked = [];
  const { posted, send, answered } = channelFor({ content: [pack], fetch: async (url, init) => (asked.push([url, init]), new Response('{"a":1}', { headers: { "Content-Type": "application/json" } })) });
  assert.deepEqual(posted[0].message.caps, ["content"]);
  assert.deepEqual(posted[0].message.content, [{ id: "pack", version: "1.0.0", title: "Pack" }]);
  send("ready", { caps: [] });
  send("content.get", { id: "c1", plugin: "pack", path: "data/a.json", url: "/accounts/", base: "/", credentials: "include" });
  const [answer] = await answered();
  assert.deepEqual([answer.message.type, answer.message.re, answer.message.plugin, answer.message.path], ["content.get.result", "c1", "pack", "data/a.json"]);
  assert.equal(new TextDecoder().decode(answer.message.data), '{"a":1}');
  assert.deepEqual(answer.transfer, [answer.message.data]);
  // What else the page put into the request changes nothing.
  const { signal, ...init } = asked[0][1];
  assert.ok(signal instanceof AbortSignal && !signal.aborted);
  assert.deepEqual([[asked[0][0], init]], [[`https://table.example${BASE}data/a.json?v=abc123abc123`, { credentials: "same-origin", redirect: "error" }]]);
});

test("a frame without packs: hello as before, content.get refused", async () => {
  const { posted, send, answered } = channelFor({ content: null });
  assert.equal("caps" in posted[0].message || "content" in posted[0].message, false);
  send("ready", { caps: [] });
  send("content.get", { id: "c1", plugin: "pack", path: "data/a.json" });
  const [answer] = await answered();
  assert.deepEqual([answer.message.type, answer.message.code], ["error", "capability.missing"]);
});

test("before ready nothing is fetched, and a page that reloaded gets no answer meant for the old one", async () => {
  let release;
  const { channel, send, answered } = channelFor({ content: [pack], fetch: () => new Promise((resolve) => (release = () => resolve(new Response("{}", { headers: { "Content-Type": "application/json" } })))) });
  send("content.get", { id: "early", plugin: "pack", path: "a.json" });
  assert.equal(release, undefined);
  send("ready", { caps: [] });
  send("content.get", { id: "old", plugin: "pack", path: "a.json" });
  channel.hello();
  send("ready", { caps: [] });
  release();
  assert.deepEqual((await answered()).map(({ message }) => message.type), ["hello"]);
});

/** A `fetch` that answers when the test says so, and rejects when its signal aborts. */
function heldFetch() {
  const calls = [];
  const fetchFile = (url, { signal }) => new Promise((resolve, reject) => {
    const call = { path: new URL(url).pathname.slice(BASE.length), signal, open: true };
    const settle = (fn) => (value) => ((call.open = false), fn(value));
    call.answer = (status = 200) => settle(resolve)(new Response("{}", { status, headers: { "Content-Type": "application/json" } }));
    signal.addEventListener("abort", () => settle(reject)(signal.reason), { once: true });
    calls.push(call);
  });
  return { calls, fetch: fetchFile, open: () => calls.filter((call) => call.open).map((call) => call.path) };
}
const tick = () => new Promise((resolve) => setTimeout(resolve, 5));

test("two files at a time, the rest in order; the next starts after a success and after a refusal", async () => {
  const held = heldFetch();
  const { send, answered } = channelFor({ content: [pack], fetch: held.fetch });
  send("ready", { caps: [] });
  for (let i = 0; i < 6; i++) send("content.get", { id: `c${i}`, plugin: "pack", path: `${i}.json` });
  await tick();
  assert.equal(CONTENT_PARALLEL, 2);
  assert.deepEqual(held.open(), ["0.json", "1.json"]);
  held.calls[1].answer();
  await tick();
  assert.deepEqual(held.open(), ["0.json", "2.json"]);
  held.calls[0].answer(404);
  await tick();
  assert.deepEqual(held.open(), ["2.json", "3.json"]);
  for (let i = 2; i < 6; i++) {
    held.calls[i].answer();
    await tick();
    assert.ok(held.open().length <= CONTENT_PARALLEL);
  }
  assert.deepEqual((await answered()).map(({ message }) => [message.re, message.code ?? "ok"]),
    [["c1", "ok"], ["c0", "object.unknown"], ["c2", "ok"], ["c3", "ok"], ["c4", "ok"], ["c5", "ok"]]);
  // All places are free again.
  for (const id of ["x", "y", "z"]) send("content.get", { id, plugin: "pack", path: `${id}.json` });
  await tick();
  assert.deepEqual(held.open(), ["x.json", "y.json"]);
});

test("beyond the line's end a request is refused at once, and the ones in line are still answered", async () => {
  const held = heldFetch();
  const { send, answered } = channelFor({ content: [pack], fetch: held.fetch });
  send("ready", { caps: [] });
  const most = CONTENT_PARALLEL + CONTENT_WAITING_MAX;
  for (let i = 0; i < most + 3; i++) send("content.get", { id: `c${i}`, plugin: "pack", path: `${i}.json` });
  assert.deepEqual((await answered()).map(({ message }) => [message.re, message.code]),
    [0, 1, 2].map((i) => [`c${most + i}`, "rate.limited"]));
  for (let i = 0; i < most; i++) {
    held.calls[i].answer();
    while (held.calls.length < Math.min(most, i + 3)) await tick();
  }
  assert.equal((await answered()).filter(({ message }) => message.type === "content.get.result").length, most);
  assert.equal(held.calls.length, most);
});

test("closing the frame aborts what runs and starts nothing more", async () => {
  const held = heldFetch();
  const { channel, send, answered } = channelFor({ content: [pack], fetch: held.fetch });
  send("ready", { caps: [] });
  for (let i = 0; i < 20; i++) send("content.get", { id: `c${i}`, plugin: "pack", path: `${i}.json` });
  await tick();
  channel.dispose();
  assert.deepEqual(await answered(), []);
  assert.deepEqual(held.calls.map((call) => [call.path, call.signal.aborted]), [["0.json", true], ["1.json", true]]);
});

test("a page that reloads starts with a free line, and the old page's downloads end", async () => {
  const held = heldFetch();
  const { channel, send, answered } = channelFor({ content: [pack], fetch: held.fetch });
  send("ready", { caps: [] });
  for (let i = 0; i < 20; i++) send("content.get", { id: `old${i}`, plugin: "pack", path: `old${i}.json` });
  await tick();
  channel.hello();
  send("ready", { caps: [] });
  for (let i = 0; i < 3; i++) send("content.get", { id: `new${i}`, plugin: "pack", path: `new${i}.json` });
  await tick();
  assert.deepEqual(held.calls.map((call) => call.path), ["old0.json", "old1.json", "new0.json", "new1.json"]);
  assert.deepEqual(held.open(), ["new0.json", "new1.json"]);
  held.calls[2].answer();
  await tick();
  assert.deepEqual(held.open(), ["new1.json", "new2.json"]);
  assert.deepEqual((await answered()).map(({ message }) => message.re ?? message.type), ["hello", "new0"]);
});

test("an abort ends the body of a file that is coming in, too", async (t) => {
  let gone;
  const closed = new Promise((resolve) => (gone = resolve));
  const { page } = await serve(t, {
    [`${BASE}slow.json`]: (_request, response) => {
      response.on("close", gone);
      response.writeHead(200, { "Content-Type": "application/json" }).write("{");
    },
  });
  const abort = new AbortController();
  const reading = readContent([pack], { plugin: "pack", path: "slow.json" }, { page, signal: abort.signal, fetch: async (url, init) => {
    const response = await fetch(url, init);
    setTimeout(() => abort.abort(), 20);
    return response;
  } });
  await assert.rejects(reading, { code: "internal.error" });
  await closed;
});
