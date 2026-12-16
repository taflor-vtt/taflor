// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
import { SheetChannel } from "../../server/taflor_server/static/table/js/sheets/channel.js";

/** The table's origin in these tests. */
const TABLE = "https://table.example";

/**
 * @typedef {{id: string, type?: string, parent?: string | null, revision?: number, access?: number,
 *   name?: string, data?: Record<string, any>} & Record<string, any>} Doc
 */

/**
 * @typedef {Object} SheetTableOptions
 * @property {Doc[]} [docs]  the game's documents; the first is the one the sheet shows. `access` is
 *   the user's level: 3 writes (the default), 1 and 2 read, with 0 they can't see it
 * @property {string} [system]  the sheet's plugin, default "system"
 * @property {string | null} [token]  the token the sheet was opened for
 * @property {string} [lang]
 * @property {{skin: string, tokens: Record<string, string>}} [theme]
 * @property {((roll: Record<string, any>) => Record<string, any>) | null} [roll]  the fields of
 *   `dice.rolled` for the socket's `roll`; without it rolls are refused
 * @property {{id: string, version?: string, title?: string, files: Record<string, unknown>}[] | null} [packs]
 *   the content packs of the game, with their files by path: bytes (a `Uint8Array`) or what JSON
 *   holds. null: a table from before Taflor 1.8, which has no packs and doesn't say so
 * @property {{type: string, subtype: string, title?: string}[] | null} [creatable]  for a system
 *   whose manifest has the permission `documents`: the subtypes the user may create, so the sheet
 *   gets `sheet.docs`. Without it the sheet has its own documents only
 * @property {boolean} [gm]  with `creatable`: whether the user is a game master, default true
 */

/**
 * The table behind a sheet page, without a browser: the table client's own `SheetChannel` over
 * documents in memory. Give `window` to `connectSheet({window})`, or put it in
 * `globalThis.window` before the page's module is imported, and call `open()`, which loads the frame.
 *
 * ```js
 * const table = fakeSheetTable({ docs: [character], packs: [{ id: "pack", files: { "data/a.json": {} } }] });
 * const connecting = connectSheet({ window: table.window });
 * table.open();
 * const sheet = await connecting;
 * table.change(character.id, { hope: 3 });   // another user's change: the sheet gets `refresh`
 * ```
 *
 * `sent` holds what went to the server, `notices` what the sheet told the table to show. `close()`
 * ends it.
 * @param {SheetTableOptions} [options]
 */
