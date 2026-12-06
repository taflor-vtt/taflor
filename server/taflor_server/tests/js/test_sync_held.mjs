// The table's socket opens while the plugins load (SPEC §7.4): the client keeps what the socket
// brings until the table starts, then acts on it in order, so the table and the plugins see the
// same messages and statuses as if the socket had opened after the loader. The reconnect after a
// held connection is an ordinary one.
import assert from "node:assert/strict";
import test from "node:test";

/** Just enough DOM for Table.js to load (its module graph builds nothing at import). */
class Element {
  constructor(tag = "div") {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.style = { setProperty() {}, removeProperty() {} };
    const classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => classes.add(name)),
      remove: (...names) => names.forEach((name) => classes.delete(name)),
      contains: (name) => classes.has(name),
      toggle: (name, on = !classes.has(name)) => (on ? classes.add(name) : classes.delete(name), on),
    };
    this.textContent = "";
  }
  append(...children) { this.children.push(...children); }
  setAttribute(key, value) { this.attributes[key] = value; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  addEventListener() {}
  remove() {}
}

// Timers by hand: a test runs what falls due.
let nextTimer = 0;
const timers = new Map();
function runTimers() {
  const due = [...timers.values()];
  timers.clear();
  for (const callback of due) callback();
}
globalThis.window ??= {};
Object.assign(globalThis.window, {
  setTimeout: (callback) => {
    timers.set(++nextTimer, callback);
    return nextTimer;
  },
  clearTimeout: (id) => timers.delete(id),
  addEventListener() {},
  removeEventListener() {},
  location: { protocol: "https:", host: "example.test", href: "https://example.test/table/5/", search: "" },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
});
globalThis.document ??= {};
Object.assign(globalThis.document, {
  documentElement: { lang: "en" },
  visibilityState: "visible",
  addEventListener() {},
  removeEventListener() {},
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
});

/** The sockets the clients opened; a test plays the server on them. */
const sockets = [];
globalThis.WebSocket = class {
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
};

const { PROTOCOL_VERSION } = await import("../../static/table/js/protocolVersion.js");
const { serverClock } = await import("../../static/table/js/ServerClock.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");
const { startTable } = await import("../../static/table/js/bootstrap.js");
const { Table } = await import("../../static/table/js/Table.js");

const PROTOCOL = { type: "protocol", version: PROTOCOL_VERSION };
const STATE = { type: "state", server_time: 0, objects: [] };

/** A client and everything it told its listeners, in one list. */
function client() {
  const sync = new SyncClient({ ws_url: "wss://example.test/ws/table/5/" });
  /** @type {string[]} */
  const seen = [];
  sync.on("status", (status) => seen.push(`status:${status}`));
  sync.on("protocol", ({ matches }) => seen.push(`protocol:${matches}`));
  sync.on("message", (message) => seen.push(message.type));
  return { sync, seen };
}

/**
 * The table's start as main.js does it, with the real `Table.connectEarly`, `Table.start` and
 * `startTable` on a table that has only what they touch.
 * @param {SyncClient} sync
 * @param {string} [role]
 */
function table(sync, role = "player") {
  const calls = [];
  const self = Object.create(Table.prototype);
  Object.assign(self, {
    sync,
    access: { role },
    viewport: { focus: () => calls.push("focus") },
    skin: { settle: () => calls.push("skin") },
    _applyAccess: () => calls.push("access"),
    denyAccess: () => calls.push("denied"),
  });
  return { table: self, calls };
}

test("a held socket tells nothing and sends nothing until release, then all of it in order", () => {
  const { sync, seen } = client();
  sync.connect({ held: true });
  const socket = sockets.at(-1);
  assert.ok(sync.held);
  socket.open();
  socket.receive(PROTOCOL);
  const arrival = Date.now();
  socket.receive({ ...STATE, server_time: arrival + 60_000 });
  socket.receive({ type: "presence", people: [] });
  // Made meanwhile: queued as if no socket were open, a plugin error kept by its reporter.
  sync.update("t1", { x: 5 });
  assert.equal(sync.reportPluginError({ plugin: "dice", where: "activate" }), false);
  assert.deepEqual(seen, []);
  assert.deepEqual(socket.sent, []);
  assert.equal(sync.queuedCount, 1);

  sync.release();
  assert.ok(!sync.held);
  assert.deepEqual(seen, ["status:connecting", "status:open", "protocol:true", "state", "presence"]);
  // After the state: the first heartbeat, then what was queued, as after any connect.
  assert.deepEqual(socket.sent.map((message) => message.type), ["presence.ping", "object.update"]);
  assert.equal(sync.queuedCount, 0);
  // The clock offset counts from the state's arrival, not from the release.
  assert.ok(Math.abs(serverClock.now() - (Date.now() + 60_000)) < 1000);

  // From now on at once.
  socket.receive({ type: "presence", people: [] });
  assert.equal(seen.at(-1), "presence");
  sync.update("t1", { x: 6 });
  assert.deepEqual(socket.sent.at(-1), { type: "object.update", id: "t1", patch: { x: 6 } });
});

