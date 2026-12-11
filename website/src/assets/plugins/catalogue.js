// The plugins page's data side: reads a catalogue index (catalogue/v1, SPEC §10.12, and the bare
// list of the catalogues before version 1), tells which versions work with this Taflor release,
// and filters. No DOM, so node --test runs it (website/tests/plugins_catalogue.test.mjs).
//
// The index comes from the registry. Nothing in it is trusted: every field is checked for its
// type, and a listing that doesn't fit is left out instead of breaking the page.

/** The trust tiers in rising order, server extensions last (SPEC §10.4, §9). */
export const TIERS = ["content", "skin", "iframe", "module", "server"];

/** The categories of manifest v2 (`$defs/category`), in the order the filter lists them. */
export const CATEGORIES = ["system", "dice", "props", "maps", "tokens", "ui", "sound", "content", "tools"];

/** What a listing is: a plugin (content, skin or client), a game system or a server extension. */
export const TYPES = ["plugin", "system", "extension"];

// -- semver ranges, as installs/semver.py (npm's grammar) ----------------------------------------

const NUMBER = "0|[1-9]\\d*";
const IDENTIFIER = "0|[1-9]\\d*|\\d*[a-zA-Z-][0-9a-zA-Z-]*";
const PRERELEASE = `(?:${IDENTIFIER})(?:\\.(?:${IDENTIFIER}))*`;
const BUILD = "[0-9a-zA-Z-]+(?:\\.[0-9a-zA-Z-]+)*";
const VERSION_RE = new RegExp(`^(${NUMBER})\\.(${NUMBER})\\.(${NUMBER})(?:-(${PRERELEASE}))?(?:\\+(${BUILD}))?$`);
const PART = `${NUMBER}|x|X|\\*`;
const PARTIAL_RE = new RegExp(
  `^v?(${PART})(?:\\.(${PART})(?:\\.(${PART})(?:-(${PRERELEASE}))?(?:\\+(${BUILD}))?)?)?$`,
);
const COMPARATOR_RE = /^(<=|>=|<|>|=|~|\^)?\s*(\S+)$/;
const HYPHEN_RE = /^(\S+)\s+-\s+(\S+)$/;

function identifiers(text) {
  if (!text) return [];
  return text.split(".").map((part) => (/^\d+$/.test(part) ? Number(part) : part));
}

/** The version `text` as `{release: [major, minor, patch], pre: [...]}`, or null. */
export function parseVersion(text) {
  const match = typeof text === "string" ? VERSION_RE.exec(text) : null;
  if (!match) return null;
  return { release: [Number(match[1]), Number(match[2]), Number(match[3])], pre: identifiers(match[4]) };
}

function version(major, minor, patch, pre = []) {
  return { release: [major, minor, patch], pre };
}

/** Semver precedence: negative, zero or positive, like a sort comparator. */
export function compareVersions(a, b) {
  for (let i = 0; i < 3; i += 1) {
    if (a.release[i] !== b.release[i]) return a.release[i] - b.release[i];
  }
  if (!a.pre.length || !b.pre.length) return (a.pre.length ? -1 : 0) - (b.pre.length ? -1 : 0);
  for (let i = 0; i < Math.max(a.pre.length, b.pre.length); i += 1) {
    const x = a.pre[i];
    const y = b.pre[i];
    if (x === undefined) return -1;
    if (y === undefined) return 1;
    if (x === y) continue;
    if (typeof x === "number" && typeof y === "number") return x - y;
    if (typeof x === "number") return -1;
    if (typeof y === "number") return 1;
    return x < y ? -1 : 1;
  }
  return 0;
}

function partial(text) {
  const match = PARTIAL_RE.exec(text);
  if (!match) throw new RangeError(text);
  const parts = match.slice(1, 4).map((part) => (part === undefined || /^[xX*]$/.test(part) ? null : Number(part)));
  for (let i = 1; i < 3; i += 1) if (parts[i - 1] === null) parts[i] = null;
  const pre = identifiers(match[4]);
  if (pre.length && parts.includes(null)) throw new RangeError(text);
  return [...parts, pre];
}

const LOWEST = version(0, 0, 0, [0]);
const ANY = [[">=", version(0, 0, 0)]];

function xBounds(major, minor) {
  if (minor === null) return [version(major, 0, 0), version(major + 1, 0, 0, [0])];
  return [version(major, minor, 0), version(major, minor + 1, 0, [0])];
}

function tilde(major, minor, patch, pre) {
  if (major === null) return ANY;
  if (minor === null) {
    const [low, high] = xBounds(major, null);
    return [[">=", low], ["<", high]];
  }
  return [[">=", version(major, minor, patch ?? 0, pre)], ["<", version(major, minor + 1, 0, [0])]];
}

