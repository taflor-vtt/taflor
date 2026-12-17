// A connection that dies without a close (SyncClient, SPEC §6.3): nothing closes the socket, so the
// table pings and takes silence for the end. A busy page, a hidden or sleeping tab and a slow server
// are no reason to hang up. The clock here is the test's own.
import assert from "node:assert/strict";
import test from "node:test";

let now = 0;
let nextTimer = 0;
const timers = new Map();
globalThis.window ??= /** @type {any} */ ({});
Object.assign(globalThis.window, {
  setTimeout: (callback, ms) => (timers.set(++nextTimer, { callback, at: now + ms }), nextTimer),
  clearTimeout: (id) => timers.delete(id),
  location: { protocol: "https:", host: "example.test" },
});
Object.defineProperty(globalThis, "performance", { value: { now: () => now } });
globalThis.document ??= /** @type {any} */ ({});
Object.assign(globalThis.document, { visibilityState: "visible", addEventListener() {} });

/** Run what is due, in order. `every`: a hidden tab's timers run only at these times (ms). */
function pass(ms, every = 1) {
  const end = now + ms;
  const due = (timer) => Math.ceil(timer.at / every) * every;
  for (;;) {
    const [id, timer] = [...timers].sort((a, b) => due(a[1]) - due(b[1]))[0] ?? [];
    if (!timer || due(timer) > end) break;
    now = Math.max(now, due(timer));
    timers.delete(id);
    timer.callback();
  }
  now = end;
}

/** The page is blocked, or asleep, for `ms`: afterwards the timers run before the messages. */
function block(ms) {
  now += ms;
  const late = [...timers].filter(([, timer]) => timer.at <= now).sort((a, b) => a[1].at - b[1].at);
  for (const [id, timer] of late) if (timers.delete(id)) timer.callback();
}

const sockets = [];
globalThis.WebSocket = /** @type {any} */ (class {
  static OPEN = 1;
  constructor() {
    this.readyState = 0;
    this.sent = [];
    this.listeners = {};
    /** How the server answers a ping: after this many ms, null for a dead line. */
    this.delay = 20;
    this.pingAt = -Infinity;
    this.dropped = 0;
    this.stillUntil = 0;
    sockets.push(this);
  }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  send(text) {
    const message = JSON.parse(text);
    this.sent.push({ ...message, at: now });
    if (message.type !== "presence.ping" || this.delay === null) return;
    if (now < this.stillUntil) window.setTimeout(() => this.ping(message), this.stillUntil - now);
    else this.ping(message);
  }
  /** As the server: a ping within 5 s of the last one it answered is dropped. */
  ping(message) {
    if (now - this.pingAt < 5000) {
      this.dropped += 1;
      return;
    }
    this.pingAt = now;
    window.setTimeout(() => this.receive({ type: "presence.pong", t: message.t }), this.delay);
  }
  /** The server answers nothing for `ms`, and then what has come meanwhile. */
  still(ms) { this.stillUntil = now + ms; }
  // On a dead line the close event comes much later, if at all.
  close() { this.readyState = 2; }
  receive(message) { if (this.readyState === 1) this.listeners.message({ data: JSON.stringify(message) }); }
  end(code = 1006) {
    this.readyState = 3;
    this.listeners.close({ code });
  }
  get pings() { return this.sent.filter((message) => message.type === "presence.ping").length; }
});

const { PROTOCOL_VERSION } = await import("../../static/table/js/protocolVersion.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");

const turn = () => new Promise((resolve) => setImmediate(resolve));

/** A table with an open connection, its heartbeats running. */
function connected({ hidden = false } = {}) {
  timers.clear();
  document.visibilityState = hidden ? "hidden" : "visible";
  const sync = new SyncClient({ ws_url: "/ws/table/5/" });
  const status = [];
  sync.on("status", (value) => status.push(value));
  sync.connect();
  const socket = sockets.at(-1);
  socket.readyState = 1;
  socket.listeners.open({});
  socket.receive({ type: "protocol", version: PROTOCOL_VERSION });
  socket.receive({ type: "state", server_time: 0 });
  pass(100);
  return { sync, socket, status };
}

/** A sheet's roll, and what became of it. */
function roll(sync) {
  const seen = { state: "waiting", at: 0 };
  sync.request({ type: "roll", expression: "2d6" }, { timeout: 120_000 }).then(
    () => Object.assign(seen, { state: "answered", at: now }),
    (error) => Object.assign(seen, { state: error.message, at: now }),
  );
  return seen;
}

test("a dead line ends the wait of a roll, and the table connects again", async () => {
  const { sync, socket, status } = connected();
  pass(30_000);
  socket.delay = null;
  const start = now;
  const seen = roll(sync);
  while (status.at(-1) === "open" && now < start + 120_000) pass(1000);
  await turn();
  assert.equal(seen.state, "the connection closed");
  assert.ok(now - start <= 38_000, `after ${now - start} ms`);
  assert.equal(status.at(-1), "closed");
  pass(1000);
  assert.equal(sockets.at(-1) === socket, false);
  assert.equal(status.at(-1), "connecting");
  // The dead socket's own close, which comes late, changes nothing for the new one.
  const next = sync.socket;
  socket.end();
  assert.equal(sync.socket, next);
  assert.equal(status.at(-1), "connecting");
});

