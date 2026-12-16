// @ts-check
import { ERROR } from "../errorCodes.js";
import { SheetRefusal } from "./refusal.js";

/**
 * The content packs a system's sheet may read through the table (SPEC §7.14, `hello.content` and
 * `content.get`).
 *
 * The sheet is untrusted code in a sandbox, and the table page fetches with the user's session.
 * So a page names a pack the table told it about and a path inside it, never a URL, and the
 * table builds the URL itself:
 *
 * - the pack has to be one of `hello.content`;
 * - the path is made of plain segments: no empty one, none that starts with a dot (so no `..` and
 *   no hidden file), no backslash, `%`, `?`, `#` or control character. Each segment is encoded,
 *   and the URL they give has to lie below the pack's folder;
 * - only `.json` and `.bin` files, at most `CONTENT_MAX_BYTES`;
 * - a redirect is an error, wherever it leads, and so is an answer that is a web page.
 *
 * The downloads share the table page's connections, so a page gets two at a time and the rest
 * wait in line (`ContentQueue`). They end with the page that asked for them.
 */

/**
 * A pack as the table knows it: what `hello.content` says of it, and where its files are.
 * @typedef {{id: string, version: string, title: string, base: string, asset: string}} ContentPack
 */

/** The largest file `content.get` hands over. */
export const CONTENT_MAX_BYTES = 8 * 1024 * 1024;
/** Files one page downloads at a time, and the requests that wait behind them at most. */
export const CONTENT_PARALLEL = 2;
export const CONTENT_WAITING_MAX = 100;
const PATH_MAX = 255;
/** The file types of `content.get`, and whether an answer's content type fits. */
const TYPES = /** @type {Record<string, (type: string) => boolean>} */ ({
  json: (type) => type.includes("json"),
  bin: (type) => !type.includes("html"),
});
const REFUSED_CHARACTERS = /[\\%?#\u0000-\u001f\u007f]/;

/**
 * The packs for the sheets of `system`: the lock's entries the server marked (`content`, SPEC
 * §3.5), or null when `system` isn't the game's system, whose sheets alone get them.
 * @param {import("../types.js").PluginLockEntry[]} entries
 * @param {string | null} system
 * @returns {ContentPack[] | null}
 */
export function contentPacks(entries, system) {
  if (!system || !entries.some((entry) => entry.id === system && entry.frames_url)) return null;
  return entries.flatMap((entry) => entry.content && entry.base
    ? [{ id: entry.id, version: entry.version, title: entry.content.title, base: entry.base, asset: entry.asset_version || entry.version }]
    : []);
}

/**
 * The URL of the file `path` of `pack`; refused unless it is a file inside the pack.
 * @param {ContentPack} pack
 * @param {unknown} path
 * @param {string} page  the table page's URL, which the pack's folder is relative to
 * @returns {{url: string, type: string}}
 */
export function contentUrl(pack, path, page) {
  if (typeof path !== "string" || !path || path.length > PATH_MAX || REFUSED_CHARACTERS.test(path)) throw refusedPath();
  const segments = path.split("/");
  if (segments.some((segment) => !segment || segment.startsWith("."))) throw refusedPath();
  const type = /\.([^.]+)$/.exec(segments[segments.length - 1])?.[1].toLowerCase() ?? "";
  if (!Object.hasOwn(TYPES, type)) throw new SheetRefusal(ERROR.payloadInvalid, "only .json and .bin files of a pack can be read");
  let root;
  let url;
  try {
    root = new URL(pack.base, page);
    url = new URL(segments.map(encodeURIComponent).join("/"), root);
  } catch {
    throw refusedPath(); // a lone surrogate can't be encoded
  }
  // The segments above can't leave the folder. Should that ever be wrong, this still holds.
  if (!root.pathname.endsWith("/") || url.origin !== root.origin || !url.pathname.startsWith(root.pathname)) throw refusedPath();
  url.search = `?v=${encodeURIComponent(pack.asset)}`;
  return { url: url.href, type };
}

/**
 * Read a file of one of `packs` with the user's session.
 * @param {ContentPack[]} packs
 * @param {{plugin: unknown, path: unknown}} request
 * @param {{page: string, fetch: typeof fetch, signal?: AbortSignal}} options  `signal` ends the
 *   download, the body included
 * @returns {Promise<ArrayBuffer>}
 */
export async function readContent(packs, { plugin, path }, { page, fetch, signal }) {
  if (typeof plugin !== "string") throw new SheetRefusal(ERROR.payloadInvalid, "invalid plugin");
  const pack = packs.find((item) => item.id === plugin);
  if (!pack) throw new SheetRefusal(ERROR.objectUnknown, "unknown content pack");
  const { url, type } = contentUrl(pack, path, page);
  let response;
  try {
    // "error": a redirect fails the fetch, so nothing behind one is ever read.
    response = await fetch(url, { credentials: "same-origin", redirect: "error", signal });
  } catch {
    throw new SheetRefusal(ERROR.internalError, "the file could not be read");
  }
  try {
    if (response.status === 404) throw new SheetRefusal(ERROR.objectUnknown, "the pack has no such file");
    if (!response.ok || response.redirected || !TYPES[type]((response.headers.get("Content-Type") ?? "").toLowerCase())) {
      throw new SheetRefusal(ERROR.internalError, "the file could not be read");
    }
    if (Number(response.headers.get("Content-Length")) > CONTENT_MAX_BYTES) throw tooLarge();
    return await readBody(response);
  } catch (error) {
    // Stop what is still coming in; the refusal is what counts.
    if (!response.bodyUsed) void response.body?.cancel().catch(() => {});
    throw error instanceof SheetRefusal ? error : new SheetRefusal(ERROR.internalError, "the file could not be read");
  }
}

/**
 * The `content.get` requests of one loaded page: `CONTENT_PARALLEL` run, the others wait in
 * order. `close` ends it with the page: what runs is aborted, what waits never starts.
 */
export class ContentQueue {
  constructor() {
    this._abort = new AbortController();
    this._running = 0;
    /** @type {{start: () => void, refuse: () => void}[]} */
    this._waiting = [];
  }

  /**
   * Run `job` when it is its turn; refused when too many wait already.
   * @template T
   * @param {(signal: AbortSignal) => Promise<T>} job
   * @returns {Promise<T>}
   */
  async run(job) {
    const { signal } = this._abort;
    if (signal.aborted) throw closed();
    if (this._running < CONTENT_PARALLEL) this._running += 1;
    else {
      if (this._waiting.length >= CONTENT_WAITING_MAX) throw new SheetRefusal(ERROR.rateLimited, "too many files asked for at once");
      // Whoever finishes hands over its place, so `_running` stays as it is.
      await new Promise((resolve, reject) => {
        this._waiting.push({ start: () => resolve(undefined), refuse: () => reject(closed()) });
      });
    }
    try {
      if (signal.aborted) throw closed();
      return await job(signal);
    } finally {
      const next = this._waiting.shift();
      if (next) next.start();
      else this._running -= 1;
    }
  }

  close() {
    this._abort.abort();
    for (const { refuse } of this._waiting.splice(0)) refuse();
  }
}

/**
 * The body, read up to the limit: a server need not say how long it is.
 * @param {Response} response
 * @returns {Promise<ArrayBuffer>}
 */
async function readBody(response) {
  if (!response.body) return new ArrayBuffer(0);
  const reader = response.body.getReader();
  /** @type {Uint8Array[]} */
  const chunks = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > CONTENT_MAX_BYTES) {
      void reader.cancel().catch(() => {});
      throw tooLarge();
    }
    chunks.push(value);
  }
  const whole = new Uint8Array(size);
  let at = 0;
  for (const chunk of chunks) {
    whole.set(chunk, at);
    at += chunk.byteLength;
  }
  return whole.buffer;
}

function refusedPath() {
  return new SheetRefusal(ERROR.payloadInvalid, "the path is no file inside the pack");
}

function closed() {
  return new SheetRefusal(ERROR.internalError, "the page is gone");
}

function tooLarge() {
  return new SheetRefusal(ERROR.payloadTooLarge, `the file is larger than ${CONTENT_MAX_BYTES / 1024 / 1024} MiB`);
}
