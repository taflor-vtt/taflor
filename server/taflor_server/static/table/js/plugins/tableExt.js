// @ts-check
import { ERROR } from "../errorCodes.js";
import { deepFreeze } from "./context.js";
import { MessageError } from "./messages.js";

/**
 * The table as the plugins see it (`ctx.table`, SPEC §7.5): its id and name, and what each plugin
 * keeps on it (`table.ext.<id>`). `ctx.table` passes the plugin's own id, so a plugin reads and
 * writes its own value only.
 */

/** @typedef {import("../types.js").TableInfo} TableInfo */
/** @typedef {Readonly<{id: number | string, name: string}>} PluginTableInfo */

/**
 * @typedef {Object} PluginTable
 * @property {() => PluginTableInfo | null} info  null before the first `state`
 * @property {(id: string) => any} ext  what plugin `id` keeps, a frozen copy, or null. The same
 *   copy until the value changes
 * @property {(id: string, value: unknown) => Promise<void>} setExt  replace it (null removes it).
 *   Resolves once this page has the new value, rejects with a `MessageError`
 * @property {(id: string, handler: () => void) => () => void} on  hear that `info` or the
 *   plugin's own value changed
 */

/**
 * Whether two JSON values are equal. The order of an object's keys doesn't count: a database may
 * give them back in another one.
 * @param {any} a
 * @param {any} b
 * @returns {boolean}
 */
export function sameJson(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => Object.hasOwn(b, key) && sameJson(a[key], b[key]));
}

/**
 * An object as JSON carries it, or an error.
 * @param {unknown} value
 * @returns {Record<string, any>}
 */
export function jsonObject(value) {
  const copy = jsonValue(value);
  if (!copy) throw new MessageError("the value must be an object", ERROR.payloadInvalid);
  return copy;
}

/**
 * The value as JSON carries it, or an error: an object or null, nothing else.
 * @param {unknown} value
 * @returns {Record<string, any> | null}
 */
function jsonValue(value) {
  let copy;
  try {
    copy = JSON.parse(JSON.stringify(value) ?? "0");
  } catch (error) {
    throw new MessageError(`the value is no JSON: ${error instanceof Error ? error.message : error}`, ERROR.payloadInvalid);
  }
  if (typeof copy !== "object" || Array.isArray(copy)) throw new MessageError("the value must be an object or null", ERROR.payloadInvalid);
  return copy;
}

/**
 * The page's `PluginTable`. The store tells of the table after it and the access object took the
 * message, so a handler sees both as they are now.
 * @param {{store: {readonly table: TableInfo | null, on: (event: "state" | "table", handler: () => void) => () => void},
 *   sync: {setTableExt?: import("../types.js").Sync["setTableExt"]} | null | undefined,
 *   access: Pick<import("../access.js").Access, "isGm" | "readOnly">}} page
 * @returns {PluginTable}
 */
export function pluginTable({ store, sync, access }) {
  /** @type {PluginTableInfo | null} */
  let known = null;
  /** The last copy given out per plugin, and what it was made of. @type {Map<string, {raw: any, copy: any}>} */
  const copies = new Map();
  const info = () => {
    const { table } = store;
    if (!table) return null;
    if (!known || known.id !== table.id || known.name !== table.name) known = Object.freeze({ id: table.id, name: table.name });
    return known;
  };
  const ext = (/** @type {string} */ id) => {
    const all = store.table?.ext;
    const raw = all && Object.hasOwn(all, id) ? all[id] : null;
    const last = copies.get(id);
    if (last && last.raw === raw) return last.copy;
    const copy = last && sameJson(last.copy, raw) ? last.copy : deepFreeze(raw);
    copies.set(id, { raw, copy });
    return copy;
  };
  return {
    info,
    ext,
    async setExt(id, value) {
      if (!access.isGm) throw new MessageError("only the game master may do this", ERROR.roleDenied);
      const sent = jsonValue(value);
      // Not sent: the same as without a connection, so no refusal and no code.
      if (access.readOnly) throw new MessageError("the table is read-only now", null);
      if (typeof sync?.setTableExt !== "function") throw new MessageError("this page keeps nothing on the table", null);
      await sync.setTableExt(id, sent);
    },
    on(id, handler) {
      let last = [info(), ext(id)];
      const look = () => {
        const now = [info(), ext(id)];
        if (now[0] === last[0] && now[1] === last[1]) return;
        last = now;
        handler();
      };
      const offs = [store.on("state", look), store.on("table", look)];
      return () => {
        for (const off of offs) off();
      };
    },
  };
}