test("a dead line is found without a request too, by the heartbeat", () => {
  const { socket, status } = connected();
  pass(30_000);
  socket.delay = null;
  pass(37_100);
  assert.ok(status.includes("closed"));
});

test("a closed connection ends the wait at once", async () => {
  const { sync, socket, status } = connected();
  const seen = roll(sync);
  pass(6000);
  socket.delay = null;
  // While a ping waits for its answer.
  sync._ping();
  assert.ok(sync._silenceTimer);
  socket.end();
  await turn();
  assert.deepEqual(seen, { state: "the connection closed", at: now });
  assert.equal(status.at(-1), "closed");
  // Nothing of the old connection's wait is left: only the reconnect.
  assert.equal(timers.size, 1);
  pass(1000);
  // The next connection's first heartbeat goes out with its state, however late the last answer was.
  const next = sockets.at(-1);
  next.readyState = 1;
  next.listeners.open({});
  next.receive({ type: "state", server_time: 0 });
  assert.equal(next.pings, 1);
});

test("in a hidden tab a waiting roll asks for itself, not at the next heartbeat", async () => {
  const { sync, socket, status } = connected({ hidden: true });
  socket.delay = null;
  const seen = roll(sync);
  pass(38_000);
  await turn();
  assert.equal(seen.state, "the connection closed");
  assert.ok(status.includes("closed"));
});

test("an answered request leaves no ping behind", async () => {
  const { sync, socket } = connected({ hidden: true });
  const seen = roll(sync);
  const { request } = socket.sent.at(-1);
  socket.receive({ type: "dice.rolled", request });
  await turn();
  assert.equal(seen.state, "answered");
  const before = socket.pings;
  pass(50_000);
  assert.equal(socket.pings, before);
});

test("a healthy line stays, also when a hidden tab's timers run once a minute", () => {
  for (const [hidden, every] of /** @type {[boolean, number][]} */ ([[false, 1], [true, 1000], [true, 60_000]])) {
    const { socket, status } = connected({ hidden });
    for (let n = 0; n < 100; n += 1) {
      // Only the tab's timers are late, the messages aren't.
      pass(60_000, every);
      socket.receive({ type: "presence" });
    }
    assert.equal(status.at(-1), "open", `every ${every} ms`);
  }
});

test("no ping follows an answered one within 5 s, where the server would drop it", () => {
  const { sync, socket, status } = connected({ hidden: true });
  // The heartbeat after a minute, then the roll's own 2 s later.
  pass(46_900);
  roll(sync);
  pass(45_000);
  assert.equal(socket.dropped, 0);
  assert.equal(status.at(-1), "open");
  assert.ok(socket.pings >= 3);
});

test("a server that stands still has at least 20 s, whenever it starts to", () => {
  let least = Infinity;
  // The roll's own ping may come at any time after a heartbeat's answer.
  for (const before of [0, 7_000, 9_000]) {
    for (let offset = 0; offset < 45_000; offset += 250) {
      const { sync, socket, status } = connected();
      pass(before);
      roll(sync);
      pass(offset);
      const start = now;
      socket.still(120_000);
      while (status.at(-1) === "open" && now < start + 60_000) pass(100);
      least = Math.min(least, now - start);
      assert.ok(now - start <= 38_000, `found after ${now - start} ms`);
    }
  }
  assert.ok(least >= 20_000, `given up after ${least} ms`);
});

test("a page that was busy, or a laptop that slept, reads its messages before it hangs up", () => {
  for (const before of [0, 9_000, 11_000, 19_000]) {
    const { sync, socket, status } = connected();
    pass(30_000);
    socket.delay = null;
    sync._ping();
    pass(before);
    // The answer comes while nothing runs: the timers are first, then the message.
    block(3_600_000);
    assert.equal(status.at(-1), "open", `asleep after ${before} ms`);
    socket.receive({ type: "presence" });
    socket.delay = 20;
    pass(120_000);
    assert.equal(status.at(-1), "open", `awake, asleep after ${before} ms`);
  }
});

test("a server that takes 20 s for everything is slow, not dead", async () => {
  const { sync, socket, status } = connected();
  pass(30_000);
  socket.delay = 20_000;
  const seen = roll(sync);
  const { request } = socket.sent.at(-1);
  pass(60_000);
  assert.equal(status.at(-1), "open");
  socket.receive({ type: "dice.rolled", request });
  await turn();
  assert.equal(seen.state, "answered");
});

test("before the server's state nothing counts as silence: a slow start isn't cut off again and again", () => {
  timers.clear();
  const sync = new SyncClient({ ws_url: "/ws/table/5/" });
  sync.connect();
  const socket = sockets.at(-1);
  socket.readyState = 1;
  socket.listeners.open({});
  pass(300_000);
  assert.equal(sync.socket, socket);
});
