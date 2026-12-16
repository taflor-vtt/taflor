// The socket's requests with an answer (SyncClient.request, for the sheet protocol and the access
// dialog): the answer that echoes the request tag resolves it, an error too, a closed socket or no
// answer in time rejects it, and nothing goes out on a read-only table.
import assert from "node:assert/strict";
import test from "node:test";

const timers = new Map();
let nextTimer = 0;
globalThis.window ??= /** @type {any} */ ({});
Object.assign(globalThis.window, {
  setTimeout: (callback, ms) => (timers.set(++nextTimer, { callback, ms }), nextTimer),
  clearTimeout: (id) => timers.delete(id),
  setInterval: () => 0,
  clearInterval() {},
  addEventListener() {},
  removeEventListener() {},
  location: { protocol: "https:", host: "example.test", href: "https://example.test/table/5/", search: "" },
});
globalThis.document ??= /** @type {any} */ ({});
Object.assign(globalThis.document, { visibilityState: "visible", addEventListener() {}, removeEventListener() {} });

const sockets = [];
globalThis.WebSocket = /** @type {any} */ (class {
  static OPEN = 1;
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    this.listeners = {};
    sockets.push(this);
  }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  send(text) { this.sent.push(JSON.parse(text)); }
  close() {}
  open() {
    this.readyState = 1;
    this.listeners.open({});
  }
  receive(message) { this.listeners.message({ data: JSON.stringify(message) }); }
  end(code = 1006) {
    this.readyState = 3;
    this.listeners.close({ code });
  }
});

const { PROTOCOL_VERSION } = await import("../../static/table/js/protocolVersion.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");

/** A connected client and its socket. */
function connected() {
  const sync = new SyncClient({ ws_url: "wss://example.test/ws/table/5/" });
  sync.connect();
  const socket = sockets.at(-1);
  socket.open();
  socket.receive({ type: "protocol", version: PROTOCOL_VERSION });
  socket.sent.length = 0;
  return { sync, socket };
}

test("the answer that echoes the tag resolves the request, an error too, which goes nowhere else", async () => {
  const { sync, socket } = connected();
  const seen = [];
  sync.on("message", (message) => seen.push(message.type));
  const got = sync.request({ type: "doc.get", id: "a" });
  const refused = sync.request({ type: "doc.get", id: "b" });
  assert.deepEqual(socket.sent, [{ type: "doc.get", id: "a", request: "q1" }, { type: "doc.get", id: "b", request: "q2" }]);
  socket.receive({ type: "doc.got", request: "other", doc: {} });
  socket.receive({ type: "error", request: "q2", code: "object.unknown", message: "no" });
  socket.receive({ type: "doc.got", request: "q1", doc: { id: "a" } });
  assert.deepEqual(await got, { type: "doc.got", request: "q1", doc: { id: "a" } });
  assert.equal((await refused).code, "object.unknown");
  // The refusal went to its caller only; the table's listeners see the others.
  assert.deepEqual(seen, ["doc.got", "doc.got"]);
  // A tag of the caller's own, once at a time.
  const own = sync.request({ type: "roll", expression: "1d6" }, { request: "r-1" });
  await assert.rejects(sync.request({ type: "roll", expression: "1d6" }, { request: "r-1" }));
  socket.receive({ type: "dice.rolled", request: "r-1" });
  assert.equal((await own).type, "dice.rolled");
});

test("no answer in time, or a closed socket, rejects; a read-only table sends nothing", async () => {
  const { sync, socket } = connected();
  const slow = sync.request({ type: "doc.get", id: "a" }, { timeout: 50 });
  for (const [id, timer] of [...timers]) if (timer.ms === 50) (timers.delete(id), timer.callback());
  await assert.rejects(slow);
  const open = sync.request({ type: "doc.get", id: "b" });
  socket.end();
  await assert.rejects(open);

  const quiet = connected();
  quiet.sync.readOnly = true;
  await assert.rejects(quiet.sync.request({ type: "doc.get", id: "c" }));
  assert.equal(quiet.sync.send({ type: "doc.unsubscribe", request: "q1" }), false);
  assert.deepEqual(quiet.socket.sent, []);
});

test("sendMessage: a namespaced message, on a read-only table too; message.done resolves it with the reply", async () => {
  const { sync, socket } = connected();
  sync.setReadOnly(true);
  const relayed = sync.sendMessage("x.sea-pack.gull-cry", "kraa");
  const command = sync.sendMessage("x.pbta.move", { move: 1 });
  const refused = sync.sendMessage("x.pbta.move", { move: 2 });
  assert.deepEqual(socket.sent, [
    { type: "x.sea-pack.gull-cry", payload: "kraa", request: "q1" },
    { type: "x.pbta.move", payload: { move: 1 }, request: "q2" },
    { type: "x.pbta.move", payload: { move: 2 }, request: "q3" },
  ]);
  socket.receive({ type: "message.done", request: "q1" });
  socket.receive({ type: "message.done", request: "q2", reply: { ok: true } });
  socket.receive({ type: "error", request: "q3", code: "x.pbta.no-move", message: "not now" });
  assert.equal(await relayed, undefined);
  assert.deepEqual(await command, { ok: true });
  await assert.rejects(refused, (/** @type {any} */ error) => error.name === "MessageError" && error.code === "x.pbta.no-move" && error.message === "not now");
  // Not connected: rejected, with no code.
  socket.end();
  await assert.rejects(sync.sendMessage("x.sea-pack.gull-cry", "late"), (/** @type {any} */ error) => error.code === null);
});

test("a subscription without an answer in time is ended: the server may have made it", async () => {
  const { sync, socket } = connected();
  const query = { type: "actor" };
  const fire = () => [...timers.values()].filter((timer) => timer.ms === 15_000).forEach((timer) => timer.callback());
  const lost = sync.request({ type: "doc.subscribe", query });
  const { request } = socket.sent.at(-1);
  fire();
  await assert.rejects(lost);
  assert.deepEqual(socket.sent.at(-1), { type: "doc.unsubscribe", request });
  // One the caller named stands already, and the caller can end it; other requests leave nothing.
  for (const [message, options] of [[{ type: "doc.subscribe", query, cursor: "c" }, { request: "r7" }], [{ type: "doc.get", id: "a" }, {}]]) {
    const unanswered = sync.request(message, options);
    const count = socket.sent.length;
    fire();
    await assert.rejects(unanswered);
    assert.equal(socket.sent.length, count);
  }
});
