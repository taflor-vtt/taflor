// xvfb.mjs (tools/perf, the private X server of ffperf.mjs --xvfb) and sandbox.mjs's display
// environment. A stand-in for Xvfb plays its part (the display number on -displayfd, the lock
// file), so no X server runs.
import assert from "node:assert/strict";
import { chmodSync, existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";

import { sandbox } from "../../tools/perf/sandbox.mjs";
import { parseDisplay, startXvfb, xauthority, xvfbArgs } from "../../tools/perf/xvfb.mjs";

/** Reads the entries of an Xauthority file. */
function readXauthority(bytes) {
  const entries = [];
  let at = 0;
  const field = () => {
    const length = bytes.readUInt16BE(at);
    const value = bytes.subarray(at + 2, at + 2 + length);
    at += 2 + length;
    return value;
  };
  while (at < bytes.length) {
    const family = bytes.readUInt16BE(at);
    at += 2;
    entries.push({ family, address: field().toString(), number: field().toString(), name: field().toString(), data: field() });
  }
  return entries;
}

/**
 * A stand-in for Xvfb: `mode` "serve" writes the display number 42 to -displayfd and a lock file
 * with its pid next to the -auth file, then waits; "stubborn" does the same and ignores SIGTERM;
 * "fail" says a fatal error and exits; "silent" only waits.
 */
function fakeXvfb(dir, mode) {
  const script = path.join(dir, "fake-xvfb.mjs");
  writeFileSync(
    script,
    `import { writeFileSync, writeSync } from "node:fs";
import path from "node:path";
const [mode, ...args] = process.argv.slice(2);
const value = (name) => args[args.indexOf(name) + 1];
if (mode === "fail") {
  process.stderr.write("Fatal server error: no screens found\\n");
  process.exit(1);
}
if (mode !== "silent") {
  writeFileSync(path.join(path.dirname(value("-auth")), ".X42-lock"), String(process.pid).padStart(10) + "\\n");
  writeSync(Number(value("-displayfd")), "42\\n");
}
if (mode === "stubborn") process.on("SIGTERM", () => {});
setInterval(() => {}, 1000);
`,
  );
  const command = path.join(dir, `Xvfb-${mode}`);
  writeFileSync(command, `#!/bin/sh\nexec "${process.execPath}" "${script}" ${mode} "$@"\n`);
  chmodSync(command, 0o755);
  return command;
}

/** Whether process `pid` still runs (a zombie counts as ended). */
function running(pid) {
  try {
    const stat = readFileSync(`/proc/${pid}/stat`, "utf8");
    return !stat.slice(stat.lastIndexOf(")") + 2).startsWith("Z");
  } catch {
    return false;
  }
}

/** The pids of all processes. */
function pids() {
  return readdirSync("/proc").filter((name) => /^\d+$/.test(name)).map(Number);
}

/**
 * Whether process `pid` runs the fake Xvfb of `dir`. Other checks on the host run their own fake
 * Xvfb processes at the same time, each from its own scratch dir, so only this test's script counts.
 */
function runsFakeXvfbOf(pid, dir) {
  try {
    return readFileSync(`/proc/${pid}/cmdline`, "utf8").split("\0").includes(path.join(dir, "fake-xvfb.mjs"));
  } catch {
    // It ended in between.
    return false;
  }
}

function scratch(t) {
  const dir = mkdtempSync(path.join(tmpdir(), "test-xvfb-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test("the Xauthority entry matches any host and display", () => {
  const cookie = Buffer.from("00112233445566778899aabbccddeeff", "hex");
  const [entry, ...rest] = readXauthority(xauthority(cookie));
  assert.deepEqual(rest, []);
  assert.equal(entry.family, 0xffff);
  assert.equal(entry.address, "");
  assert.equal(entry.number, "");
  assert.equal(entry.name, "MIT-MAGIC-COOKIE-1");
  assert.deepEqual(entry.data, cookie);
});

test("Xvfb listens on neither TCP nor a socket file and takes the cookie", () => {
  const args = xvfbArgs({ fd: 3, width: 1920, height: 1200, auth: "/x/Xauthority" });
  const after = (name) => args.filter((_, i) => args[i - 1] === name);
  assert.deepEqual(after("-displayfd"), ["3"]);
  assert.deepEqual(after("-screen"), ["0"]);
  assert.ok(args.includes("1920x1200x24"));
  assert.deepEqual(after("-auth"), ["/x/Xauthority"]);
  assert.deepEqual(after("-nolisten").sort(), ["tcp", "unix"]);
  // No display number: -displayfd picks a free one.
  assert.ok(!args.some((arg) => /^:\d+$/.test(arg)));
});

test("the display number counts once its line is complete", () => {
  assert.equal(parseDisplay(""), null);
  assert.equal(parseDisplay("1"), null);
  assert.equal(parseDisplay("12\n"), 12);
  assert.equal(parseDisplay("0\n"), 0);
});

test("startXvfb gives the display and cookie, stop ends it and removes its lock file", async (t) => {
  const dir = scratch(t);
  const x = await startXvfb({ dir, width: 800, height: 600, command: fakeXvfb(dir, "serve"), lockDir: dir });
  assert.equal(x.display, ":42");
  assert.deepEqual(x.env, { DISPLAY: ":42", XAUTHORITY: path.join(dir, "Xauthority") });
  assert.equal(statSync(x.env.XAUTHORITY).mode & 0o777, 0o600);
  const [entry] = readXauthority(readFileSync(x.env.XAUTHORITY));
  assert.equal(entry.data.length, 16);
  assert.ok(running(x.pid));
  // The stand-in dies on SIGTERM without removing its lock file, as Xvfb after a SIGKILL.
  assert.ok(existsSync(path.join(dir, ".X42-lock")));
  x.stop();
  assert.ok(!running(x.pid));
  assert.ok(!existsSync(path.join(dir, ".X42-lock")));
});

test("each start has its own cookie", async (t) => {
  const dir = scratch(t);
  const command = fakeXvfb(dir, "serve");
  const first = await startXvfb({ dir, width: 800, height: 600, command, lockDir: dir });
  const cookie = readXauthority(readFileSync(first.env.XAUTHORITY))[0].data;
  first.stop();
  const second = await startXvfb({ dir, width: 800, height: 600, command, lockDir: dir });
  second.stop();
  assert.notDeepEqual(readXauthority(readFileSync(second.env.XAUTHORITY))[0].data, cookie);
});

test("stop kills an Xvfb that ignores SIGTERM and keeps a lock file of another process", async (t) => {
  const dir = scratch(t);
  const x = await startXvfb({ dir, width: 800, height: 600, command: fakeXvfb(dir, "stubborn"), lockDir: dir });
  const lock = path.join(dir, ".X42-lock");
  writeFileSync(lock, "         1\n");
  x.stop();
  assert.ok(!running(x.pid));
  assert.equal(readFileSync(lock, "utf8"), "         1\n");
});

test("a failing Xvfb rejects with its own words", async (t) => {
  const dir = scratch(t);
  await assert.rejects(startXvfb({ dir, width: 800, height: 600, command: fakeXvfb(dir, "fail"), lockDir: dir }), /exited with 1\nFatal server error: no screens found/);
});

test("a missing or silent Xvfb rejects, and the silent one is stopped", async (t) => {
  const dir = scratch(t);
  await assert.rejects(startXvfb({ dir, width: 800, height: 600, command: path.join(dir, "no-such-xvfb"), lockDir: dir }), /no .*no-such-xvfb on this host/);
  const before = new Set(pids());
  await assert.rejects(startXvfb({ dir, width: 800, height: 600, command: fakeXvfb(dir, "silent"), lockDir: dir, timeout: 300 }), /no display after 300 ms/);
  const left = pids().filter((pid) => !before.has(pid) && running(pid) && runsFakeXvfbOf(pid, dir));
  assert.deepEqual(left, []);
});

test("the sandbox passes a display to the browser, and still no session bus", async (t) => {
  const box = sandbox("test-xvfb-box-");
  t.after(box.cleanup);
  const out = path.join(box.root, "env.json");
  const child = box.spawn(process.execPath, ["-e", "require('fs').writeFileSync(process.argv[1], JSON.stringify(process.env))", out], { DISPLAY: ":42", XAUTHORITY: "/x/Xauthority" });
  await new Promise((resolve) => child.on("exit", resolve));
  const env = JSON.parse(readFileSync(out, "utf8"));
  assert.equal(env.DISPLAY, ":42");
  assert.equal(env.XAUTHORITY, "/x/Xauthority");
  assert.equal(env.DBUS_SESSION_BUS_ADDRESS, "disabled:");
  assert.equal(env.HOME, path.join(box.root, "home"));
  // Without a display given, none.
  const plain = path.join(box.root, "plain.json");
  const second = box.spawn(process.execPath, ["-e", "require('fs').writeFileSync(process.argv[1], JSON.stringify(process.env))", plain]);
  await new Promise((resolve) => second.on("exit", resolve));
  assert.equal(JSON.parse(readFileSync(plain, "utf8")).DISPLAY, undefined);
});
