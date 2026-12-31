// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
import { OFFLINE_CAPABILITIES, OfflineSync } from "./client.js";

/**
 * The `Sync` methods that ask the authority for a change, recorded in `calls`: those of
 * `OfflineSync`, plugin messages (`ctx.messages.send`) and the table's `ext` (`ctx.table.setExt`)
 * included. A write of `ctx.objects` is recorded as the `create`, `update` or `delete` it becomes.
 */
const WRITES = [
  "create", "update", "delete", "duplicate", "convert", "updateTable", "setSavedViews", "showcase", "combat",
  "die", "fogReset", "removeBattlemap", "sendMessage", "setTableExt",
];

/**
 * @typedef {Object} MemorySyncOptions
 * @property {"gm" | "player" | "viewer"} [role]  default "gm"
 * @property {number} [userId]  default 1
 * @property {Record<string, any>} [table]  the table (`id`, `name`, `settings`, `ext`); completed
 *   like the server's
 * @property {Partial<import("../../server/taflor_server/static/table/js/types.js").ObjectData>[]} [objects]
 * @property {readonly string[]} [capabilities]  default the offline table's
 * @property {Record<string, import("../../server/taflor_server/static/table/js/OfflineSync.js").OfflineMessage>} [messages]
 *   the namespaced messages the table knows (`ctx.messages`), by type `x.<id>.<name>`
 */

/**
 * @typedef {OfflineSync & {
 *   messages: import("../../server/taflor_server/static/table/js/types.js").ServerMessage[],
 *   calls: [string, ...any[]][],
 *   settle: () => Promise<void>,
 * }} MemorySync
 */

/**
 * A `Sync` whose authority is in memory: the client's `OfflineSync`, which answers like the
 * server (role and permission checks, complete objects, broadcasts as messages), one user's
 * table. On top of it:
 * - `messages`: every server message it delivered, in order (after `connect()`: the `state`)
 * - `calls`: every write asked of it, `[method, ...args]`, refused ones included
 * - `settle()`: resolves once the answers asked for so far are delivered (OfflineSync answers
 *   asynchronously, like a server)
 * @param {MemorySyncOptions} [options]
 * @returns {MemorySync}
 */
export function memorySync({ role = "gm", userId = 1, table = {}, objects = [], capabilities = OFFLINE_CAPABILITIES, messages = {} } = {}) {
  const sync = /** @type {MemorySync} */ (
    new OfflineSync({
      table: /** @type {any} */ ({ id: 1, name: "Table", settings: {}, ...table }),
      me: { user_id: userId, is_gm: role === "gm", role },
      objects: structuredClone(objects),
      capabilities,
      messages,
    })
  );
  sync.messages = [];
  sync.calls = [];
  sync.on("message", (message) => sync.messages.push(message));
  const record = /** @type {Record<string, any>} */ (sync);
  for (const name of WRITES) {
    const method = record[name];
    if (typeof method !== "function") continue;
    record[name] = (/** @type {any[]} */ ...args) => {
      sync.calls.push([name, ...structuredClone(args)]);
      return method.apply(sync, args);
    };
  }
  sync.settle = async () => {
    // Answers can cause answers: wait until a turn delivers nothing new.
    for (let turn = 0; turn < 20; turn += 1) {
      const before = sync.messages.length;
      await new Promise((resolve) => setTimeout(resolve, 0));
      if (sync.messages.length === before) return;
    }
  };
  return sync;
}
