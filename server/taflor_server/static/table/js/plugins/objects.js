// @ts-check
import { ERROR } from "../errorCodes.js";
import { frozenCopy } from "./hooks.js";
import { MessageError } from "./messages.js";
import { jsonObject } from "./tableExt.js";

/**
 * The table's objects as the plugins see them (`ctx.objects`, SPEC §7.5): frozen copies of what
 * this user's client has, and writes that the server checks like the user's own. The context
 * passes the plugin's id, resolves the names of its own kinds and asks its manifest for the
 * permission.
 */

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../objects/TableObject.js").TableObject} TableObject */
/** @typedef {Readonly<ObjectData>} ObjectView  a frozen copy, nested values too */
/** @typedef {{kind?: string, layer?: string} | ((object: ObjectView) => unknown)} ObjectFilter */

/**
 * @typedef {Object} PluginObjects
 * @property {(id: string) => ObjectView | null} get  the same copy until the object changes
 * @property {(filter?: ObjectFilter) => ObjectView[]} all
 * @property {(plugin: string, kind: string, props?: Record<string, any>) => Promise<string>} create
 *   resolves with the id once this page has the object; every write rejects with a `MessageError`
 * @property {(plugin: string, id: string, patch: Record<string, any>) => Promise<void>} update
 * @property {(id: string) => Promise<void>} delete
 * @property {(event: "added" | "changed" | "removed", handler: (object: ObjectView) => void) => () => void} on
 * @property {(handler: () => void) => () => void} onState  a full state was applied
 */

/** What `on` takes besides `state`. */
export const OBJECT_EVENTS = Object.freeze(["added", "changed", "removed"]);

const FILTER_KEYS = ["kind", "layer"];

/** @param {any} a @param {any} b */
function sameFields(a, b) {
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => a[key] === b[key]);
}

/**
 * The fields as JSON carries them. A plugin writes its own part of `data.ext` only.
 * @param {string} plugin
 * @param {unknown} value
 */
function fieldsOf(plugin, value) {
  const fields = jsonObject(value);
  const ext = fields?.data?.ext;
  const other = ext && typeof ext === "object" && !Array.isArray(ext) ? Object.keys(ext).find((key) => key !== plugin) : undefined;
  if (other !== undefined) throw new MessageError(`data.ext.${other} is another plugin's; send your own data.ext.${plugin} only`, ERROR.roleDenied);
  return /** @type {Record<string, any>} */ (fields);
}

/**
 * The page's `PluginObjects`.
 * @param {{store: Pick<import("../ObjectStore.js").ObjectStore, "objects" | "confirmed" | "interacting" | "applyingState" | "on">,
 *   sync: Pick<import("../types.js").Sync, "createObject" | "updateObject" | "deleteObject"> | null | undefined,
 *   access: Pick<import("../access.js").Access, "role" | "readOnly">}} page
 * @returns {PluginObjects}
 */
export function pluginObjects({ store, sync, access }) {
  /** The last copy per object and the fields it was made of. @type {WeakMap<TableObject, {raw: ObjectData, copy: ObjectView}>} */
  const copies = new WeakMap();
  /** @param {TableObject} object @returns {ObjectView} */
  const view = (object) => {
    const { data } = object;
    const last = copies.get(object);
    // The store changes an object's own fields in place and replaces nested values.
    if (last && sameFields(last.raw, data)) return last.copy;
    const copy = /** @type {ObjectView} */ (frozenCopy(data));
    copies.set(object, { raw: { ...data }, copy });
    return copy;
  };
  /**
   * While the user drags an object, its changes from the server wait in `confirmed`: a plugin
   * reads them, with the box as it is on screen.
   * @param {TableObject} object
   */
  const current = (object) => {
    const confirmed = store.interacting.has(object.id) ? store.confirmed.get(object.id) : undefined;
    if (!confirmed) return view(object);
    const { x, y, width, height, rotation } = object.data;
    return /** @type {ObjectView} */ (frozenCopy({ ...confirmed, x, y, width, height, rotation }));
  };
  const mayWrite = () => {
    if (access.role === "viewer") throw new MessageError("viewers can't change the table", ERROR.roleViewer);
    // Not sent: the same as without a connection, so no refusal and no code.
    if (access.readOnly) throw new MessageError("the table is read-only now", null);
  };
  /**
   * @template {"createObject" | "updateObject" | "deleteObject"} N
   * @param {N} name
   * @returns {NonNullable<import("../types.js").Sync[N]>}
   */
  const writer = (name) => {
    const write = sync?.[name];
    if (typeof write !== "function") throw new MessageError("this page can't change objects", null);
    return /** @type {any} */ (write.bind(sync));
  };
  return {
    get(id) {
      const object = store.objects.get(id);
      return object ? current(object) : null;
    },
    all(filter) {
      const objects = [...store.objects.values()];
      if (filter === undefined) return objects.map(current);
      if (typeof filter === "function") return objects.map(current).filter((object) => filter(object));
      const entries = filter && typeof filter === "object" ? Object.entries(filter) : null;
      const unknown = entries?.find(([key]) => !FILTER_KEYS.includes(key));
      if (!entries || unknown) throw new TypeError(`objects.all takes a function or {${FILTER_KEYS.join(", ")}}${unknown ? `, not ${unknown[0]}` : ""}`);
      return objects.map(current).filter((object) => entries.every(([key, value]) => /** @type {any} */ (object)[key] === value));
    },
    async create(plugin, kind, props = {}) {
      mayWrite();
      const fields = fieldsOf(plugin, props);
      return writer("createObject")(kind, fields);
    },
    async update(plugin, id, patch) {
      mayWrite();
      const fields = fieldsOf(plugin, patch);
      await writer("updateObject")(id, fields);
    },
    async delete(id) {
      mayWrite();
      await writer("deleteObject")(id);
    },
    on(event, handler) {
      return store.on(event, (/** @type {TableObject} */ object) => {
        // Quiet during a full state and for an object the user drags (§7.10.3, P-1 and P-7).
        if (store.applyingState || store.interacting.has(object.id)) return;
        handler(view(object));
      });
    },
    onState: (handler) => store.on("state", () => handler()),
  };
}
