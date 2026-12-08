// @ts-check

/**
 * Namespaced messages `x.<id>.<name>` (SPEC §6.6) for the plugins: what `ctx.messages` sends and
 * hears, over the page's `Sync`. The server, or OfflineSync as the offline authority, checks
 * every message: enablement, the declared role, rate and payload schema. `ctx.messages` adds the
 * plugin's own id, so a plugin sends and hears its own messages only.
 */

/**
 * @typedef {Object} PluginMessages
 * @property {(type: string, payload: unknown) => Promise<unknown>} send  resolves with a
 *   command's reply (undefined for a relay) once the authority took the message, rejects with
 *   its refusal (`MessageError`)
 * @property {(type: string, handler: (payload: unknown, from: {by: number | null}) => void) => () => void} on
 *   hear the relayed messages of `type`; returns the function that stops it
 */

/**
 * A namespaced message that failed: refused, with the error's `code` (SPEC §6.3) and its text,
 * or not sent at all (no connection, no answer in time), with `code` null.
 */
export class MessageError extends Error {
  /**
   * @param {string} message
   * @param {string | null} code
   */
  constructor(message, code) {
    super(message);
    this.name = "MessageError";
    this.code = code;
  }
}

/**
 * The page's `PluginMessages` over `sync`: one listener on its messages for all the plugins.
 * @param {Pick<import("../types.js").Sync, "on"> & {sendMessage?: import("../types.js").Sync["sendMessage"]}} sync
 * @returns {PluginMessages}
 */
export function pluginMessages(sync) {
  /** @type {Map<string, Set<(payload: unknown, from: {by: number | null}) => void>>} */
  const listeners = new Map();
  sync.on("message", (message) => {
    const heard = listeners.get(message.type);
    if (!heard) return;
    const from = Object.freeze({ by: /** @type {any} */ (message).by ?? null });
    for (const handler of [...heard]) handler(/** @type {any} */ (message).payload, from);
  });
  return {
    send(type, payload) {
      if (typeof sync.sendMessage !== "function") return Promise.reject(new MessageError("this table sends no plugin messages", "message.unregistered"));
      return sync.sendMessage(type, payload);
    },
    on(type, handler) {
      let heard = listeners.get(type);
      if (!heard) listeners.set(type, (heard = new Set()));
      heard.add(handler);
      return () => {
        heard.delete(handler);
        if (!heard.size) listeners.delete(type);
      };
    },
  };
}
