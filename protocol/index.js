/**
 * Taflor's protocol package: versions, the JSON Schemas and the conformance scenarios.
 * The schemas are the normative definition of the wire protocol, the plugin manifest and the
 * sheet protocol (SPEC §6.1, §6.10). This module only locates and loads them; validate with any
 * JSON Schema 2020-12 validator. It needs Node (node:fs); browsers import version.js, which the
 * package's "." export resolves to outside Node.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export { API_VERSION, BASE_URI, PROTOCOL_VERSION } from "./version.js";

const here = fileURLToPath(new URL(".", import.meta.url));
export const schemaDir = join(here, "schemas");
export const conformanceDir = join(here, "conformance");
/** The `conformance` system plugin, which the scenarios' documents belong to (FORMAT.md, Fixture). */
export const conformanceSystemDir = join(conformanceDir, "system");

/** @returns {Map<string, object>} all schemas, keyed by `$id` */
export function loadSchemas() {
  const schemas = new Map();
  for (const file of readdirSync(schemaDir, { recursive: true }).sort()) {
    if (!String(file).endsWith(".json")) continue;
    const data = JSON.parse(readFileSync(join(schemaDir, String(file)), "utf8"));
    schemas.set(data.$id, data);
  }
  return schemas;
}

/** @returns {Map<string, object>} the server hook catalogue (SPEC §9.3), keyed by name */
export function serverHooks() {
  const data = JSON.parse(readFileSync(join(here, "data", "server-hooks.json"), "utf8"));
  return new Map(data.hooks.map((entry) => [entry.name, entry]));
}

/** @returns {Map<string, object>} the capability catalogue (SPEC §6.4), keyed by name */
export function capabilities() {
  const data = JSON.parse(readFileSync(join(here, "data", "capabilities.json"), "utf8"));
  return new Map(data.capabilities.map((entry) => [entry.name, entry]));
}
