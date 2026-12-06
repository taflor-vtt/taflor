// A private X server for a perf tool's browser (ffperf.mjs --xvfb): Xvfb on a display number it
// picks itself (-displayfd), so the browser runs headful with the GL a window gets (Mesa), where
// headless Firefox has no WebGL at all.
//
//   const x = await startXvfb({ dir: box.root, width: 1920, height: 1080 });
//   box.spawn("firefox", [...], x.env);   // DISPLAY and XAUTHORITY
//   process.on("exit", x.stop);
//
// The server takes only clients with the cookie in <dir>/Xauthority (a random one per start) and
// listens on neither TCP nor a socket file: on Linux only on the abstract socket, so nothing is
// made in /tmp/.X11-unix. What stays outside <dir> is Xvfb's lock file /tmp/.X<n>-lock, which
// Xvfb removes when it ends on SIGTERM. stop() sends that, kills it after 3 s, and then removes a
// lock file still holding its pid. Xvfb stays in the caller's process group, so a signal to the
// group (ab.mjs stopping a tool) takes it too.
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";

/** Waits ms without giving up the thread (for the synchronous exit handler). */
const pause = (ms) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);

/**
 * One Xauthority entry for any host and display (FamilyWild, empty display number): the
 * MIT-MAGIC-COOKIE-1 `cookie`. Xvfb's -auth adds every cookie of the file, whatever its display,
 * and libXau gives a client the entry for any display, so it can be written before the display
 * number is known.
 */
export function xauthority(cookie) {
  const field = (value) => {
    const bytes = Buffer.from(value);
    const length = Buffer.alloc(2);
    length.writeUInt16BE(bytes.length);
    return Buffer.concat([length, bytes]);
  };
  const family = Buffer.alloc(2);
  family.writeUInt16BE(0xffff);
  return Buffer.concat([family, field(""), field(""), field("MIT-MAGIC-COOKIE-1"), field(cookie)]);
}

/** Xvfb's arguments: the display number to fd `fd`, one screen, cookie auth, no TCP, no socket file. */
export function xvfbArgs({ fd, width, height, auth }) {
  return ["-displayfd", String(fd), "-screen", "0", `${width}x${height}x24`, "-auth", auth, "-nolisten", "tcp", "-nolisten", "unix", "-noreset"];
}

/** The display number Xvfb wrote to its -displayfd, once its line is complete; else null. */
export function parseDisplay(text) {
  const match = /^(\d+)\n/.exec(text);
  return match ? Number(match[1]) : null;
}

/** Whether process `pid` has ended (gone, or a zombie nobody reaped yet). */
function ended(pid) {
  try {
    const stat = readFileSync(`/proc/${pid}/stat`, "utf8");
    return stat.slice(stat.lastIndexOf(")") + 2).startsWith("Z");
  } catch {
    return true;
  }
}

/**
 * Starts Xvfb; resolves once it serves a display: {display, env, pid, stop}. Rejects with Xvfb's
 * own words when it ends or stays silent for `timeout` ms. `command` and `lockDir` are for tests.
 */
export function startXvfb({ dir, width, height, timeout = 15000, command = "Xvfb", lockDir = "/tmp" }) {
  const auth = path.join(dir, "Xauthority");
  writeFileSync(auth, xauthority(randomBytes(16)), { mode: 0o600 });
  const child = spawn(command, xvfbArgs({ fd: 3, width, height, auth }), {
    stdio: ["ignore", "ignore", "pipe", "pipe"],
    // Nothing of the desktop session: no bus, no display of its own.
    env: { PATH: process.env.PATH || "/usr/local/bin:/usr/bin:/bin", LANG: process.env.LANG || "C.UTF-8" },
  });
  let said = "";
  child.stderr.on("data", (chunk) => (said = (said + chunk).slice(-2000)));
  let number = null;
  const stop = () => {
    if (!child.pid) return;
    try {
      process.kill(child.pid, "SIGTERM");
    } catch {}
    for (let i = 0; i < 60 && !ended(child.pid); i++) pause(50);
    if (!ended(child.pid)) {
      try {
        process.kill(child.pid, "SIGKILL");
      } catch {}
      for (let i = 0; i < 20 && !ended(child.pid); i++) pause(50);
    }
    // After a SIGKILL the lock file stays: remove it, but only while it names this Xvfb.
    if (number !== null) {
      const lock = path.join(lockDir, `.X${number}-lock`);
      try {
        if (existsSync(lock) && Number(readFileSync(lock, "utf8").trim()) === child.pid) rmSync(lock, { force: true });
      } catch {}
    }
  };
  return new Promise((resolve, reject) => {
    let text = "";
    const fail = (why) => {
      clearTimeout(timer);
      stop();
      reject(new Error(`Xvfb did not start: ${why}${said.trim() ? `\n${said.trim()}` : ""}`));
    };
    const timer = setTimeout(() => fail(`no display after ${timeout} ms`), timeout);
    child.on("error", (error) => fail(error.code === "ENOENT" ? `no ${command} on this host` : error.message));
    child.on("exit", (code, signal) => number === null && fail(`it exited with ${code ?? signal}`));
    child.stdio[3].on("data", (chunk) => {
      text += chunk;
      number = parseDisplay(text);
      if (number === null) return;
      clearTimeout(timer);
      child.stdio[3].destroy();
      resolve({ display: `:${number}`, env: { DISPLAY: `:${number}`, XAUTHORITY: auth }, pid: child.pid, stop });
    });
  });
}