export function fakeSheetTable({ docs = [], system = "system", token = null, lang = "en", theme = { skin: "", tokens: {} }, roll = null, packs = [], creatable = null, gm = true } = {}) {
  const table = fakeWindow(TABLE);
  const page = fakeWindow("null");
  /** @type {Map<string, Doc>} */
  const stored = new Map(docs.map((doc) => [doc.id, { parent: null, system, type: "actor", revision: 1, access: 3, name: "", data: {}, ...structuredClone(doc) }]));
  const shown = stored.values().next().value ?? { id: "00000000-0000-4000-8000-000000000000", type: "actor" };
  /** @type {Record<string, any>[]} */
  const sent = [];
  /** @type {string[]} */
  const notices = [];
  /** @type {Set<(message: any) => void>} */
  const handlers = new Set();
  const emit = (/** @type {Record<string, any>} */ message) => [...handlers].forEach((handler) => handler(message));
  let requests = 0;

  /** @param {Record<string, any>} message */
  const answer = (message) => {
    if (message.type === "doc.subscribe") {
      const { ids, parent, ...place } = message.query;
      const found = [...stored.values()].filter((doc) => visible(doc) && (!ids || ids.includes(doc.id)) && (parent === undefined || doc.parent === parent) &&
        Object.entries(place).every(([key, value]) => doc[key] === value));
      return { type: "doc.subscribed", docs: found, cursor: null };
    }
    if (message.type === "roll" && roll) return { type: "dice.rolled", ...roll(message) };
    if (message.type === "doc.create") {
      if (!creatable?.some((item) => item.type === message.doc.type && item.subtype === message.doc.subtype)) return refused("doc.forbidden", "the user may not create this");
      if (message.doc.parent && !visible(stored.get(message.doc.parent))) return refused("object.unknown", "unknown document");
      const created = /** @type {Doc} */ ({ id: crypto.randomUUID(), parent: null, revision: 1, access: 3, ...structuredClone(message.doc) });
      stored.set(created.id, created);
      return { type: "doc.upserted", doc: created };
    }
    const doc = stored.get(message.id);
    if (message.type.startsWith("doc.") && !visible(doc)) return refused("object.unknown", "unknown document");
    if (message.type === "doc.get") return { type: "doc.got", doc };
    if (message.type === "doc.update") {
      if (doc && (doc.access ?? 3) < 3) return refused("doc.forbidden", "the user may not change this");
      if (message.base !== doc?.revision) return refused("doc.conflict", "the document changed meanwhile");
      const next = { name: doc?.name, data: structuredClone(doc?.data) };
      for (const operation of message.patch) applyOperation(next, operation);
      const updated = /** @type {Doc} */ ({ ...doc, ...next, revision: message.base + 1 });
      stored.set(message.id, updated);
      return { type: "doc.upserted", doc: updated };
    }
    return refused("internal.error", `the fake table can't answer ${message.type}`);
  };

  const sync = {
    /**
     * @param {Record<string, any>} message
     * @param {{request?: string}} [options]
     */
    async request(message, { request = `q${(requests += 1)}` } = {}) {
      sent.push(message);
      const reply = structuredClone({ ...answer(message), request });
      // As the client's socket: everybody hears the answer, then the asker.
      if (reply.type !== "error") emit(reply);
      return reply;
    },
    /** @param {Record<string, any>} message */
    send(message) {
      sent.push(message);
      return true;
    },
    /** @param {"message"} _event @param {(message: any) => void} handler */
    on(_event, handler) {
      handlers.add(handler);
      return () => void handlers.delete(handler);
    },
  };

  // Each side sees the other's window with the origin the browser would give it.
  const contentWindow = {
    /** @param {unknown} data @param {string} _origin @param {Transferable[]} [transfer] */
    postMessage: (data, _origin, transfer = []) => page.deliver({ source: page.parent, origin: TABLE, data: structuredClone(data, { transfer }) }),
  };
  page.parent = { postMessage: (/** @type {unknown} */ data) => table.deliver({ source: contentWindow, origin: "null", data: structuredClone(data) }) };

  const channel = new SheetChannel({
    frame: /** @type {any} */ ({ contentWindow }),
    ref: { provider: "docs", kind: String(shown.type), id: shown.id },
    token,
    sandboxed: true,
    url: `/plugin-frames/${system}/1.0.0/frames/sheet.html`,
    origins: [],
    plugin: system,
    content: packs && packs.map(({ id, version = "1.0.0", title = id }) => ({ id, version, title, base: `/plugins/${id}/${version}/`, asset: version })),
    fetch: /** @type {typeof fetch} */ (async (url) => {
      const path = new URL(String(url)).pathname;
      const pack = packs?.find((item) => path.startsWith(`/plugins/${item.id}/`));
      const name = decodeURIComponent(path.split("/").slice(4).join("/"));
      if (!pack || !Object.hasOwn(pack.files, name)) return new Response("", { status: 404 });
      const file = pack.files[name];
      const json = name.toLowerCase().endsWith(".json");
      const body = /** @type {BodyInit} */ (file instanceof Uint8Array ? file : JSON.stringify(file));
      return new Response(body, { headers: { "Content-Type": json ? "application/json; charset=utf-8" : "application/octet-stream" } });
    }),
    documents: creatable && { gm, creatable: creatable.map((item) => ({ ...item, title: item.title ?? item.subtype })) },
    sync,
    capabilities: () => new Set(["dice", "docs"]),
    context: () => ({ lang, theme }),
    onNotice: (message) => notices.push(message),
    window: /** @type {any} */ (table),
  });

  return {
    /** The page's window. */
    window: /** @type {Window} */ (/** @type {unknown} */ (page)),
    channel,
    sent,
    notices,
    /** The frame loaded its page: the table says `hello`. Again for a page that reloads. */
    open: () => channel.hello(),
    /** The document as the server has it. @param {string} id */
    doc: (id) => structuredClone(stored.get(id)),
    /**
     * Another user's change: these fields of the document's `data`, or a document that is new.
     * @param {string} id
     * @param {Record<string, any>} data
     * @param {Partial<Doc>} [fields]  other fields, such as a new document's `parent`
     */
    change(id, data, fields = {}) {
      const before = stored.get(id) ?? { id, parent: null, system, type: "actor", revision: 0, access: 3, name: "", data: {} };
      const doc = { ...before, ...fields, data: { ...before.data, ...data }, revision: Number(before.revision) + 1 };
      stored.set(id, doc);
      emit({ type: "doc.upserted", doc: structuredClone(doc) });
    },
    /** Another user's delete. @param {string} id */
    remove(id) {
      if (stored.delete(id)) emit({ type: "doc.deleted", id });
    },
    /** The connection was lost and is back. */
    reconnect: () => emit({ type: "state" }),
    close() {
      channel.close();
      channel.dispose();
    },
  };
}

/** A window that hands `message` events to its listeners a tick later, as browsers do. @param {string} origin */
function fakeWindow(origin) {
  /** @type {Set<(event: any) => void>} */
  const listeners = new Set();
  return {
    parent: /** @type {any} */ (null),
    location: { origin, href: origin === "null" ? "about:srcdoc" : `${origin}/table/1/` },
    addEventListener: (/** @type {string} */ type, /** @type {(event: any) => void} */ fn) => void (type === "message" && listeners.add(fn)),
    removeEventListener: (/** @type {string} */ _type, /** @type {(event: any) => void} */ fn) => void listeners.delete(fn),
    // The waits for an answer never keep a test running.
    setTimeout: (/** @type {() => void} */ fn, /** @type {number} */ ms) => setTimeout(fn, ms).unref(),
    clearTimeout: (/** @type {any} */ id) => clearTimeout(id),
    /** @param {Record<string, unknown>} event */
    deliver(event) {
      setImmediate(() => [...listeners].forEach((fn) => fn(event)));
    },
  };
}

/** Whether the user can read the document. @param {Doc | undefined} doc */
function visible(doc) {
  return !!doc && (doc.access ?? 3) > 0;
}

/** @param {string} code @param {string} message */
function refused(code, message) {
  return { type: "error", code, message };
}

/**
 * One operation of a JSON Patch (`add`, `replace`, `remove`), as far as a sheet's tests need it.
 * @param {Record<string, any>} target
 * @param {Record<string, any>} operation
 */
function applyOperation(target, { op, path, value }) {
  const keys = String(path).split("/").slice(1).map((key) => key.replaceAll("~1", "/").replaceAll("~0", "~"));
  const last = /** @type {string} */ (keys.pop());
  const parent = keys.reduce((/** @type {any} */ node, key) => node[key], target);
  if (Array.isArray(parent)) {
    const at = last === "-" ? parent.length : Number(last);
    if (op === "remove") parent.splice(at, 1);
    else parent.splice(at, op === "add" ? 0 : 1, structuredClone(value));
  } else if (op === "remove") delete parent[last];
  else parent[last] = structuredClone(value);
}
