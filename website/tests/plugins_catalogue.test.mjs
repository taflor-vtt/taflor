// The plugins page's data side (website/src/assets/plugins/catalogue.js): version ranges,
// reading an index and filtering. Run by test_plugins_page.py with node --test.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  appendEach,
  compareVersions,
  filterListings,
  languagesOf,
  makeContext,
  parseVersion,
  readIndex,
  satisfies,
  satisfiesPep440,
  systemsOf,
  url,
} from "../src/assets/plugins/catalogue.js";

const HASH = "0123456789abcdef".repeat(4);
const context = makeContext({ release: "1.1.0", pluginApi: "1.0.0", serverApi: "1.1.0", protocol: "3" });

test("npm ranges as installs/semver.py reads them", () => {
  for (const [version, range, expected] of [
    ["1.0.0", "^1.0", true],
    ["1.0.0", "^1.1", false],
    ["1.4.2", "~1.4", true],
    ["1.5.0", "~1.4", false],
    ["0.2.5", "^0.2.3", true],
    ["0.3.0", "^0.2.3", false],
    ["0.0.3", "^0.0.3", true],
    ["0.0.4", "^0.0.3", false],
    ["1.0.0", ">=1.0.0 <2.0.0", true],
    ["2.0.0", ">=1.0.0 <2.0.0", false],
    ["2.0.0", "^1.0 || ^2.0", true],
    ["1.2.0", "1.x", true],
    ["1.2.0", "*", true],
    ["1.2.0", "", true],
    ["1.2.0", "1.0 - 1.2", true],
    ["1.3.0", "1.0 - 1.2", false],
    ["1.0.0", "> 0.9", true],
    ["1.0.0-beta.1", "^1.0.0", false],
    ["1.0.0-beta.2", ">=1.0.0-beta.1", true],
    ["1.0.0", "~>1.0", false],
    ["1.0.0", "^01.0", false],
  ]) {
    assert.equal(satisfies(version, range), expected, `${version} in ${range}`);
  }
  assert.equal(satisfies("1.0", "^1.0"), false);
  assert.equal(satisfies("1.0.0", undefined), false);
});

test("PEP 440 specifiers as extensions.satisfies reads them", () => {
  for (const [version, spec, expected] of [
    ["1.1.0", ">=1.1,<2", true],
    ["2.0.0", ">=1.1,<2", false],
    ["1.1.0", "~=1.0", true],
    ["2.0.0", "~=1.0", false],
    ["1.1.0", "==1.*", true],
    ["1.1.0", "!=1.1.0", false],
    ["1.1.0", "==1.1", true],
    ["1.1.0", ">=1.1,", false],
    ["1.1.0", "===1.1.0", false],
  ]) {
    assert.equal(satisfiesPep440(version, spec), expected, `${version} in ${spec}`);
  }
});

test("versions sort by semver precedence", () => {
  const sorted = ["1.0.0", "1.0.0-beta.2", "1.0.0-beta.10", "0.9.0", "1.0.0-alpha", "1.10.0"]
    .map(parseVersion)
    .sort(compareVersions)
    .map((v) => `${v.release.join(".")}${v.pre.length ? `-${v.pre.join(".")}` : ""}`);
  assert.deepEqual(sorted, ["0.9.0", "1.0.0-alpha", "1.0.0-beta.2", "1.0.0-beta.10", "1.0.0", "1.10.0"]);
});

function version(number, extra = {}) {
  return { version: number, sha256: HASH, api: "^1.0", tier: "content", download: `https://taflor.org/registry/files/x/${number}.zip`, ...extra };
}

const INDEX = {
  catalogueVersion: 1,
  plugins: [
    {
      id: "sea-patterns",
      title: { en: "Sea patterns", de: "Meeresmuster" },
      description: { en: "Cloth patterns of the sea." },
      kind: "content",
      category: "maps",
      tags: ["water"],
      license: "CC0-1.0",
      icon: "https://taflor.org/registry/files/sea-patterns/icon.svg",
      source: "javascript:alert(1)",
      bugs: "http://example.org/bugs",
      versions: [version("1.0.0", { status: "yanked", reason: "A broken tile." }), version("1.1.0", { verifiedWith: "1.1.0" })],
    },
    {
      id: "pbta-system",
      title: { en: "Powered by the Apocalypse" },
      kind: "system",
      status: "deprecated",
      reason: "Replaced.",
      versions: [{ version: "0.3.0", sha256: HASH, status: "blocked", reason: "Malware report.", reasonType: "malware" }],
    },
    {
      id: "ironmark",
      title: { en: "Ironmark" },
      kind: "system",
      category: "system",
      versions: [version("2.0.0", { tier: "iframe", protocol: [3] }), version("1.0.0", { tier: "iframe", status: "blocked", reason: "x", reasonType: "broken" })],
    },
    {
      id: "oracles",
      title: { en: "Oracles" },
      kind: "client",
      systems: [{ id: "ironmark", version: "^2.0" }],
      languages: ["en", "fr"],
      versions: [version("0.1.0", { tier: "iframe", protocol: [4] })],
    },
    { id: "gone", title: { en: "Gone" }, status: "blocked", reason: "x", reasonType: "license", versions: [version("1.0.0")] },
    { id: "starfield", title: "Starfield", versions: [version("0.1.0", { api: "^2.0" })] },
    { id: "Bad id", versions: [version("1.0.0")] },
    { id: "no-versions", versions: [{ version: "one" }] },
  ],
  extensions: [
    {
      id: "clocks-server",
      package: "taflor-clocks",
      plugin: "clocks",
      title: { en: "Progress clocks" },
      versions: [{ version: "1.0.0", download: "https://taflor.org/registry/files/clocks/taflor_clocks-1.0.0-py3-none-any.whl", sha256: HASH, api: ">=1.1,<2", protocol: [3] }],
    },
    { id: "sea-patterns", package: "sea", versions: [{ version: "1.0.0", sha256: HASH, api: ">=1", download: "https://x.org/a.whl" }] },
  ],
};

