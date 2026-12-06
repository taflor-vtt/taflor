// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
/**
 * The `sources` hash of a plugin's bundle (bundle format 1, design-s5-bundle.md "Bundle format"):
 * a sha256 over the plugin's files outside `_bundle/`, in the scheme of the server's
 * `bundled.asset_version`. The server (S5-B2) computes the same hash to decide whether a bundle is
 * fresh, and the testkit to refuse a stale one. Node's standard library only, so the testkit
 * imports it without esbuild.
 */
import { createHash } from "node:crypto";
import { lstatSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

/** Where a plugin's bundle lives, in its folder. */
export const BUNDLE_DIR = "_bundle";

/** The bundle's description, in `BUNDLE_DIR`. */
export const BUNDLE_JSON = "bundle.json";

/** The bundle format this module and the bundler write and read. */
export const BUNDLE_FORMAT = 1;

/** Top-level folders of a plugin that are no part of its sources: its tests and its bundle. */
const LEFT_OUT = new Set(["tests", BUNDLE_DIR]);

/**
 * Whether a file or folder name is a dotfile's. Such a file is no part of a plugin: the packages
 * leave it out (setuptools' globs), and so does Django's collectstatic. So the server neither
 * serves nor hashes it (`bundled.hidden`), and the bundler refuses to import it.
 * @param {string} name
 */
export const hidden = (name) => name.startsWith(".");

/** Compares strings by their UTF-8 bytes, as Python's `sorted(key=str.encode)`. */
const byUtf8 = (/** @type {string} */ a, /** @type {string} */ b) => Buffer.compare(Buffer.from(a), Buffer.from(b));

/**
 * The plugin's source files, `[relative POSIX path, bytes]` sorted by the path's UTF-8 bytes:
 * every regular file under `folder` but those under the top-level `tests/` and `_bundle/`, any
 * with a `__pycache__` part and any `hidden` one. Throws on a symbolic link, which the bundle
 * format doesn't allow.
 * @param {string} folder
 * @returns {[string, Buffer][]}
 */
export function sourceFiles(folder) {
  /** @type {[string, Buffer][]} */
  const files = [];
  /** @param {string} relative */
  const walk = (relative) => {
    for (const name of readdirSync(join(folder, relative))) {
      const path = relative ? `${relative}/${name}` : name;
      if ((!relative && LEFT_OUT.has(name)) || name === "__pycache__" || hidden(name)) continue;
      const status = lstatSync(join(folder, path));
      if (status.isSymbolicLink()) throw new Error(`${path}: a symbolic link (a plugin's folder may have none)`);
      if (status.isDirectory()) walk(path);
      else if (status.isFile()) files.push([path, readFileSync(join(folder, path))]);
    }
  };
  walk("");
  return files.sort(([a], [b]) => byUtf8(a, b));
}

/**
 * The `sources` of a bundle: for each file of `sourceFiles`, the name's UTF-8 length (4 bytes,
 * big-endian), the name, the content's length (8 bytes, big-endian) and the content, hashed with
 * sha256; the full hex digest.
 * @param {string} folder  the plugin's folder
 * @returns {string}
 */
export function sourcesHash(folder) {
  const hash = createHash("sha256");
  for (const [path, content] of sourceFiles(folder)) {
    const name = Buffer.from(path);
    const nameLength = Buffer.alloc(4);
    nameLength.writeUInt32BE(name.length);
    const contentLength = Buffer.alloc(8);
    contentLength.writeBigUInt64BE(BigInt(content.length));
    hash.update(nameLength).update(name).update(contentLength).update(content);
  }
  return hash.digest("hex");
}

/**
 * The bundle of the plugin in `folder` from `bundleDir` (default its `_bundle/`): its
 * `bundle.json`, checked to be format 1, of plugin `id`, fresh (its `sources` those of the folder
 * now) and complete. Throws with the reason otherwise.
 * @param {string} folder
 * @param {string} id
 * @param {string} [bundleDir]
 * @returns {{format: number, plugin: string, entry: string, sources: string, bundler: string, files: string[]}}
 */
export function readBundle(folder, id, bundleDir = join(folder, BUNDLE_DIR)) {
  const path = join(bundleDir, BUNDLE_JSON);
  let bundle;
  try {
    bundle = JSON.parse(readFileSync(path, "utf8"));
  } catch (error) {
    throw new Error(`${id}: no bundle at ${path} (${/** @type {Error} */ (error).message}); run scripts/bundle`);
  }
  if (bundle?.format !== BUNDLE_FORMAT) throw new Error(`${id}: ${path} has format ${bundle?.format}, not ${BUNDLE_FORMAT}`);
  if (bundle.plugin !== id) throw new Error(`${id}: ${path} is the bundle of ${bundle.plugin}`);
  if (bundle.sources !== sourcesHash(folder)) throw new Error(`${id}: the bundle at ${path} is stale (the sources changed since it was built); run scripts/bundle`);
  const missing = bundle.files.filter((/** @type {string} */ file) => {
    try {
      return !lstatSync(join(bundleDir, file)).isFile();
    } catch {
      return true;
    }
  });
  if (missing.length) throw new Error(`${id}: the bundle at ${path} lacks ${missing.join(", ")}`);
  return bundle;
}
