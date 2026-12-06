// A browser of the perf tools, kept to itself: one temporary dir with its profile, HOME, TMPDIR
// and runtime dir; an environment without the user's desktop session (no session bus, not even
// through $XDG_RUNTIME_DIR/bus, no display unless the caller gives its own (xvfb.mjs), no user dirs
// such as ~/.pki); its own process group.
// On exit the whole group is killed before the dir goes, so no helper process writes the profile
// back and nothing is left in /tmp.
//
//   const box = sandbox("t24-perf-");
//   const browser = box.spawn("/usr/bin/chromium", [`--user-data-dir=${box.profile}`, ...]);
//   process.on("exit", box.cleanup);
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

/** Waits ms without giving up the thread (for the synchronous exit handler). */
const pause = (ms) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);

/** @param {string} prefix  of the dir in $TMPDIR, e.g. "t24-perf-" */
export function sandbox(prefix) {
  const root = mkdtempSync(path.join(tmpdir(), prefix));
  const dir = (name) => {
    const at = path.join(root, name);
    mkdirSync(at, { recursive: true, mode: 0o700 });
    return at;
  };
  const home = dir("home");
  // Chrome puts its singleton socket in $TMPDIR/org.chromium.Chromium.XXXXXX/SingletonSocket,
  // and a unix socket path has at most 107 bytes. Under a deep $TMPDIR (the gate's nested work
  // dirs) <root>/tmp is too long and Chrome would not start; the browser's TMPDIR is then a short
  // dir of its own in /tmp, removed with the rest.
  const ownTmp = path.join(root, "tmp");
  const browserTmp = ownTmp.length <= 48 ? dir("tmp") : mkdtempSync("/tmp/t24-tmp-");
  const env = {
    PATH: process.env.PATH || "/usr/local/bin:/usr/bin:/bin",
    LANG: process.env.LANG || "C.UTF-8",
    ...(process.env.TZ ? { TZ: process.env.TZ } : {}),
    HOME: home,
    TMPDIR: browserTmp,
    XDG_RUNTIME_DIR: dir("run"),
    XDG_CONFIG_HOME: path.join(home, ".config"),
    XDG_CACHE_HOME: path.join(home, ".cache"),
    XDG_DATA_HOME: path.join(home, ".local", "share"),
    // "disabled:" rather than unset: unset, libdbus and GDBus fall back to $XDG_RUNTIME_DIR/bus.
    DBUS_SESSION_BUS_ADDRESS: "disabled:",
  };
  /** @type {import("node:child_process").ChildProcess | null} */
  let child = null;
  const profile = dir("profile");
  return {
    root,
    profile,
    env,
    /**
     * Starts the browser in its own process group with the sandbox's environment, plus `extra`
     * (a private display: DISPLAY, XAUTHORITY).
     */
    spawn(command, args, extra = {}) {
      child = spawn(command, args, { stdio: "ignore", env: { ...env, ...extra }, detached: true });
      return child;
    },
    /** Kills the browser's process group, then removes the dir (synchronous, for "exit"). */
    cleanup() {
      if (child?.pid) {
        try {
          process.kill(-child.pid, "SIGKILL");
        } catch {
          // The group is gone already.
        }
      }
      for (const at of browserTmp === ownTmp ? [root] : [browserTmp, root]) {
        for (let attempt = 0; attempt < 20; attempt++) {
          rmSync(at, { recursive: true, force: true, maxRetries: 3, retryDelay: 50 });
          if (!existsSync(at)) break;
          pause(50);
        }
      }
    },
  };
}
