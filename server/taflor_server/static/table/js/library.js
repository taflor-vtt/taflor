// @ts-check
import { ERROR } from "./errorCodes.js";
import { HttpError } from "./http.js";
import { t } from "./i18n.js";

/**
 * The host's libraries as the table client reads them (SPEC §6.9, §8.6): the page config's
 * `library`, the entries a library lists, what it keeps the table's objects as, and its refusals
 * in words for the GM. `LibraryPicker.js` browses and adds; the table keeps (Table.keepInLibrary).
 */

/** @typedef {import("./types.js").LibraryInfo} LibraryInfo */
/** @typedef {import("./types.js").LibraryKeepKind} LibraryKeepKind */
/** @typedef {import("./types.js").LibraryEntry} LibraryEntry */

/** The entry kind of a level of a library: the picker opens it, it is never added (§8.6). */
export const FOLDER = "folder";

/**
 * The page config's `library`, cleaned: libraries with an `id` and a `label`, each with the kinds
 * it keeps objects as (`keep`, empty when it keeps nothing) and, when the host says it, what it
 * kept of the table's objects (`kept`, by object id, `keptInfo`).
 * @param {unknown} list
 * @returns {LibraryInfo[]}
 */
export function readLibraries(list) {
  if (!Array.isArray(list)) return [];
  /** @type {LibraryInfo[]} */
  const libraries = [];
  for (const item of list) {
    if (!item || typeof item !== "object" || typeof item.id !== "string" || !item.id) continue;
    /** @type {LibraryKeepKind[]} */
    const keep = [];
    for (const kind of Array.isArray(item.keep) ? item.keep : []) {
      if (!kind || typeof kind.kind !== "string" || !kind.kind) continue;
      const objects = Array.isArray(kind.objects) ? kind.objects.filter((/** @type {unknown} */ name) => typeof name === "string") : null;
      keep.push({
        kind: kind.kind,
        label: typeof kind.label === "string" && kind.label ? kind.label : kind.kind,
        ...(objects ? { objects } : {}),
        // Only a false switch counts (since 0.12.0); left out, both are on.
        ...(kind.preselect === false ? { preselect: false } : {}),
        ...(kind.battlemaps === false ? { battlemaps: false } : {}),
      });
    }
    const label = typeof item.label === "string" && item.label ? item.label : item.id;
    const kept = readKept(item.kept);
    libraries.push({ id: item.id, label, keep, ...(kept ? { kept } : {}) });
  }
  return libraries;
}

/**
 * A library's `kept` in the page config (`LibraryProvider.kept`, SPEC §6.9): what it kept of the
 * table's objects, by object id, each as `keptInfo` reads it. Null without one.
 * @param {unknown} kept
 * @returns {Record<string, {name: string, url: string | null}> | null}
 */
function readKept(kept) {
  if (!kept || typeof kept !== "object" || Array.isArray(kept)) return null;
  /** @type {Record<string, {name: string, url: string | null}>} */
  const read = {};
  for (const [id, record] of Object.entries(kept)) {
    if (id && record && typeof record === "object" && !Array.isArray(record)) read[id] = keptInfo(record);
  }
  return read;
}

/**
 * What the libraries kept of the table's objects as the page was built (`LibraryInfo.kept`), by
 * object id: where the table's `keptObjects` start. A later library wins for an object two kept.
 * @param {LibraryInfo[]} libraries
 * @returns {Map<string, {name: string, url: string | null}>}
 */
export function keptByLibraries(libraries) {
  const kept = new Map();
  for (const library of libraries) {
    for (const [id, info] of Object.entries(library.kept ?? {})) kept.set(id, info);
  }
  return kept;
}

/**
 * Whether a listed entry has what the picker needs: an `id`, a `name` and a `kind`.
 * @param {unknown} entry
 * @returns {entry is LibraryEntry}
 */
export function isLibraryEntry(entry) {
  if (!entry || typeof entry !== "object") return false;
  const { id, name, kind } = /** @type {Record<string, unknown>} */ (entry);
  return typeof id === "string" && !!id && typeof name === "string" && typeof kind === "string";
}

/**
 * The path a folder entry opens: its `path`, else its `id`.
 * @param {LibraryEntry} entry
 */
export function folderPath(entry) {
  return typeof entry.path === "string" && entry.path ? entry.path : entry.id;
}

/**
 * Where an object of a kind can be kept: every library's keep kinds that take it (all object
 * kinds when a keep kind names none), in the libraries' order. On the map layer (a battlemap),
 * only the kinds that keep battlemaps (`battlemaps` not false).
 * @param {LibraryInfo[]} libraries
 * @param {string} objectKind
 * @param {string} [layer]  the object's layer; an upload's is none
 * @returns {{library: LibraryInfo, kind: LibraryKeepKind}[]}
 */
export function keepTargets(libraries, objectKind, layer) {
  return libraries.flatMap((library) =>
    library.keep
      .filter((kind) => (!kind.objects || kind.objects.includes(objectKind)) && !(layer === "map" && kind.battlemaps === false))
      .map((kind) => ({ library, kind })),
  );
}

/**
 * The words of a "Keep as …" action: with the library's name when more than one library keeps.
 * @param {{library: LibraryInfo, kind: LibraryKeepKind}} target
 * @param {boolean} named  name the library too
 */
export function keepLabel(target, named) {
  return named
    ? t("library.keepAsIn", { label: target.kind.label, library: target.library.label })
    : t("library.keepAs", { label: target.kind.label });
}

/**
 * A keep the library refused because it kept the object before (`keep.already`, HTTP 409): the
 * server's text, and the name of what it kept and the link to it (`kept.url`, an http(s) URL or
 * a path of the page's site, `keptInfo`), or null for any other error.
 * @param {unknown} error
 * @returns {{message: string, name: string, url: string | null} | null}
 */
export function alreadyKept(error) {
  if (!(error instanceof HttpError) || error.code !== ERROR.keepAlready) return null;
  return { message: error.message, ...keptInfo(error.body?.kept) };
}

/**
 * What a library kept, as the GM is shown it (the `kept` of a keep, of an upload kept with it or
 * of a `keep.already` refusal, SPEC §6.9): its name ("" when it says none) and its link, only a
 * web address.
 * @param {unknown} kept
 * @returns {{name: string, url: string | null}}
 */
export function keptInfo(kept) {
  const record = /** @type {Record<string, unknown>} */ (kept && typeof kept === "object" && !Array.isArray(kept) ? kept : {});
  const name = typeof record.name === "string" ? record.name.trim() : "";
  const href = typeof record.url === "string" ? record.url : "";
  let url = null;
  if (href) {
    try {
      const parsed = new URL(href, window.location.href);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") url = parsed.href;
    } catch {
      url = null;
    }
  }
  return { name, url };
}

/**
 * A library refusal in words for the GM: the codes of §6.9 that need no server text, else the
 * server's own text (an upload check, a provider's reason), else the error's message.
 * @param {unknown} error
 * @param {"browse" | "add" | "keep"} action
 * @returns {string}
 */
export function libraryErrorText(error, action) {
  const code = error instanceof HttpError ? error.code : null;
  switch (code) {
    case ERROR.roleDenied:
    case ERROR.roleViewer:
      return t("library.denied");
    case ERROR.objectUnknown:
      return t(action === "browse" ? "library.unknown" : action === "add" ? "library.entryGone" : "library.objectGone");
    case ERROR.capabilityMissing:
      return t("library.capability");
    case ERROR.payloadTooLarge:
      return t("library.tooLarge");
    default:
      return error instanceof Error ? error.message : String(error);
  }
}
