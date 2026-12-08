// The public surface of the plugin API (`@taflor/api`, SPEC §7.1, §13.4) as JSON, for
// scripts/api_surface.py: every export of static/table/js/api/index.js and every declaration
// they reference, as TypeScript declares it (the `.d.ts` tsc generates from the JSDoc), printed
// without comments. Run with the checkout's root as the argument:
//
//   node scripts/types/plugin-surface.mjs .
//
// Prints {"entries": {key: {"text", "experimental"}}, "version": API_VERSION}. A key is the
// public name (`Emitter`, `effects.drawLayer`) or, for a declaration the exports only reference,
// `<file>:<name>` with the file relative to static/table/js (`types.js:ObjectData`).
import path from "node:path";
import ts from "typescript";

const root = path.resolve(process.argv[2] ?? ".");
const table = path.join(root, "server/taflor_server/static/table");
const sourceRoot = path.join(root, "server/taflor_server");
const jsRoot = path.join(table, "js");
const OUT = "/surface-out";

// The exports that api/index.js marks experimental: they may change within API 1.x (§13.4), so
// the gate reports their changes without failing. Typedefs say so in their own description.
const EXPERIMENTAL_EXPORTS = new Set(["effects", "frames", "pings", "TableObject", "kinds", "paths"]);

const configFile = ts.readConfigFile(path.join(table, "tsconfig.json"), ts.sys.readFile);
if (configFile.error) throw new Error(ts.flattenDiagnosticMessageText(configFile.error.messageText, "\n"));
const config = ts.parseJsonConfigFileContent(configFile.config, ts.sys, table);
const options = {
  ...config.options,
  noEmit: false,
  declaration: true,
  emitDeclarationOnly: true,
  outDir: OUT,
  rootDir: sourceRoot,
};
const program = ts.createProgram(config.fileNames, options);
/** @type {Map<string, string>} emitted declarations by their path relative to static/table/js */
const emitted = new Map();
const result = program.emit(undefined, (fileName, text) => {
  const relative = path.relative(path.join(OUT, "static/table/js"), fileName);
  if (!relative.startsWith("..")) emitted.set(relative.replace(/\.d\.ts$/, ".js"), text);
});
if (result.emitSkipped) throw new Error("tsc emitted no declarations");

const printer = ts.createPrinter({ removeComments: true, newLine: ts.NewLineKind.LineFeed });
/** @type {Map<string, {source: ts.SourceFile, decls: Map<string, ts.Statement[]>, imports: Map<string, {file: string, name: string}>, exports: Map<string, {file: string, name: string} | {namespace: string}>}>} */
const files = new Map();

/** @param {string} file  relative to static/table/js */
function parsed(file) {
  let entry = files.get(file);
  if (entry) return entry;
  const text = emitted.get(file);
  if (text === undefined) return null;
  const source = ts.createSourceFile(file.replace(/\.js$/, ".d.ts"), text, ts.ScriptTarget.ES2022, true);
  entry = { source, decls: new Map(), imports: new Map(), exports: new Map() };
  const target = (/** @type {ts.Expression} */ specifier) =>
    path.normalize(path.join(path.dirname(file), /** @type {ts.StringLiteral} */ (specifier).text));
  for (const statement of source.statements) {
    if (ts.isImportDeclaration(statement)) {
      const from = target(statement.moduleSpecifier);
      const clause = statement.importClause;
      if (clause?.name) entry.imports.set(clause.name.text, { file: from, name: "default" });
      const bindings = clause?.namedBindings;
      if (bindings && ts.isNamedImports(bindings)) {
        for (const element of bindings.elements) {
          entry.imports.set(element.name.text, { file: from, name: (element.propertyName ?? element.name).text });
        }
      }
      continue;
    }
    if (ts.isExportDeclaration(statement)) {
      const from = statement.moduleSpecifier ? target(statement.moduleSpecifier) : file;
      const clause = statement.exportClause;
      if (clause && ts.isNamespaceExport(clause)) entry.exports.set(clause.name.text, { namespace: from });
      else if (clause && ts.isNamedExports(clause)) {
        for (const element of clause.elements) {
          entry.exports.set(element.name.text, { file: from, name: (element.propertyName ?? element.name).text });
        }
      } else if (!clause) entry.exports.set(`*${from}`, { namespace: from });
      continue;
    }
    for (const name of declaredNames(statement)) {
      const list = entry.decls.get(name) ?? [];
      list.push(statement);
      entry.decls.set(name, list);
      if (hasExport(statement)) entry.exports.set(name, { file, name });
    }
  }
  files.set(file, entry);
  return entry;
}