test("the index: taken-down listings and versions left out, the rest checked", () => {
  const listings = readIndex(INDEX, context);
  assert.deepEqual(
    listings.map((item) => item.id),
    ["clocks-server", "ironmark", "oracles", "sea-patterns", "starfield"],
  );
  const sea = listings.find((item) => item.id === "sea-patterns");
  assert.equal(sea.type, "plugin");
  assert.deepEqual(sea.versions.map((item) => [item.version, item.status]), [["1.1.0", "stable"], ["1.0.0", "yanked"]]);
  assert.equal(sea.versions[1].reason, "A broken tile.");
  assert.equal(sea.latest.version, "1.1.0");
  assert.equal(sea.tier, "content");
  assert.equal(sea.works, true);
  // Only https links: the javascript: and http: ones are dropped.
  assert.equal(sea.source, "");
  assert.equal(sea.bugs, "");
  assert.equal(sea.icon, "https://taflor.org/registry/files/sea-patterns/icon.svg");
  assert.deepEqual(sea.languages, ["en", "de"]);

  const ironmark = listings.find((item) => item.id === "ironmark");
  assert.equal(ironmark.type, "system");
  assert.deepEqual(ironmark.versions.map((item) => item.version), ["2.0.0"]);

  // Protocol 4 only: not for this release.
  assert.equal(listings.find((item) => item.id === "oracles").works, false);
  // Plugin API 2: not for this release; a bare string title counts as English.
  const starfield = listings.find((item) => item.id === "starfield");
  assert.equal(starfield.works, false);
  assert.deepEqual(starfield.title, { en: "Starfield" });

  const clocks = listings.find((item) => item.id === "clocks-server");
  assert.equal(clocks.type, "extension");
  assert.equal(clocks.tier, "server");
  assert.equal(clocks.package, "taflor-clocks");
  assert.equal(clocks.works, true);
  assert.equal(readIndex(INDEX, makeContext({ serverApi: "2.0.0", protocol: "3" })).find((item) => item.id === "clocks-server").works, false);
});

test("a deprecated listing keeps its reason, a yanked-only one doesn't count as working", () => {
  const [listing] = readIndex(
    { plugins: [{ id: "old-dice", status: "deprecated", reason: "Replaced.", versions: [version("0.5.0", { status: "yanked", reason: "x" })] }] },
    context,
  );
  assert.equal(listing.deprecated, true);
  assert.equal(listing.reason, "Replaced.");
  assert.equal(listing.works, false);
});

test("the list before version 1 is a bare array", () => {
  const listings = readIndex([{ id: "sea-patterns", versions: [version("1.0.0")] }], context);
  assert.equal(listings.length, 1);
  assert.throws(() => readIndex({ items: [] }, context), TypeError);
  assert.throws(() => readIndex(null, context), TypeError);
});

test("filters and search", () => {
  const listings = readIndex(INDEX, context);
  const ids = (filters) => filterListings(listings, filters, "en").map((item) => item.id);
  assert.deepEqual(ids({}), ["ironmark", "oracles", "clocks-server", "sea-patterns", "starfield"]);
  assert.deepEqual(ids({ q: "MEERES" }), ["sea-patterns"]);
  assert.deepEqual(ids({ q: "sea cloth" }), ["sea-patterns"]);
  assert.deepEqual(ids({ q: "water" }), ["sea-patterns"]);
  assert.deepEqual(ids({ q: "taflor-clocks" }), ["clocks-server"]);
  assert.deepEqual(ids({ type: "system" }), ["ironmark"]);
  assert.deepEqual(ids({ type: "extension" }), ["clocks-server"]);
  assert.deepEqual(ids({ category: "maps" }), ["sea-patterns"]);
  assert.deepEqual(ids({ system: "ironmark" }), ["ironmark", "oracles"]);
  assert.deepEqual(ids({ tier: "iframe" }), ["ironmark", "oracles"]);
  assert.deepEqual(ids({ lang: "fr" }), ["oracles"]);
  assert.deepEqual(ids({ works: "1" }), ["ironmark", "clocks-server", "sea-patterns"]);
  assert.deepEqual(systemsOf(listings, "en"), [["ironmark", "Ironmark"]]);
  assert.deepEqual(languagesOf(listings), ["de", "en", "fr"]);
});

test("links: https or a path on this site, nothing a browser reads as another host", () => {
  for (const value of ["https://lorebase.eu/taflor/plugins", "/registry/files/sea/icon.svg", "/docs/?a=b#c"]) {
    assert.equal(url(value), value);
  }
  for (const value of [
    "//evil.example/x",
    "/\\evil.example/x",
    "\\\\evil.example",
    "/\t/evil.example",
    "/\n/evil.example",
    " //evil.example",
    "\u0000//evil.example",
    "http://example.org/",
    "javascript:alert(1)",
    "java\tscript:alert(1)",
    "data:image/svg+xml,<svg/>",
    "evil.example",
    "",
  ]) {
    assert.equal(url(value), "", JSON.stringify(value));
  }
  // Tabs and spaces a browser would drop are dropped from what is kept.
  assert.equal(url("/a\tb"), "/ab");
  assert.equal(url(42), "");
});

test("a very long list is appended one by one, not spread into one call", () => {
  const parent = {
    count: 0,
    append(...nodes) {
      this.count += nodes.length;
    },
  };
  const items = Array.from({ length: 200000 }, (_, i) => i);
  assert.equal(appendEach(parent, items, (i) => ({ i })).count, 200000);
});