function caret(major, minor, patch, pre) {
  if (major === null) return ANY;
  if (minor === null) {
    const [low, high] = xBounds(major, null);
    return [[">=", low], ["<", high]];
  }
  const low = version(major, minor, patch ?? 0, pre);
  let high;
  if (major > 0) high = version(major + 1, 0, 0, [0]);
  else if (minor > 0 || patch === null) high = version(0, minor + 1, 0, [0]);
  else high = version(0, 0, patch + 1, [0]);
  return [[">=", low], ["<", high]];
}

function comparator(token) {
  const match = COMPARATOR_RE.exec(token);
  if (!match) throw new RangeError(token);
  const operator = match[1];
  const [major, minor, patch, pre] = partial(match[2]);
  if (operator === "~") return tilde(major, minor, patch, pre);
  if (operator === "^") return caret(major, minor, patch, pre);
  if (major === null) return operator === "<" || operator === ">" ? [["<", LOWEST]] : ANY;
  if (minor === null || patch === null) {
    const [low, high] = xBounds(major, minor);
    if (!operator || operator === "=") return [[">=", low], ["<", high]];
    if (operator === ">") return [[">=", version(...high.release)]];
    if (operator === ">=") return [[">=", low]];
    if (operator === "<") return [["<", version(...low.release, [0])]];
    return [["<", high]];
  }
  return [[operator || "=", version(major, minor, patch, pre)]];
}

function hyphen(left, right) {
  const [lowMajor, lowMinor, lowPatch, lowPre] = partial(left);
  const [highMajor, highMinor, highPatch, highPre] = partial(right);
  const comparators = [];
  if (lowMajor !== null) comparators.push([">=", version(lowMajor, lowMinor ?? 0, lowPatch ?? 0, lowPre)]);
  if (highMajor !== null) {
    if (highMinor === null || highPatch === null) comparators.push(["<", xBounds(highMajor, highMinor)[1]]);
    else comparators.push(["<=", version(highMajor, highMinor, highPatch, highPre)]);
  }
  return comparators.length ? comparators : ANY;
}

function comparatorSet(text) {
  if (text === "") return ANY;
  const range = HYPHEN_RE.exec(text);
  if (range) return hyphen(range[1], range[2]);
  return text
    .replace(/(<=|>=|<|>|=|~|\^)\s+/g, "$1")
    .split(/\s+/)
    .flatMap(comparator);
}

const TESTS = {
  "<": (c) => c < 0,
  "<=": (c) => c <= 0,
  ">": (c) => c > 0,
  ">=": (c) => c >= 0,
  "=": (c) => c === 0,
};

function setHolds(comparators, wanted) {
  if (!comparators.every(([operator, bound]) => TESTS[operator](compareVersions(wanted, bound)))) return false;
  if (!wanted.pre.length) return true;
  return comparators.some(
    ([, bound]) => bound.pre.length && bound.release.every((part, i) => part === wanted.release[i]),
  );
}

/** Whether the version `text` lies in the npm-style `range`; false for a malformed one. */
export function satisfies(text, range) {
  const wanted = parseVersion(text);
  if (!wanted || typeof range !== "string") return false;
  try {
    return range.split("||").some((part) => setHolds(comparatorSet(part.trim()), wanted));
  } catch {
    return false;
  }
}

// -- PEP 440 specifiers, as extensions.satisfies (a server extension's server API range) --------

const CLAUSE = /^(~=|==|!=|<=|>=|<|>)\s*(\d+(?:\.\d+)*)(\.\*)?$/;

function padded(a, b) {
  const width = Math.max(a.length, b.length);
  return [[...a, ...Array(width - a.length).fill(0)], [...b, ...Array(width - b.length).fill(0)]];
}

function compareReleases(a, b) {
  const [x, y] = padded(a, b);
  for (let i = 0; i < x.length; i += 1) if (x[i] !== y[i]) return x[i] - y[i];
  return 0;
}

/** Whether the release `text` ("1.1.0") lies in the PEP 440 specifier `spec` (">=1.1,<2"). */
export function satisfiesPep440(text, spec) {
  if (typeof text !== "string" || typeof spec !== "string" || !/^\d+(\.\d+)*$/.test(text)) return false;
  const release = text.split(".").map(Number);
  const clauses = spec.split(",").map((clause) => clause.trim());
  if (!clauses.every(Boolean)) return false;
  return clauses.every((clause) => {
    const match = CLAUSE.exec(clause);
    if (!match) return false;
    const [, operator, targetText, wildcard] = match;
    const target = targetText.split(".").map(Number);
    if (wildcard) {
      if (operator !== "==" && operator !== "!=") return false;
      const prefix = target.map((_, i) => release[i] ?? 0);
      return prefix.every((part, i) => part === target[i]) === (operator === "==");
    }
    if (operator === "~=") {
      if (target.length < 2) return false;
      const head = target.slice(0, -1);
      return compareReleases(release, target) >= 0 && head.every((part, i) => (release[i] ?? 0) === part);
    }
    const c = compareReleases(release, target);
    return { "==": c === 0, "!=": c !== 0, "<=": c <= 0, ">=": c >= 0, "<": c < 0, ">": c > 0 }[operator];
  });
}