/** @param {ts.Statement} statement */
function declaredNames(statement) {
  if (ts.isVariableStatement(statement)) {
    return statement.declarationList.declarations.map((d) => (ts.isIdentifier(d.name) ? d.name.text : "")).filter(Boolean);
  }
  const name = /** @type {any} */ (statement).name;
  return name && ts.isIdentifier(name) ? [name.text] : [];
}

/** @param {ts.Statement} statement */
function hasExport(statement) {
  return !!ts.getCombinedModifierFlags(/** @type {any} */ (statement)) && (ts.getCombinedModifierFlags(/** @type {any} */ (statement)) & ts.ModifierFlags.Export) !== 0;
}

/** The exports of a module, `export *` resolved. @param {string} file @returns {Map<string, {file: string, name: string} | {namespace: string}>} */
function exportsOf(file, seen = new Set()) {
  const entry = parsed(file);
  /** @type {Map<string, any>} */
  const all = new Map();
  if (!entry || seen.has(file)) return all;
  seen.add(file);
  for (const [name, value] of entry.exports) {
    if (name.startsWith("*")) for (const [inner, target] of exportsOf(value.namespace, seen)) all.set(inner, target);
    else all.set(name, value);
  }
  return all;
}

/** Where `name` of `file` is declared, following imports and re-exports. @returns {{file: string, name: string} | null} */
function resolve(file, name, depth = 0) {
  const entry = parsed(file);
  if (!entry || depth > 20) return null;
  if (entry.decls.has(name)) return { file, name };
  const imported = entry.imports.get(name);
  if (imported) return resolve(imported.file, imported.name, depth + 1);
  const exported = exportsOf(file).get(name);
  if (exported && "file" in exported && exported.file !== file) return resolve(exported.file, exported.name, depth + 1);
  return null;
}

/** The declarations `node` refers to, by file and name. @param {ts.Node} node @param {string} file */
function references(node, file) {
  /** @type {{file: string, name: string}[]} */
  const found = [];
  const visit = (/** @type {ts.Node} */ child) => {
    if (ts.isImportTypeNode(child)) {
      const literal = child.argument;
      if (ts.isLiteralTypeNode(literal) && ts.isStringLiteral(literal.literal) && child.qualifier) {
        const from = path.normalize(path.join(path.dirname(file), literal.literal.text));
        const first = ts.isIdentifier(child.qualifier) ? child.qualifier.text : leftmost(child.qualifier);
        const at = resolve(from, first);
        if (at) found.push(at);
      }
    } else if (ts.isTypeReferenceNode(child) || ts.isExpressionWithTypeArguments(child) || ts.isTypeQueryNode(child)) {
      const name = ts.isTypeReferenceNode(child)
        ? child.typeName
        : ts.isTypeQueryNode(child)
          ? child.exprName
          : child.expression;
      const first = ts.isIdentifier(name) ? name.text : leftmost(/** @type {any} */ (name));
      const at = first ? resolve(file, first) : null;
      if (at) found.push(at);
    }
    ts.forEachChild(child, visit);
  };
  visit(node);
  return found;
}

/** @param {ts.QualifiedName | ts.PropertyAccessExpression | ts.Identifier} name */
function leftmost(name) {
  let current = /** @type {any} */ (name);
  while (current && !ts.isIdentifier(current)) current = current.left ?? current.expression;
  return current?.text ?? "";
}

