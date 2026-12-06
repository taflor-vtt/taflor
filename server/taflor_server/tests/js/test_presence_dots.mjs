// The HUD's presence list (PresenceDots.js): a row's latency is the server's ping time, "measuring…"
// until the first one comes back, and nothing on a table without a socket (the connection status
// "offline": OfflineSync, the dev page, sandbox and demo), where none is ever measured.
import assert from "node:assert/strict";
import test from "node:test";

await import("./dom.mjs");
const { PresenceDots } = await import("../../static/table/js/PresenceDots.js");
const { fakeTable } = await import("./fakes.mjs");

const person = (fields = {}) => ({ key: "u1", user_id: 1, name: "Mara", role: "player", color: null, rtt: null, count: 1, ...fields });
/** The latency text of each row. */
const latencies = (dots) => dots.list.children.map((row) => row.children.find((part) => part.className === "table-presence__latency").textContent);

test("a row shows the latency, measuring… before the first ping, and none without a socket", () => {
  const dots = new PresenceDots(document.createElement("div"));
  dots.set([person({ rtt: 40 }), person({ key: "u2", user_id: 2 })], "u1");
  assert.deepEqual(latencies(dots), ["40 ms", "measuring…"]);
  dots.local = true;
  dots.set([person()], "u1");
  assert.deepEqual(latencies(dots), [""]);
});

test("the table marks the list local while its sync is offline", () => {
  const dots = new PresenceDots(document.createElement("div"));
  const table = fakeTable({ hud: { setStatus() {}, presence: dots } });
  table._onSyncStatus("offline");
  assert.equal(dots.local, true);
  for (const status of ["connecting", "open", "closed"]) {
    table._onSyncStatus(status);
    assert.equal(dots.local, false, status);
  }
});