// -- reading the index ---------------------------------------------------------------------------

const ID_RE = /^[a-z0-9][a-z0-9-]{1,31}$/;
const LANG_RE = /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$/;

function text(value) {
  return typeof value === "string" && value.trim() ? value : "";
}

/** Text per language as an object (a plain string counts as English). */
function localized(value) {
  if (typeof value === "string") return value.trim() ? { en: value } : {};
  if (!value || typeof value !== "object" || Array.isArray(value)) return {};
  const result = {};
  for (const [lang, entry] of Object.entries(value)) {
    if (LANG_RE.test(lang) && text(entry)) result[lang] = entry;
  }
  return result;
}

/** `value` in `lang`, else in English, else in any language there is. */
export function pick(value, lang) {
  if (!value) return "";
  return value[lang] || value.en || Object.values(value)[0] || "";
}

// What a browser ignores in a URL: leading C0 controls and spaces, tabs and newlines anywhere.
// Dropping all of them, as Taflor's note sanitiser does (note_markup.py), is stricter.
const URL_IGNORED = /[\x00-\x20]/g;
// "//host" and "/\host" (a browser reads "\" as "/"): another site, without a scheme.
const OTHER_HOST = /^[/\\]{2}/;
const BASE = "https://site.invalid";

/** An https URL, or a path on this site; anything else gives "". */
export function url(value) {
  if (!text(value)) return "";
  const cleaned = value.replace(URL_IGNORED, "");
  if (OTHER_HOST.test(cleaned)) return "";
  try {
    const resolved = new URL(cleaned, BASE);
    if (cleaned.startsWith("/")) return resolved.origin === BASE ? cleaned : "";
    return /^https:/i.test(cleaned) && resolved.protocol === "https:" ? cleaned : "";
  } catch {
    return "";
  }
}

/** `make(item)` of every item appended to `parent`, one by one: spreading them into one call
 *  would hit the call-stack limit for a very long list. */
export function appendEach(parent, items, make) {
  for (const item of items) parent.append(make(item));
  return parent;
}

function list(value) {
  return Array.isArray(value) ? value : [];
}

/** What a page needs to judge compatibility: Taflor's release and the versions it speaks. */
export function makeContext({ release = "", pluginApi = "", serverApi = "", protocol = "" } = {}) {
  return { release, pluginApi, serverApi, protocol: Number(protocol) || 0 };
}

function versionWorks(entry, type, context) {
  const protocols = list(entry.protocol);
  if (protocols.length && !protocols.includes(context.protocol)) return false;
  if (!entry.api) return false;
  return type === "extension" ? satisfiesPep440(context.serverApi, entry.api) : satisfies(context.pluginApi, entry.api);
}

function readVersion(raw, type, listing, context) {
  if (!raw || typeof raw !== "object") return null;
  const parsed = parseVersion(raw.version);
  if (!parsed) return null;
  const status = ["yanked", "blocked"].includes(raw.status) ? raw.status : "stable";
  // A blocked version is taken down: the page leaves it out (SPEC §10.12).
  if (status === "blocked") return null;
  const tier = type === "extension" ? "server" : TIERS.includes(raw.tier) ? raw.tier : TIERS.includes(listing.tier) ? listing.tier : "";
  const entry = {
    version: raw.version,
    parsed,
    status,
    reason: status === "yanked" ? text(raw.reason) : "",
    api: text(raw.api),
    tier,
    kind: text(raw.kind),
    protocol: list(raw.protocol).filter(Number.isInteger),
    verifiedWith: parseVersion(raw.verifiedWith) ? raw.verifiedWith : "",
    published: text(raw.published),
    manifest: url(raw.manifest),
    download: url(raw.download),
    sha256: /^[0-9a-f]{64}$/.test(raw.sha256 || "") ? raw.sha256 : "",
    size: Number.isInteger(raw.size) && raw.size > 0 ? raw.size : 0,
    dependencies: list(raw.dependencies).filter((item) => text(item)),
  };
  entry.works = versionWorks(entry, type, context);
  return entry;
}