/** @param {ts.Statement[]} statements @param {ts.SourceFile} source */
function print(statements, source) {
  return statements.map((statement) => printer.printNode(ts.EmitHint.Unspecified, statement, source)).join("\n");
}

/** @param {ts.Statement[]} statements */
function saysExperimental(statements) {
  return statements.some((statement) =>
    ts.getJSDocCommentsAndTags(statement).some((doc) => /experimental/i.test(doc.getText())) ||
    /experimental/i.test(statement.getFullText().slice(0, statement.getStart() - statement.getFullStart())),
  );
}

/** @type {Record<string, {text: string, experimental: boolean}>} */
const entries = {};
/** @type {Map<string, string>} declaration (`file:name`) to the key it is listed under */
const listed = new Map();
/** @type {Map<string, string>} declaration (`file:name`) to its public name, for the exports */
const publicKeys = new Map();

/**
 * Adds a declaration and everything it references; `experimental` only marks what no stable
 * export reaches (the stable ones go first).
 * @param {string} key @param {{file: string, name: string}} at @param {boolean} experimental
 */
function add(key, at, experimental) {
  const work = [{ key, at }];
  while (work.length) {
    const { key: current, at: where } = /** @type {{key: string, at: {file: string, name: string}}} */ (work.pop());
    const id = `${where.file}:${where.name}`;
    if (listed.has(id)) continue;
    const entry = parsed(where.file);
    const statements = entry?.decls.get(where.name);
    if (!entry || !statements) continue;
    const listedAs = publicKeys.get(id) ?? current;
    listed.set(id, listedAs);
    entries[listedAs] = { text: print(statements, entry.source), experimental };
    for (const statement of statements) {
      for (const ref of references(statement, where.file)) work.push({ key: `${ref.file}:${ref.name}`, at: ref });
    }
  }
}

const roots = [...exportsOf("api/index.js")].map(([name, target]) => {
  /** @type {{key: string, at: {file: string, name: string}}[]} */
  const members = [];
  if ("namespace" in target) {
    for (const [inner, at] of exportsOf(target.namespace)) {
      const resolved = "file" in at ? resolve(at.file, at.name) : null;
      if (resolved) members.push({ key: `${name}.${inner}`, at: resolved });
    }
  } else {
    const resolved = resolve(target.file, target.name);
    if (resolved) members.push({ key: name, at: resolved });
  }
  const statements = members.flatMap(({ at }) => parsed(at.file)?.decls.get(at.name) ?? []);
  const typedefExperimental = target.file === "api/index.js" && saysExperimental(statements);
  return { name, members, experimental: EXPERIMENTAL_EXPORTS.has(name) || typedefExperimental };
});
const missing = [...EXPERIMENTAL_EXPORTS].filter((name) => !roots.some((root) => root.name === name));
if (missing.length) throw new Error(`EXPERIMENTAL_EXPORTS names no export of api/index.js: ${missing.join(", ")}`);
// Stable exports first, so a declaration both reach keeps its public name under the stable one.
for (const root of [...roots].sort((a, b) => Number(a.experimental) - Number(b.experimental))) {
  for (const { key, at } of root.members) {
    const id = `${at.file}:${at.name}`;
    if (!publicKeys.has(id)) publicKeys.set(id, key);
  }
}
for (const experimental of [false, true]) {
  for (const root of roots.filter((r) => r.experimental === experimental)) {
    for (const member of root.members) add(member.key, member.at, experimental);
  }
}

const version = /export const API_VERSION: "([^"]+)"/.exec(emitted.get("api/index.js") ?? "")?.[1];
if (!version) throw new Error("api/index.js exports no API_VERSION");
const sorted = Object.fromEntries(Object.entries(entries).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
process.stdout.write(`${JSON.stringify({ version, entries: sorted }, null, 1)}\n`);
