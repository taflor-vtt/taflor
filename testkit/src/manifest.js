// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
import { readFileSync, statSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";

import Ajv2020Module from "ajv/dist/2020.js";
import addFormatsModule from "ajv-formats";

import { BASE_URI, loadSchemas } from "../../protocol/index.js";
import { DATA_DEF_REGISTRIES } from "../../server/taflor_server/static/table/js/plugins/registry.js";

// CommonJS modules: their default export is the constructor and the plugin function.
const Ajv2020 = /** @type {any} */ (Ajv2020Module);
const addFormats = /** @type {any} */ (addFormatsModule);

/** The manifest's file name (SPEC §7.3). */
export const MANIFEST_FILE = "table-plugin.json";
const MANIFEST_SCHEMA = `${BASE_URI}manifest/v2.json`;

/** @type {import("ajv").ValidateFunction | null} */
let validateSchema = null;

/** The protocol package's manifest schema, compiled once (D9: ajv, a testkit dependency only). */
function manifestValidator() {
  if (!validateSchema) {
    const ajv = new Ajv2020({ allErrors: true, verbose: true, strict: true, strictTypes: false, strictRequired: false });
    addFormats(ajv);
    // The package's annotations of SPEC gaps, not validation keywords.
    ajv.addKeyword({ keyword: "x-taflor-open", schemaType: "string" });
    for (const schema of loadSchemas().values()) ajv.addSchema(/** @type {any} */ (schema));
    validateSchema = /** @type {import("ajv").ValidateFunction} */ (ajv.getSchema(MANIFEST_SCHEMA));
  }
  return validateSchema;
}

/**
 * One line per schema error, like the server's `manifests.check_manifest`: where, then what.
 * @param {import("ajv").ErrorObject} error
 */
function line(error) {
  const where = error.instancePath || "the top level";
  if (error.keyword === "additionalProperties") {
    return `${where} in ${MANIFEST_FILE}: unknown field ${JSON.stringify(error.params.additionalProperty)}`;
  }
  // The pattern itself tells an author little; its description does.
  const description = error.parentSchema?.description;
  if (error.keyword === "pattern") {
    return `${where} in ${MANIFEST_FILE}: ${JSON.stringify(error.data)} ${description ? `is not valid: ${description}` : "does not have the expected form"}`;
  }
  if (error.keyword === "not" && error.data && typeof error.data === "object") {
    // A rule that forbids fields (a content or skin plugin runs no code): name them, and the rule.
    const forbidden = (error.schema?.anyOf ?? []).flatMap((branch) => branch.required ?? []).filter((field) => field in error.data);
    const rule = ruleOf(error.schemaPath);
    if (forbidden.length) return `${where} in ${MANIFEST_FILE}: not allowed here: ${forbidden.join(", ")}${rule ? ` (${rule})` : ""}`;
  }
  return `${where} in ${MANIFEST_FILE}: ${error.message}`;
}

/**
 * The description of the conditional rule (`if`/`then`) a schema path lies in, as the server's
 * `manifests._rule` finds it.
 * @param {string} schemaPath  e.g. "#/allOf/4/then/not"
 * @returns {string | null}
 */
function ruleOf(schemaPath) {
  const parts = schemaPath.replace(/^#\//, "").split("/");
  /** @type {any} */
  let node = loadSchemas().get(MANIFEST_SCHEMA);
  let description = null;
  for (const part of parts) {
    if (part === "then" || node == null) break;
    node = node[part];
    if (node && typeof node === "object" && typeof node.description === "string") description = node.description;
  }
  return description;
}

/**
 * The files a manifest names, as `[where, path, schema]`: `schema` marks a JSON Schema
 * (an object kind's `dataSchema`, a document type's schema).
 * @param {Record<string, any>} manifest
 * @returns {[string, string, boolean][]}
 */
function namedFiles(manifest) {
  /** @type {[string, string, boolean][]} */
  const files = [];
  if (typeof manifest.entry === "string") files.push(["/entry", manifest.entry, false]);
  for (const [index, path] of (Array.isArray(manifest.styles) ? manifest.styles : []).entries()) {
    files.push([`/styles/${index}`, path, false]);
  }
  for (const [lang, path] of Object.entries(manifest.labels ?? {})) files.push([`/labels/${lang}`, path, false]);
  for (const [registry, contribution] of Object.entries(manifest.contributes ?? {})) {
    if (registry === "objectKinds") {
      for (const [name, spec] of Object.entries(contribution ?? {})) {
        if (typeof spec?.dataSchema === "string") files.push([`/contributes/objectKinds/${name}/dataSchema`, spec.dataSchema, true]);
      }
    } else if (typeof contribution?.data === "string") {
      files.push([`/contributes/${registry}/data`, contribution.data, false]);
    }
  }
  for (const [type, subtypes] of Object.entries(manifest.types ?? {})) {
    for (const [subtype, entry] of Object.entries(subtypes ?? {})) {
      if (typeof entry?.schema === "string") files.push([`/types/${type}/${subtype}/schema`, entry.schema, true]);
    }
  }
  return files;
}

/**
 * The problems of a plugin manifest, one line each; empty when it is valid.
 * - against `@taflor/protocol`'s `manifest/v2.json` (what the server checks too)
 * - with `dir`, the plugin's folder: every file the manifest names exists inside it, and every
 *   schema it names (`dataSchema`, `types`) is JSON and compiles
 * @param {unknown} manifest
 * @param {{dir?: string}} [options]
 * @returns {string[]}
 */
export function manifestProblems(manifest, { dir } = {}) {
  const validate = manifestValidator();
  // An `if` error only says that its `then` failed; the `then` errors themselves follow.
  if (!validate(manifest)) return [...new Set((validate.errors ?? []).filter((error) => error.keyword !== "if").map(line))];
  // Markup and code come from a plugin's code only (§10.4): a data file fills only the registries
  // whose defs the core keeps inert (`DATA_DEF_REGISTRIES`, the server's `manifests.DATA_REGISTRIES`).
  const problems = [];
  for (const [registry, contribution] of Object.entries(/** @type {Record<string, any>} */ (manifest).contributes ?? {})) {
    if (registry === "objectKinds" || !contribution || typeof contribution !== "object" || !("data" in contribution)) continue;
    if (!DATA_DEF_REGISTRIES.includes(registry)) {
      problems.push(`contributes.${registry}.data in ${MANIFEST_FILE}: ${registry} takes no data file, its defs come from the plugin's code only`);
    }
  }
  /** @type {Map<string, number>} */
  const kinds = new Map();
  for (const [index, { kind }] of (/** @type {Record<string, any>} */ (manifest).sheets ?? []).entries()) {
    const first = kinds.get(kind);
    if (first === undefined) kinds.set(kind, index);
    else problems.push(`sheets[${index}].kind in ${MANIFEST_FILE}: '${kind}' has a sheet already (sheets[${first}]): a kind opens one page, which can show each subtype in its own way`);
  }
  if (dir === undefined || problems.length) return problems;
  const root = resolve(dir);
  for (const [where, path, schema] of namedFiles(/** @type {Record<string, any>} */ (manifest))) {
    const file = resolve(root, path);
    const inside = relative(root, file);
    if (inside.startsWith(`..${sep}`) || inside === ".." || !isFile(file)) {
      problems.push(`${where} in ${MANIFEST_FILE}: ${JSON.stringify(path)} is not a file of the plugin`);
      continue;
    }
    if (!schema) continue;
    try {
      const data = JSON.parse(readFileSync(file, "utf8"));
      new Ajv2020({ strict: false }).compile(data);
    } catch (error) {
      problems.push(`${where} in ${MANIFEST_FILE}: ${JSON.stringify(path)} is no JSON Schema (${/** @type {Error} */ (error).message})`);
    }
  }
  return problems;
}

/** @param {string} path */
function isFile(path) {
  try {
    return statSync(path).isFile();
  } catch {
    return false;
  }
}

/**
 * The manifest of a plugin folder (`table-plugin.json`), checked by `manifestProblems`; throws
 * with every problem when it is invalid.
 * @param {string} dir
 * @returns {Record<string, any>}
 */
export function readManifest(dir) {
  const manifest = JSON.parse(readFileSync(join(dir, MANIFEST_FILE), "utf8"));
  assertValidManifest(manifest, { dir });
  return manifest;
}

/**
 * Throws an error listing every problem of the manifest (`manifestProblems`).
 * @param {unknown} manifest
 * @param {{dir?: string}} [options]
 */
export function assertValidManifest(manifest, options) {
  const problems = manifestProblems(manifest, options);
  if (problems.length) throw new Error(`invalid plugin manifest:\n${problems.map((problem) => `  ${problem}`).join("\n")}`);
}

/**
 * The namespaced messages a manifest declares (`messages`, SPEC §6.6), as `OfflineSync` (and
 * `memorySync`) take them: by type `x.<id>.<name>`, each payload checked against the schema file
 * in the plugin's folder `dir` (ajv, draft 2020-12). Without `dir` no payload is checked.
 * @param {Record<string, any>} manifest
 * @param {{dir?: string | null}} [options]
 * @returns {Record<string, import("../../server/taflor_server/static/table/js/OfflineSync.js").OfflineMessage>}
 */
export function declaredMessages(manifest, { dir = null } = {}) {
  /** @type {Record<string, any>} */
  const found = {};
  for (const entry of Array.isArray(manifest.messages) ? manifest.messages : []) {
    /** @type {((payload: unknown) => string | null) | undefined} */
    let check;
    if (dir && typeof entry.schema === "string") {
      const ajv = new Ajv2020({ strict: false });
      const validate = ajv.compile(JSON.parse(readFileSync(join(dir, entry.schema), "utf8")));
      check = (payload) => (validate(payload) ? null : `the payload doesn't match ${entry.name}: ${ajv.errorsText(validate.errors)}`);
    }
    found[`x.${manifest.id}.${entry.name}`] = { mode: entry.mode, to: entry.to, roles: entry.roles, rate: entry.rate, check };
  }
  return found;
}
