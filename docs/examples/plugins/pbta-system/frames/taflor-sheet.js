// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
/**
 * The page's side of the sheet protocol v1 (SPEC §7.14), for authors of sheet pages: copy this
 * file into the plugin's `frames` directory and import it from the page. It has no imports, so
 * it runs in a sandboxed frame as it is.
 *
 * `connectSheet({caps})` waits for the table's `hello` (only from `window.parent`, and only one
 * whose `origin` is the origin it came from), answers `ready` with the events the page handles,
 * and resolves with a `Sheet`. From then on it takes messages only from the parent and that
 * origin, and pairs the page's requests with their answers:
 *
 * ```js
 * import { connectSheet } from "./taflor-sheet.js";
 *
 * const sheet = await connectSheet({ caps: ["refresh", "theme"] });
 * const actor = await sheet.get(sheet.ref.id);              // doc.get
 * sheet.on("refresh", () => reload());
 * // A roll's expression has plain numbers: the page adds what it reads from its actor.
 * const cool = actor.data.stats.cool;
 * const { roll } = await sheet.roll(`2d6${cool < 0 ? "-" : "+"}${Math.abs(cool)}`, { label: "Act under pressure" });
 * ```
 *
 * A refused request rejects with a `SheetError` (`code`, `message`, the codes of §6.3).
 */

const PROTO = "taflor-sheet";
const VERSION = 1;

/** A refusal the table answered a request with. */
export class SheetError extends Error {
  /**
   * @param {string} code
   * @param {string} message
   */
  constructor(code, message) {
    super(message);
    this.name = "SheetError";
    this.code = code;
  }
}

/**
 * @typedef {{provider: string, kind: string, id: string}} SourceRef
 * @typedef {{skin: string, tokens: Record<string, string>}} Theme
 */

/**
 * The page's connection to the table.
 * @typedef {Object} Sheet
 * @property {SourceRef} ref  what the sheet shows
 * @property {string | null} token  the token it was opened for
 * @property {string} lang
 * @property {Theme} theme
 * @property {string} origin  the table's origin
 * @property {(type: string, payload?: Record<string, unknown>) => Promise<Record<string, any>>} request
 *   a request (`roll.request`, `doc.get`, `doc.update`): resolves with the `<type>.result`
 * @property {(type: string, payload?: Record<string, unknown>) => void} send  an event
 *   (`key`, `notice`, `portrait`, `resize`, `open`)
 * @property {(type: string, handler: (message: Record<string, any>) => void) => () => void} on
 *   the table's events (`refresh`, `token.changed`, `theme`, `close`, `auth`)
 * @property {(spec: string, options?: {label?: string, description?: string, context?: Record<string, unknown>, token?: string}) => Promise<Record<string, any>>} roll
 *   `roll.request` for the sheet's actor (and its token, when it was opened for one)
 * @property {(id: string) => Promise<Record<string, any>>} get  `doc.get`: the document
 * @property {(id: string, base: number, patch: Record<string, unknown>[]) => Promise<Record<string, any>>} update
 *   `doc.update`: the document after the patch
 * @property {() => void} disconnect  stop listening
 */

/**
 * Wait for the table's `hello` and answer it.
 * @param {{caps?: string[], window?: Window, timeout?: number}} [options]  `caps`: the table's
 *   events the page handles; `timeout`: how long a request waits for its answer (ms)
 * @returns {Promise<Sheet>}
 */
export function connectSheet({ caps = ["refresh"], window: win = globalThis.window, timeout = 15000 } = {}) {
  const parent = win.parent;
  return new Promise((resolve) => {
    /** @type {Map<string, {resolve: (message: any) => void, reject: (error: Error) => void, timer: any}>} */
    const pending = new Map();
    /** @type {Map<string, Set<(message: Record<string, any>) => void>>} */
    const handlers = new Map();
    /** @type {Sheet | null} */
    let sheet = null;
    let counter = 0;

    /**
     * @param {string} type
     * @param {Record<string, unknown>} payload
     */
    const post = (type, payload) => {
      if (sheet) parent.postMessage({ ...payload, proto: PROTO, v: VERSION, type }, sheet.origin);
    };

    /** @param {MessageEvent} event */
    const listen = (event) => {
      if (event.source !== parent) return;
      const data = event.data;
      if (!data || data.proto !== PROTO || data.v !== VERSION || typeof data.type !== "string") return;
      if (!sheet) {
        if (data.type !== "hello" || !Array.isArray(data.versions) || !data.versions.includes(VERSION)) return;
        // The origin the hello names must be the one it came from.
        if (data.origin !== event.origin) return;
        sheet = makeSheet(data);
        post("ready", { caps });
        resolve(sheet);
        return;
      }
      if (event.origin !== sheet.origin) return;
      if (typeof data.re === "string" && pending.has(data.re)) {
        const waiting = /** @type {any} */ (pending.get(data.re));
        pending.delete(data.re);
        win.clearTimeout(waiting.timer);
        if (data.type === "error") waiting.reject(new SheetError(String(data.code), String(data.message ?? "")));
        else waiting.resolve(data);
        return;
      }
      for (const handler of handlers.get(data.type) ?? []) handler(data);
    };

    /**
     * @param {Record<string, any>} hello
     * @returns {Sheet}
     */
    const makeSheet = (hello) => {
      /** @type {Sheet} */
      const made = {
        ref: hello.ref,
        token: typeof hello.token === "string" ? hello.token : null,
        lang: hello.lang,
        theme: hello.theme,
        origin: hello.origin,
        request(type, payload = {}) {
          counter += 1;
          const id = `r${counter}`;
          return new Promise((resolveRequest, reject) => {
            const timer = win.setTimeout(() => {
              pending.delete(id);
              reject(new SheetError("internal.error", "the table did not answer"));
            }, timeout);
            pending.set(id, { resolve: resolveRequest, reject, timer });
            post(type, { ...payload, id });
          });
        },
        send(type, payload = {}) {
          post(type, payload);
        },
        on(type, handler) {
          const set = handlers.get(type) ?? new Set();
          handlers.set(type, set);
          set.add(handler);
          return () => set.delete(handler);
        },
        roll(spec, { label = "", description, context, token } = {}) {
          return made.request("roll.request", {
            spec,
            label,
            actorRef: made.ref,
            ...(description !== undefined ? { description } : {}),
            ...(context !== undefined ? { context } : {}),
            ...((token ?? made.token) ? { token: token ?? made.token } : {}),
          });
        },
        async get(id) {
          return (await made.request("doc.get", { doc: id })).doc;
        },
        async update(id, base, patch) {
          return (await made.request("doc.update", { doc: id, base, patch })).doc;
        },
        disconnect() {
          win.removeEventListener("message", listen);
          for (const waiting of pending.values()) {
            win.clearTimeout(waiting.timer);
            waiting.reject(new SheetError("internal.error", "disconnected"));
          }
          pending.clear();
        },
      };
      return made;
    };

    win.addEventListener("message", listen);
  });
}
