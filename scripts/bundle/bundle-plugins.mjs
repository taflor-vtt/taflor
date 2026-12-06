// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
/**
 * Bundles each bundled code plugin of taflor-server into `plugins/<id>/_bundle/` (bundle format 1,
 * design-s5-bundle.md "Bundle format"): one ES module per plugin, with `@taflor/api` and other
 * plugins' entries left external, a linked source map and `bundle.json`. Release builds and the
 * check run it; hosts and development use the source modules and need no node.
 *
 *   npm ci --ignore-scripts --prefix scripts/bundle   (esbuild needs no install script)
 *   node scripts/bundle/bundle-plugins.mjs [--plugins DIR] [--out DIR] [--check] [id ...]
 *
 * `--plugins DIR` bundles the code plugins in DIR instead of taflor-server's: a host's own plugins
 * (`TABLE_HOST_PLUGIN_DIRS`). They may import the entries of taflor-server's plugins, and an id
 * may not be one of taflor-server's.
 * `--out DIR` writes the same bytes to `DIR/<id>/_bundle/` instead of the plugins' folders.
 * `--check` writes nothing and fails unless every `_bundle/` equals a fresh build.
 */
import { existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

import * as esbuild from "esbuild";

import { BUNDLE_DIR, BUNDLE_FORMAT, BUNDLE_JSON, hidden, sourcesHash } from "./sources.mjs";

const here = dirname(fileURLToPath(import.meta.url));

/** The bundled plugins' folder. */
export const PLUGINS_DIR = resolve(here, "../../server/taflor_server/plugins");

/** A plugin's manifest, in its folder. */
const MANIFEST = "table-plugin.json";

/** The core's API, which a plugin imports by this name and a bundle never contains (§7.1). */
const API = "@taflor/api";

/** What a bundle may import: ES modules only. */
const SCRIPT = /\.m?js$/;

/** A dynamic `import(` whose argument is no string literal, in esbuild's output. */
const DYNAMIC_IMPORT = /\bimport\s*\(\s*(?!["'])/g;

/** esbuild's helper for an `import()` of a template literal it expanded into a map of files. */
const GLOB_HELPER = /\b__glob\(/;

/**
 * Whether a top-level folder of a plugin is its tests/ or _bundle/, in any letter case: on a
 * case-insensitive file system `./Tests/x.js` is a file of `tests/`.
 * @param {string | undefined} top
 */
const leftOut = (top) => ["tests", BUNDLE_DIR].includes((top ?? "").toLowerCase());

/** The message for an `import()` (or a template literal) that names no single file. */
const NOT_LITERAL = "import() without a string literal";

/** The comment esbuild puts before each module's code in the output: its path. */
const MODULE_COMMENT = /^\/\/ (\S+\.m?js)$/;

/**
 * The bundled plugins in `pluginsDir` that have an `entry`, `{id: entry}`, sorted by id.
 * @param {string} [pluginsDir]
 * @returns {Map<string, string>}
 */
export function codePlugins(pluginsDir = PLUGINS_DIR) {
  /** @type {Map<string, string>} */
  const plugins = new Map();
  for (const name of readdirSync(pluginsDir).sort()) {
    if (name.startsWith("_") || name.startsWith(".")) continue;
    const manifest = join(pluginsDir, name, MANIFEST);
    if (!existsSync(manifest)) continue;
    const { entry } = JSON.parse(readFileSync(manifest, "utf8"));
    if (typeof entry === "string") plugins.set(name, entry);
  }
  return plugins;
}

/**
 * The ids of every plugin in `pluginsDir`, code or not: the folders with a manifest.
 * @param {string} [pluginsDir]
 * @returns {Set<string>}
 */
export function pluginIds(pluginsDir = PLUGINS_DIR) {
  return new Set(readdirSync(pluginsDir).filter((name) => !name.startsWith("_") && !name.startsWith(".") && existsSync(join(pluginsDir, name, MANIFEST))));
}

/**
 * An esbuild plugin that refuses every import a bundle can't keep equivalent to the sources:
 * anything but `@taflor/api`, another plugin's entry and relative `.js`/`.mjs` files inside the
 * plugin's folder (outside `tests/` and `_bundle/`).
 * @param {string} id
 * @param {string} folder
 * @param {Map<string, string>} plugins  every code plugin's entry, by id
 * @returns {esbuild.Plugin}
 */
function guard(id, folder, plugins) {
  return {
    name: "taflor-bundle-guard",
    setup(build) {
      build.onResolve({ filter: /.*/ }, (args) => {
        if (args.kind === "entry-point") return undefined;
        const refuse = (/** @type {string} */ text) => ({ errors: [{ text: `${id}: ${text}` }] });
        if (args.kind !== "import-statement" && args.kind !== "dynamic-import") return refuse(`${args.kind} of "${args.path}": a plugin is ES modules only`);
        const specifier = args.path;
        if (args.with && Object.keys(args.with).length) return refuse(`"${specifier}" has import attributes (${JSON.stringify(args.with)}); a bundle has ES modules only`);
        if (specifier === API) return { path: specifier, external: true };
        if (specifier.startsWith("@plugin/")) {
          const [, other, ...rest] = specifier.split("/");
          const path = rest.join("/");
          if (other === id) return refuse(`"${specifier}" names the plugin itself; import its own files by relative paths`);
          if (!plugins.has(other)) return refuse(`"${specifier}": no bundled code plugin "${other}"`);
          if (path !== plugins.get(other)) return refuse(`"${specifier}" imports an inner file of "${other}"; import its entry "@plugin/${other}/${plugins.get(other)}" (SPEC §10.8)`);
          return { path: specifier, external: true };
        }
        if (specifier.startsWith("./") || specifier.startsWith("../")) {
          // A query or fragment makes another module instance in the browser, one in a bundle.
          if (/[?#]/.test(specifier)) return refuse(`"${specifier}" has a query or fragment; import the file by its plain path`);
          const target = resolve(args.resolveDir, specifier);
          const inside = relative(folder, target);
          if (inside.startsWith("..") || isAbsolute(inside)) return refuse(`"${specifier}" leaves the plugin's folder`);
          const top = inside.split(sep)[0];
          if (leftOut(top)) return refuse(`"${specifier}" imports from the plugin's ${top}/`);
          if (inside.split(sep).some(hidden)) return refuse(`"${specifier}" imports a dotfile, which no package of the server carries`);
          if (!SCRIPT.test(target)) return refuse(`"${specifier}" is no .js or .mjs module (a bundle has ES modules only)`);
          // Resolved here, as the browser does, and not by esbuild: no package.json "browser" map,
          // no directory "main" or index, no guessed extension.
          let status;
          try {
            status = lstatSync(target);
          } catch {
            return refuse(`"${specifier}": no such file`);
          }
          if (!status.isFile()) return refuse(`"${specifier}" is no file`);
          return { path: target };
        }
        if (specifier.startsWith("/") || /^[a-z][a-z0-9+.-]*:/i.test(specifier)) return refuse(`"${specifier}" is an absolute path or URL; a plugin imports the core by "${API}"`);
        return refuse(`"${specifier}" is a bare specifier; a plugin may import "${API}" and other plugins' entries (@plugin/<id>/<entry>) only`);
      });
    },
  };
}

/**
 * The dynamic imports in esbuild's output that have no string literal, as `"<source path>: …"`:
 * esbuild keeps them as they are, and they would resolve against `_bundle/` instead of the
 * module's folder. The source is the nearest module comment above (esbuild's `// <path>`). Also
 * esbuild's `__glob` helper, which a template-literal `import()` becomes.
 * @param {string} code
 * @param {string} name  the output file
 * @returns {string[]}
 */
function dynamicImports(code, name) {
  const found = [];
  let source = "?";
  for (const line of code.split("\n")) {
    const comment = MODULE_COMMENT.exec(line);
    if (comment) source = comment[1];
    for (const match of line.matchAll(DYNAMIC_IMPORT)) found.push(`${source}: ${NOT_LITERAL}: ${line.slice(match.index).trim().slice(0, 60)}`);
  }
  if (GLOB_HELPER.test(code)) found.push(`${name}: ${NOT_LITERAL}: esbuild expanded a template literal into a map of files (__glob)`);
  return found;
}

/**
 * What esbuild's metafile shows went wrong, whatever resolved it: every input must be a .js or
 * .mjs file of the plugin's folder outside its tests/ and _bundle/ and no dotfile, and no module may import a
 * pattern (a template-literal import() or require that esbuild expanded into a map of files).
 * @param {string} id
 * @param {esbuild.Metafile} metafile  its paths relative to the plugins' folder
 * @returns {string[]}
 */
export function inputProblems(id, metafile) {
  const problems = [];
  for (const [path, input] of Object.entries(metafile.inputs)) {
    const [owner, top] = path.split("/");
    if (owner !== id || path.startsWith("../") || isAbsolute(path)) problems.push(`${path}: outside the plugin's folder, yet in its bundle`);
    else if (leftOut(top)) problems.push(`${path}: from the plugin's ${top}/, yet in its bundle`);
    else if (path.split("/").some(hidden)) problems.push(`${path}: a dotfile, yet in its bundle`);
    else if (!SCRIPT.test(path)) problems.push(`${path}: no .js or .mjs module, yet in its bundle`);
    for (const imported of input.imports) {
      if (imported.path.includes("*")) problems.push(`${path}: ${NOT_LITERAL}: ${imported.original ?? imported.path}`);
      else if (imported.kind !== "import-statement" && imported.kind !== "dynamic-import") problems.push(`${path}: ${imported.kind} of "${imported.original ?? imported.path}": a plugin is ES modules only`);
    }
  }
  return problems;
}

/**
 * Builds one plugin's bundle in memory.
 * @param {string} id
 * @param {{pluginsDir?: string, plugins?: Map<string, string>}} [options]
 * @returns {Promise<Map<string, Buffer>>}  `_bundle/`'s files by name, `bundle.json` included
 */
export async function buildPlugin(id, { pluginsDir = PLUGINS_DIR, plugins = codePlugins(pluginsDir) } = {}) {
  const entry = plugins.get(id);
  if (entry === undefined) throw new Error(`${id}: no bundled code plugin of that id in ${pluginsDir}`);
  const folder = join(pluginsDir, id);
  if (lstatSync(folder).isSymbolicLink()) throw new Error(`${id}: the plugin's folder is a symbolic link`);
  // Also refuses a symbolic link in the folder, before esbuild follows one.
  const sources = sourcesHash(folder);
  const outdir = join(folder, BUNDLE_DIR);
  let result;
  try {
    result = await esbuild.build({
      entryPoints: [join(folder, entry)],
      // Paths in the output's comments and maps: relative to the plugins, wherever it runs.
      absWorkingDir: pluginsDir,
      outdir,
      write: false,
      bundle: true,
      format: "esm",
      splitting: true,
      platform: "browser",
      entryNames: "[name]",
      chunkNames: "chunk-[hash]",
      keepNames: true,
      charset: "utf8",
      legalComments: "inline",
      sourcemap: "linked",
      sourcesContent: false,
      // `import.meta` would point at `_bundle/`: refused as an error.
      supported: { "import-meta": false },
      // A direct eval would see the bundle's renamed scope.
      logOverride: { "empty-import-meta": "error", "direct-eval": "error" },
      // REUSE-IgnoreStart (the bundle's licence line, not this file's)
      banner: {
        js: `// SPDX-License-Identifier: MPL-2.0\n// Generated by scripts/bundle (esbuild ${esbuild.version}) from taflor_server/plugins/${id}/. Edit the sources.`,
      },
      // REUSE-IgnoreEnd
      metafile: true,
      logLevel: "silent",
      plugins: [guard(id, folder, plugins)],
    });
  } catch (error) {
    throw new Error(describe(/** @type {esbuild.BuildFailure} */ (error), pluginsDir));
  }
  /** @type {Map<string, Buffer>} */
  const files = new Map();
  for (const file of result.outputFiles) files.set(relative(outdir, file.path).split(sep).join("/"), Buffer.from(file.contents));
  const problems = [...inputProblems(id, result.metafile), ...[...files].filter(([name]) => name.endsWith(".js")).flatMap(([name, content]) => dynamicImports(content.toString("utf8"), name))];
  if (problems.length) throw new Error(`${id}: refused:\n  ${problems.join("\n  ")}`);
  const output = Object.entries(result.metafile.outputs).find(([, meta]) => meta.entryPoint !== undefined);
  if (!output) throw new Error(`${id}: esbuild wrote no entry module`);
  const description = {
    format: BUNDLE_FORMAT,
    plugin: id,
    entry: basename(output[0]),
    sources,
    bundler: `esbuild@${esbuild.version}`,
    files: [...files.keys()].sort(),
  };
  files.set(BUNDLE_JSON, Buffer.from(`${JSON.stringify(description, null, 2)}\n`));
  return files;
}

/**
 * esbuild's errors as lines `<file>:<line>:<column>: <text>`.
 * @param {esbuild.BuildFailure} failure
 * @param {string} pluginsDir
 */
function describe(failure, pluginsDir) {
  if (!failure.errors) return String(failure);
  return failure.errors
    .map((error) => {
      const where = error.location ? `${relative(pluginsDir, resolve(pluginsDir, error.location.file))}:${error.location.line}:${error.location.column + 1}: ` : "";
      return `${where}${error.text}`;
    })
    .join("\n");
}

/**
 * Replaces `dir` with `files`.
 * @param {string} dir
 * @param {Map<string, Buffer>} files
 */
export function writeBundle(dir, files) {
  rmSync(dir, { recursive: true, force: true });
  for (const [name, content] of files) {
    mkdirSync(dirname(join(dir, name)), { recursive: true });
    writeFileSync(join(dir, name), content);
  }
}

/**
 * The names under `dir` whose bytes differ from `files`, or that are missing or extra.
 * @param {string} dir
 * @param {Map<string, Buffer>} files
 * @returns {string[]}
 */
export function differences(dir, files) {
  if (!existsSync(dir)) return ["no bundle"];
  const found = new Set(readdirSync(dir, { recursive: true, withFileTypes: true }).filter((entry) => entry.isFile()).map((entry) => relative(dir, join(entry.parentPath, entry.name)).split(sep).join("/")));
  const differ = [];
  for (const [name, content] of files) {
    if (!found.has(name)) differ.push(`${name} missing`);
    else if (!readFileSync(join(dir, name)).equals(content)) differ.push(`${name} differs`);
    found.delete(name);
  }
  for (const name of found) differ.push(`${name} extra`);
  return differ.sort();
}

/**
 * The command line.
 * @param {string[]} args
 * @returns {Promise<number>}  the exit status
 */
export async function main(args) {
  let out = null;
  let check = false;
  let pluginsDir = PLUGINS_DIR;
  const ids = [];
  for (let index = 0; index < args.length; index++) {
    const arg = args[index];
    if (arg === "--out") out = resolve(args[++index] ?? "");
    else if (arg === "--plugins") pluginsDir = resolve(args[++index] ?? "");
    else if (arg === "--check") check = true;
    else if (arg.startsWith("-")) {
      console.error(`unknown option ${arg}`);
      return 2;
    } else ids.push(arg);
  }
  const own = codePlugins(pluginsDir);
  // A host's plugins may import taflor-server's entries, so the guard knows both.
  const plugins = new Map(own);
  if (pluginsDir !== PLUGINS_DIR) {
    const taflors = codePlugins();
    const taflorIds = pluginIds();
    const taken = [...own.keys()].filter((id) => taflorIds.has(id));
    if (taken.length) {
      console.error(`taflor-server has plugins of these ids already: ${taken.join(", ")}`);
      return 2;
    }
    for (const [id, entry] of taflors) plugins.set(id, entry);
  }
  const unknown = ids.filter((id) => !own.has(id));
  if (unknown.length) {
    console.error(`no bundled code plugin: ${unknown.join(", ")}`);
    return 2;
  }
  const failed = [];
  for (const id of ids.length ? ids : own.keys()) {
    try {
      const files = await buildPlugin(id, { pluginsDir, plugins });
      const dir = out ? join(out, id, BUNDLE_DIR) : join(pluginsDir, id, BUNDLE_DIR);
      if (check) {
        const differ = differences(dir, files);
        if (differ.length) throw new Error(`${id}: ${dir} is not a fresh build: ${differ.join(", ")}`);
      } else writeBundle(dir, files);
    } catch (error) {
      failed.push(id);
      console.error(/** @type {Error} */ (error).message);
    }
  }
  const count = (ids.length || own.size) - failed.length;
  console.log(`${check ? "checked" : "bundled"} ${count} plugin${count === 1 ? "" : "s"}${out && !check ? ` into ${out}` : ""}${failed.length ? `; failed: ${failed.join(", ")}` : ""}`);
  return failed.length ? 1 : 0;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = await main(process.argv.slice(2));
