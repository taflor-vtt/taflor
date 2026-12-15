// @ts-check
import { registries } from "../plugins/registry.js";
import { FallbackObject } from "./FallbackObject.js";
import { coreKindsRegistered, objectKindDef } from "./kind.js";
import { ImageObject } from "./ImageObject.js";
import { LABEL_MIN_HEIGHT, NoteObject } from "./NoteObject.js";
import { isLabel } from "./noteStyles.js";
import { PropObject } from "./PropObject.js";
import { TokenObject } from "./TokenObject.js";

/**
 * The core's object kinds, registered in the `objectKinds` registry (SPEC §7.7, `KindDef` in
 * `kind.js`), and making the object for a row of its kind.
 */

export { Kind, kindDef } from "./kind.js";

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("./kind.js").KindDef} KindDef */
/** @typedef {import("./kind.js").ObjectClass} ObjectClass */

/**
 * The core's kinds (§7.16 keeps image, map, token, note and prop; the others move to their base
 * plugins in S4-E8 with these defs).
 * @type {[string, KindDef][]}
 */
const CORE_KINDS = [
  ["image", { Class: ImageObject }],
  ["map", { Class: ImageObject }],
  ["note", {
    Class: NoteObject,
    minSize: (object) => (isLabel(object.data.data) ? LABEL_MIN_HEIGHT : 48),
    widthOnly: isLabel,
    freeResize: true,
    afterResize: (object) => /** @type {NoteObject} */ (object).textFit(),
  }],
  ["token", {
    Class: TokenObject, layer: "tokens", minSize: 24, carriedByMaps: true, handles: "toggle", sizedByGrid: true, portrait: true,
  }],
  ["prop", { Class: PropObject, minSize: 12, carriedByMaps: { keepsSize: true } }],
];

for (const [kind, def] of CORE_KINDS) registries.registry("objectKinds").register(kind, def);
coreKindsRegistered();

/**
 * Add a kind that only one page has (the preview's silhouettes), so the others don't load it.
 * @param {string} kind
 * @param {ObjectClass | KindDef} def  a def, or just its class
 * @returns {() => void}  unregisters it
 */
export function registerKind(kind, def) {
  return registries.registry("objectKinds").register(kind, typeof def === "function" ? { Class: def } : def);
}

/**
 * The object for `data`, of its kind's class (the fallback object for an unknown kind, and for
 * an object the server marks `unfit`).
 * @param {ObjectData} data
 */
export function createObject(data) {
  return new (objectKindDef(data).Class ?? FallbackObject)(data);
}