function readListing(raw, type, context) {
  if (!raw || typeof raw !== "object" || !ID_RE.test(raw.id || "")) return null;
  // A blocked listing is taken down as a whole.
  if (raw.status === "blocked") return null;
  const versions = list(raw.versions)
    .map((item) => readVersion(item, type, raw, context))
    .filter(Boolean)
    .sort((a, b) => compareVersions(b.parsed, a.parsed));
  if (!versions.length) return null;
  const latest = versions.find((item) => item.status === "stable") || versions[0];
  const pluginKind = text(raw.kind) || latest.kind;
  if (type === "plugin" && pluginKind === "system") type = "system";
  const title = localized(raw.title);
  const description = localized(raw.description);
  const languages = list(raw.languages).filter((lang) => typeof lang === "string" && LANG_RE.test(lang));
  const media = list(raw.media)
    .filter((item) => item && ["screenshot", "cover", "video"].includes(item.type) && url(item.url))
    .map((item) => ({ type: item.type, url: url(item.url), caption: localized(item.caption) }));
  const systems = list(raw.systems)
    .filter((item) => item && ID_RE.test(item.id || ""))
    .map((item) => ({ id: item.id, version: text(item.version) }));
  const tags = list(raw.tags).filter((tag) => text(tag)).slice(0, 8);
  const listing = {
    id: raw.id,
    type,
    pluginKind,
    title,
    description,
    category: CATEGORIES.includes(raw.category) ? raw.category : "",
    tags,
    systems,
    // The languages its texts cover: as the listing says, else those of its title and description.
    languages: languages.length ? languages : [...new Set([...Object.keys(title), ...Object.keys(description)])],
    license: text(raw.license),
    icon: url(raw.icon),
    media,
    homepage: url(raw.homepage),
    source: url(raw.source),
    bugs: url(raw.bugs),
    owner: text(raw.owner),
    package: type === "extension" ? text(raw.package) : "",
    plugin: type === "extension" && ID_RE.test(raw.plugin || "") ? raw.plugin : "",
    deprecated: raw.status === "deprecated",
    reason: raw.status === "deprecated" ? text(raw.reason) : "",
    versions,
    latest,
    tier: latest.tier,
    works: versions.some((item) => item.status === "stable" && item.works),
  };
  listing.search = [
    listing.id,
    ...Object.values(title),
    ...Object.values(description),
    ...tags,
    listing.package,
  ]
    .join("\n")
    .toLowerCase();
  return listing;
}

/** The listings of `index` (the parsed index.json) that the page shows, sorted by id. Throws a
 *  TypeError for something that is no catalogue at all. */
export function readIndex(index, context) {
  let plugins;
  let extensions = [];
  if (Array.isArray(index)) {
    plugins = index;
  } else if (index && typeof index === "object" && Array.isArray(index.plugins)) {
    plugins = index.plugins;
    extensions = list(index.extensions);
  } else {
    throw new TypeError("not a catalogue");
  }
  const seen = new Set();
  const listings = [];
  for (const [raws, type] of [
    [plugins, "plugin"],
    [extensions, "extension"],
  ]) {
    for (const raw of raws) {
      const listing = readListing(raw, type, context);
      // Plugins and extensions share one namespace of ids (SPEC §9.2): the first one wins.
      if (listing && !seen.has(listing.id)) {
        seen.add(listing.id);
        listings.push(listing);
      }
    }
  }
  return listings.sort((a, b) => (a.id < b.id ? -1 : 1));
}

/** The game systems the listings are made for: the system plugins and every id a listing's
 *  `systems` names, as `[id, title]` sorted by title. */
export function systemsOf(listings, lang) {
  const titles = new Map();
  for (const listing of listings) {
    for (const system of listing.systems) if (!titles.has(system.id)) titles.set(system.id, system.id);
  }
  for (const listing of listings) {
    if (listing.type === "system") titles.set(listing.id, pick(listing.title, lang) || listing.id);
  }
  return [...titles].sort((a, b) => a[1].localeCompare(b[1], lang));
}

/** The languages the listings cover, sorted. */
export function languagesOf(listings) {
  return [...new Set(listings.flatMap((listing) => listing.languages))].sort();
}

/** The listings that pass `filters` ({q, type, category, system, tier, lang, works}), sorted by
 *  their title in `lang`. */
export function filterListings(listings, filters, lang) {
  const words = (filters.q || "").toLowerCase().split(/\s+/).filter(Boolean);
  return listings
    .filter((listing) => {
      if (filters.type && listing.type !== filters.type) return false;
      if (filters.category && listing.category !== filters.category) return false;
      if (filters.tier && listing.tier !== filters.tier) return false;
      if (filters.lang && !listing.languages.includes(filters.lang)) return false;
      if (filters.works && !listing.works) return false;
      if (filters.system) {
        const forIt = listing.id === filters.system || listing.systems.some((system) => system.id === filters.system);
        if (!forIt) return false;
      }
      return words.every((word) => listing.search.includes(word));
    })
    .sort((a, b) => (pick(a.title, lang) || a.id).localeCompare(pick(b.title, lang) || b.id, lang));
}