test("a socket closed while held reconnects at release, and the new one is not held", () => {
  timers.clear();
  const { sync, seen } = client();
  sync.connect({ held: true });
  const first = sockets.at(-1);
  first.open();
  first.end(1006);
  assert.equal(timers.size, 0, "no reconnect while held");
  sync.release();
  assert.deepEqual(seen, ["status:connecting", "status:open", "status:closed"]);
  assert.equal(timers.size, 1);
  runTimers();
  const second = sockets.at(-1);
  assert.notEqual(second, first);
  assert.ok(!sync.held);
  second.open();
  second.receive(PROTOCOL);
  second.receive(STATE);
  assert.deepEqual(seen.slice(3), ["status:connecting", "status:open", "protocol:true", "state"]);
});

test("the reconnect of a connection that was never held is unchanged", () => {
  timers.clear();
  const { sync, seen } = client();
  sync.connect();
  const first = sockets.at(-1);
  first.open();
  first.receive(PROTOCOL);
  first.receive(STATE);
  first.end(1006);
  assert.equal(timers.size, 1);
  runTimers();
  const second = sockets.at(-1);
  second.open();
  second.receive(PROTOCOL);
  second.receive(STATE);
  assert.deepEqual(seen, [
    "status:connecting", "status:open", "protocol:true", "state", "status:closed",
    "status:connecting", "status:open", "protocol:true", "state",
  ]);
});

test("a held 4403 or another protocol version ends the connection only at release", () => {
  {
    const { sync, seen } = client();
    sync.connect({ held: true });
    sockets.at(-1).end(4403);
    assert.ok(!sync.denied);
    sync.release();
    assert.ok(sync.denied);
    assert.deepEqual(seen, ["status:connecting", "status:denied"]);
  }
  {
    const { sync, seen } = client();
    sync.connect({ held: true });
    const socket = sockets.at(-1);
    socket.open();
    socket.receive({ type: "protocol", version: PROTOCOL_VERSION + 1 });
    socket.receive(STATE);
    sync.release();
    // Nothing of that server is applied, as without holding.
    assert.ok(sync.outdated);
    assert.deepEqual(seen, ["status:connecting", "status:open", "status:outdated", "protocol:false"]);
  }
});

test("an event that fails at release doesn't keep the later ones from the table", () => {
  const { sync, seen } = client();
  const errors = [];
  const reportError = globalThis.reportError;
  const update = serverClock.update;
  globalThis.reportError = (error) => errors.push(error.message);
  // The client's own handling of the state fails (its listeners' errors stay in the Emitter).
  serverClock.update = () => {
    throw new Error("broken clock");
  };
  try {
    sync.connect({ held: true });
    const socket = sockets.at(-1);
    socket.open();
    socket.receive(STATE);
    socket.receive({ type: "presence", people: [] });
    sync.release();
  } finally {
    globalThis.reportError = reportError;
    serverClock.update = update;
  }
  assert.deepEqual(errors, ["broken clock"]);
  assert.deepEqual(seen, ["status:connecting", "status:open", "presence"]);
});

test("the table opens its socket while the plugins load and takes its messages once they started", async () => {
  const { sync, seen } = client();
  const { table: page, calls } = table(sync);
  /** @type {(value?: unknown) => void} */
  let pluginsStarted = () => {};
  const plugins = new Promise((resolve) => (pluginsStarted = resolve));
  const opened = sockets.length;
  page.connectEarly();
  startTable(/** @type {any} */ ({}), page, {}, plugins);
  assert.equal(sockets.length, opened + 1, "the socket opens before the plugins started");
  const socket = sockets.at(-1);
  socket.open();
  socket.receive(PROTOCOL);
  socket.receive(STATE);
  socket.receive({ type: "object.upserted", object: { id: "a" } });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(seen, [], "nothing reaches the table before the plugins started");
  assert.deepEqual(calls, []);

  pluginsStarted();
  await plugins;
  await new Promise((resolve) => setImmediate(resolve));
  // The access is applied before the first status, as when start() opened the socket itself.
  assert.deepEqual(calls, ["skin", "access", "focus"]);
  assert.deepEqual(seen, ["status:connecting", "status:open", "protocol:true", "state", "object.upserted"]);
  assert.equal(sockets.length, opened + 1, "no second socket");
});

test("without access the table opens no socket, early or late", () => {
  const { sync } = client();
  const { table: page, calls } = table(sync, "denied");
  const opened = sockets.length;
  page.connectEarly();
  page.start();
  assert.equal(sockets.length, opened);
  assert.deepEqual(calls, ["denied"]);
});

test("a table without plugins connects at start as before", () => {
  const { sync, seen } = client();
  const { table: page, calls } = table(sync);
  startTable(/** @type {any} */ ({}), page, {});
  assert.ok(!sync.held);
  assert.deepEqual(calls, ["skin", "access", "focus"]);
  assert.deepEqual(seen, ["status:connecting"]);
});
