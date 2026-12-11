// The plugins page (/plugins/, /de/plugins/): fetches the registry's index at runtime and shows
// it as tiles with live search and filters, and one listing in detail at ?p=<id>. The filters
// live in the query string too, so a search can be shared. The page is static HTML, the CSP
// allows scripts and fetches from this site only, and every text from the index goes into the
// page as text, never as markup.

import {
  appendEach,
  CATEGORIES,
  TIERS,
  filterListings,
  languagesOf,
  makeContext,
  pick,
  readIndex,
  systemsOf,
} from "./catalogue.js";

const LANG = document.documentElement.lang === "de" ? "de" : "en";

const TEXT = {
  en: {
    loading: "Loading the catalogue.",
    missingTitle: "The catalogue isn't published yet",
    missing:
      "The official catalogue goes online together with the registry. Until then, plugins install from a manifest URL, a release archive or a catalogue of your own.",
    missingLink: "Ways to install a plugin",
    errorTitle: "The catalogue couldn't be loaded",
    error: (detail) => `The request for the index failed (${detail}). Reload the page to try again, or open the raw index.`,
    unreadable: "the file is no catalogue",
    network: "no answer",
    rawIndex: "The raw index",
    emptyTitle: "The catalogue is empty so far",
    empty: "No plugin, system or server extension is listed yet.",
    count: (shown, total) => (shown === total ? `${total} ${total === 1 ? "listing" : "listings"}` : `${shown} of ${total} listings`),
    none: "Nothing matches the search and the filters.",
    clear: "Clear the search and the filters",
    any: { category: "Any category", system: "Any system", tier: "Any tier", lang: "Any language" },
    types: { plugin: "Plugin", system: "Game system", extension: "Server extension" },
    tiers: { content: "Content", skin: "Skin", iframe: "Sandboxed", module: "Code", server: "Server" },
    categories: {
      system: "Game systems",
      dice: "Dice",
      props: "3D objects",
      maps: "Maps",
      tokens: "Tokens",
      ui: "Interface",
      sound: "Sound and music",
      content: "Content",
      tools: "Tools",
    },
    tierLabel: "Tier",
    licence: "Licence",
    systems: "Made for",
    anySystem: "any system",
    notForRelease: (release) => `Not for Taflor ${release}`,
    deprecated: "No longer maintained",
    back: "All plugins",
    notFoundTitle: "Not in the catalogue",
    notFound: (id) => `The catalogue has no listing with the id ${id}. It may have been removed, or the link is mistyped.`,
    deprecatedNote: (reason) => `No longer maintained${reason ? `: ${reason}` : "."}`,
    shots: "Screenshots",
    shot: (n, title) => `Screenshot ${n} of ${title}`,
    video: "Video",
    facts: "Details",
    category: "Category",
    tags: "Tags",
    languages: "Languages",
    owner: "Maintained by",
    source: "Source code",
    bugs: "Report a problem",
    homepage: "Website",
    package: "Python package",
    belongsTo: "Belongs to the plugin",
    install: "Install",
    installPlugin: (index) => [
      "In Taflor, open Management > Plugins > Install a plugin > Catalogues. The catalogue is listed there when the instance's setting ",
      code("plugins.catalogs"),
      " names ",
      index,
      ".",
    ],
    installManifest: (version) => `Or enter the manifest URL of version ${version} under Install a plugin > Manifest URL:`,
    installExtension: () => [
      "An instance admin installs a server extension with ",
      code("taflor extension install"),
      " or under Management > Server extensions, and then restarts Taflor.",
    ],
    installExtensionLink: "Installing an extension",
    wheel: (version) => `The wheel of version ${version}:`,
    dependencies: "It depends on:",
    noInstallable: "Every version of it is yanked, so no catalogue offers it for a new install.",
    tierNotes: {
      content: "Content only: pictures, patterns and data, no code.",
      skin: "A skin: style sheets and pictures that change the look, no code.",
      iframe: "Its code runs in a sandboxed frame, cut off from the table page.",
      module: "Its code runs in the table page itself, so only an instance admin can install it, after confirming they trust it.",
      server: "It runs on the server as Python code, with the server's rights.",
    },
    versions: "Versions",
    version: "Version",
    published: "Published",
    pluginApi: "Plugin API",
    serverApi: "Server API",
    worksWith: (release) => `Taflor ${release}`,
    yes: "works",
    no: "doesn't",
    notes: "Notes",
    yanked: (reason) => `Yanked${reason ? `: ${reason}` : ""}`,
    tested: (version) => `tested with ${version}`,
    pageTitle: (title) => `${title}: Taflor plugins`,
  },
  de: {
    loading: "Der Katalog wird geladen.",
    missingTitle: "Der Katalog ist noch nicht veröffentlicht",
    missing:
      "Der offizielle Katalog geht zusammen mit der Registry online. Bis dahin installiert man Plugins über eine Manifest-URL, ein Release-Archiv oder einen eigenen Katalog.",
    missingLink: "Wege, ein Plugin zu installieren",
    errorTitle: "Der Katalog ließ sich nicht laden",
    error: (detail) =>
      `Die Anfrage nach dem Index ist fehlgeschlagen (${detail}). Lade die Seite neu, um es noch einmal zu versuchen, oder öffne den Index direkt.`,
    unreadable: "die Datei ist kein Katalog",
    network: "keine Antwort",
    rawIndex: "Der Index als JSON",
    emptyTitle: "Der Katalog ist noch leer",
    empty: "Bisher ist kein Plugin, kein System und keine Servererweiterung eingetragen.",
    count: (shown, total) => (shown === total ? `${total} ${total === 1 ? "Eintrag" : "Einträge"}` : `${shown} von ${total} Einträgen`),
    none: "Zu der Suche und den Filtern passt nichts.",
    clear: "Suche und Filter zurücksetzen",
    any: { category: "Alle Kategorien", system: "Alle Systeme", tier: "Alle Stufen", lang: "Alle Sprachen" },
    types: { plugin: "Plugin", system: "Spielsystem", extension: "Servererweiterung" },
    tiers: { content: "Inhalt", skin: "Skin", iframe: "Sandbox", module: "Code", server: "Server" },
    categories: {
      system: "Spielsysteme",
      dice: "Würfel",
      props: "3D-Objekte",
      maps: "Karten",
      tokens: "Token",
      ui: "Oberfläche",
      sound: "Klang und Musik",
      content: "Inhalte",
      tools: "Werkzeuge",
    },
    tierLabel: "Stufe",
    licence: "Lizenz",
    systems: "Für",
    anySystem: "jedes System",
    notForRelease: (release) => `Nicht für Taflor ${release}`,
    deprecated: "Wird nicht mehr gepflegt",
    back: "Alle Plugins",
    notFoundTitle: "Nicht im Katalog",
    notFound: (id) => `Im Katalog steht kein Eintrag mit der ID ${id}. Vielleicht wurde er entfernt, oder der Link hat einen Tippfehler.`,
    deprecatedNote: (reason) => `Wird nicht mehr gepflegt${reason ? `: ${reason}` : "."}`,
    shots: "Bildschirmfotos",
    shot: (n, title) => `Bildschirmfoto ${n} von ${title}`,
    video: "Video",
    facts: "Angaben",
    category: "Kategorie",
    tags: "Schlagwörter",
    languages: "Sprachen",
    owner: "Gepflegt von",
    source: "Quellcode",
    bugs: "Problem melden",
    homepage: "Website",
    package: "Python-Paket",
    belongsTo: "Gehört zum Plugin",
    install: "Installieren",
    installPlugin: (index) => [
      "In Taflor unter Verwaltung > Plugins > Plugin installieren > Kataloge. Dort steht der Katalog, sobald die Einstellung ",
      code("plugins.catalogs"),
      " der Instanz ",
      index,
      " nennt.",
    ],
    installManifest: (version) => `Oder die Manifest-URL von Version ${version} unter Plugin installieren > Manifest-URL eingeben:`,
    installExtension: () => [
      "Eine Servererweiterung installiert ein Admin der Instanz mit ",
      code("taflor extension install"),
      " oder unter Verwaltung > Servererweiterungen und startet Taflor dann neu.",
    ],
    installExtensionLink: "Eine Erweiterung installieren",
    wheel: (version) => `Das Wheel von Version ${version}:`,
    dependencies: "Es braucht:",
    noInstallable: "Alle Versionen sind zurückgezogen, deshalb bietet kein Katalog es für eine neue Installation an.",
    tierNotes: {
      content: "Nur Inhalt: Bilder, Muster und Daten, kein Code.",
      skin: "Ein Skin: Stylesheets und Bilder, die das Aussehen ändern, kein Code.",
      iframe: "Sein Code läuft in einem abgeschotteten Frame, getrennt von der Tischseite.",
      module:
        "Sein Code läuft in der Tischseite selbst. Deshalb kann es nur ein Admin der Instanz installieren, und nur mit der Bestätigung, dass der Code vertrauenswürdig ist.",
      server: "Es läuft als Python-Code auf dem Server, mit den Rechten des Servers.",
    },
    versions: "Versionen",
    version: "Version",
    published: "Veröffentlicht",
    pluginApi: "Plugin-API",
    serverApi: "Server-API",
    worksWith: (release) => `Taflor ${release}`,
    yes: "passt",
    no: "passt nicht",
    notes: "Hinweise",
    yanked: (reason) => `Zurückgezogen${reason ? `: ${reason}` : ""}`,
    tested: (version) => `getestet mit ${version}`,
    pageTitle: (title) => `${title}: Taflor-Plugins`,
  },
}[LANG];

const FILTERS = ["q", "type", "category", "system", "tier", "lang", "works"];

const main = document.getElementById("main");
const finder = document.getElementById("finder");
const search = document.getElementById("finder-q");
const filters = document.getElementById("filters");
const results = document.getElementById("results");
const tiles = document.getElementById("tiles");
const status = document.getElementById("results-status");
const notice = document.getElementById("catalogue-notice");
const detail = document.getElementById("detail");
const baseTitle = document.title;
// Fetched from this site (the CSP allows no other), shown as the official address an admin enters
// in plugins.catalogs, whichever host (www, a preview, a mirror) serves the page.
const indexUrl = new URL(main.dataset.index, location.href).href;
const catalogueUrl = main.dataset.catalogue;
const context = makeContext({
  release: main.dataset.release,
  pluginApi: main.dataset.pluginApi,
  serverApi: main.dataset.serverApi,
  protocol: main.dataset.protocol,
});

let listings = [];
let systemTitles = new Map();
let state = readState();

// -- small DOM helpers ---------------------------------------------------------------------------

/** `children` without the empty ones, for replaceChildren (which would print "null"). */
function present(...children) {
  return children.flat().filter((child) => child !== null && child !== undefined && child !== false && child !== "");
}

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === false || value === null || value === undefined) continue;
    if (name === "class") node.className = value;
    else node.setAttribute(name, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false || child === "") continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

/** An image only from this site: the CSP allows no other, and the registry mirrors icons and
 *  screenshots to taflor.org. */
function local(url) {
  try {
    return new URL(url, location.href).origin === location.origin;
  } catch {
    return false;
  }
}

function external(href, label) {
  return el("a", { href, rel: "noopener noreferrer" }, label);
}

function code(text) {
  return el("code", {}, text);
}

// -- state in the query string -------------------------------------------------------------------

function readState() {
  const params = new URLSearchParams(location.search);
  const next = { p: params.get("p") || "" };
  for (const name of FILTERS) next[name] = params.get(name) || "";
  next.works = next.works === "1" ? "1" : "";
  return next;
}

function query(withDetail) {
  const params = new URLSearchParams();
  for (const name of FILTERS) if (state[name]) params.set(name, state[name]);
  if (withDetail) params.set("p", withDetail);
  const text = params.toString();
  return text ? `?${text}` : location.pathname;
}

// -- pieces of a listing -------------------------------------------------------------------------

function icon(listing, size) {
  const title = pick(listing.title, LANG) || listing.id;
  if (listing.icon && local(listing.icon)) {
    return el("span", { class: `piece piece-${size}` }, el("img", { src: listing.icon, alt: "", width: 64, height: 64, loading: "lazy" }));
  }
  // No icon: the first letter, like a piece with a rune on it.
  return el("span", { class: `piece piece-${size} piece-letter`, "aria-hidden": "true" }, [...title][0].toUpperCase());
}

function tierBadge(tier) {
  const level = TIERS.indexOf(tier) + 1;
  if (!level) return null;
  const pips = el("span", { class: "pips", "aria-hidden": "true" });
  for (let i = 0; i < TIERS.length; i += 1) pips.append(el("i"));
  return el(
    "span",
    { class: "tier", "data-level": level },
    pips,
    el("span", { class: "visually-hidden" }, `${TEXT.tierLabel}: `),
    TEXT.tiers[tier],
  );
}

function typeBadge(listing) {
  return el("span", { class: `type type-${listing.type}` }, TEXT.types[listing.type]);
}

function systemNames(listing) {
  if (listing.type !== "plugin") return "";
  if (!listing.systems.length) return TEXT.anySystem;
  return listing.systems.map((system) => systemTitles.get(system.id) || system.id).join(", ");
}

function tile(listing) {
  const title = pick(listing.title, LANG) || listing.id;
  const meta = el("dl", { class: "tile-meta" });
  if (listing.license) meta.append(el("div", {}, el("dt", {}, TEXT.licence), el("dd", {}, listing.license)));
  // On a tile, only a plugin made for particular systems says so.
  if (listing.systems.length) meta.append(el("div", {}, el("dt", {}, TEXT.systems), el("dd", {}, systemNames(listing))));
  const flags = [];
  if (listing.deprecated) flags.push(el("p", { class: "flag" }, TEXT.deprecated));
  else if (!listing.works) flags.push(el("p", { class: "flag" }, TEXT.notForRelease(context.release)));
  return el(
    "li",
    {},
    el(
      "article",
      { class: `tile tile-${listing.type}`, "aria-labelledby": `tile-${listing.id}` },
      icon(listing, "small"),
      el(
        "div",
        { class: "tile-body" },
        el("h3", { id: `tile-${listing.id}` }, el("a", { href: query(listing.id), "data-open": listing.id }, title)),
        el("p", { class: "tile-text" }, pick(listing.description, LANG)),
        el("p", { class: "badges" }, typeBadge(listing), tierBadge(listing.tier)),
        meta.childElementCount ? meta : null,
        flags,
      ),
    ),
  );
}

// -- the list ------------------------------------------------------------------------------------

function fillSelect(select, options, chosen) {
  const first = select.options[0];
  select.replaceChildren(first);
  for (const [value, label] of options) select.append(el("option", { value }, label));
  select.value = options.some(([value]) => value === chosen) ? chosen : "";
}

function setUpFilters() {
  const present = new Set(listings.map((listing) => listing.category));
  const form = filters.elements;
  form.category.options[0].textContent = TEXT.any.category;
  fillSelect(
    form.category,
    CATEGORIES.filter((category) => present.has(category)).map((category) => [category, TEXT.categories[category]]),
    state.category,
  );
  form.system.options[0].textContent = TEXT.any.system;
  fillSelect(form.system, [...systemTitles], state.system);
  form.tier.options[0].textContent = TEXT.any.tier;
  fillSelect(
    form.tier,
    TIERS.map((tier) => [tier, TEXT.tiers[tier]]),
    state.tier,
  );
  const names = typeof Intl.DisplayNames === "function" ? new Intl.DisplayNames([LANG], { type: "language" }) : null;
  form.lang.options[0].textContent = TEXT.any.lang;
  fillSelect(
    form.lang,
    languagesOf(listings).map((lang) => {
      let name = lang;
      try {
        name = names?.of(lang) || lang;
      } catch {
        // An odd tag: show it as it is.
      }
      return [lang, name];
    }),
    state.lang,
  );
  syncFilters();
  filters.hidden = false;
  // Wide screens show the filters beside the tiles (without the fold's summary, plugins.css),
  // phones fold them above.
  const box = document.getElementById("filter-box");
  const wide = matchMedia("(min-width: 60rem)");
  const fit = () => {
    if (wide.matches) box.open = true;
  };
  box.open = wide.matches || FILTERS.some((name) => name !== "q" && state[name]);
  fit();
  wide.addEventListener("change", fit);
  box.addEventListener("toggle", fit);
}

function syncFilters() {
  const form = filters.elements;
  search.value = state.q;
  for (const radio of form.type) radio.checked = radio.value === state.type;
  for (const name of ["category", "system", "tier", "lang"]) {
    const select = form[name];
    select.value = [...select.options].some((option) => option.value === state[name]) ? state[name] : "";
  }
  form.works.checked = state.works === "1";
}

function renderList() {
  const shown = filterListings(listings, state, LANG);
  tiles.replaceChildren(appendEach(document.createDocumentFragment(), shown, tile));
  status.replaceChildren(TEXT.count(shown.length, listings.length));
  if (!shown.length) {
    status.append(
      " ",
      TEXT.none,
      " ",
      el("button", { type: "button", class: "link-button", "data-clear": "" }, TEXT.clear),
    );
  }
}

// -- the detail view -----------------------------------------------------------------------------

function fact(label, ...value) {
  return el("div", {}, el("dt", {}, label), el("dd", {}, ...value));
}

function installSection(listing) {
  const section = el("section", { class: "install", "aria-labelledby": "detail-install" }, el("h3", { id: "detail-install" }, TEXT.install));
  const offered = listing.versions.find((item) => item.status === "stable");
  if (!offered) {
    section.append(el("p", {}, TEXT.noInstallable));
    return section;
  }
  if (listing.type === "extension") {
    section.append(
      el("p", {}, TEXT.installExtension(), " ", el("a", { href: "/docs/hosting/extensions/#install", hreflang: LANG === "de" ? "en" : null }, TEXT.installExtensionLink)),
    );
    if (offered.download) {
      section.append(el("p", {}, TEXT.wheel(offered.version)), el("p", { class: "address" }, code(offered.download)));
      if (offered.sha256) section.append(el("p", { class: "address" }, code(`sha256 ${offered.sha256}`)));
    }
    if (offered.dependencies.length) {
      section.append(el("p", {}, TEXT.dependencies), el("ul", { class: "address" }, offered.dependencies.map((item) => el("li", {}, code(item)))));
    }
  } else {
    section.append(el("p", {}, TEXT.installPlugin(code(catalogueUrl))));
    if (offered.manifest) section.append(el("p", {}, TEXT.installManifest(offered.version)), el("p", { class: "address" }, code(offered.manifest)));
  }
  if (TEXT.tierNotes[listing.tier]) section.append(el("p", { class: "tier-note" }, tierBadge(listing.tier), " ", TEXT.tierNotes[listing.tier]));
  return section;
}

function mediaSection(listing, title) {
  const items = listing.media.filter((item) => item.type !== "video" && local(item.url));
  const videos = listing.media.filter((item) => item.type === "video");
  if (!items.length && !videos.length) return null;
  const strip = el("ul", { class: "shots" });
  items.forEach((item, index) => {
    const caption = pick(item.caption, LANG);
    strip.append(
      el(
        "li",
        {},
        el(
          "figure",
          {},
          el("a", { href: item.url }, el("img", { src: item.url, alt: caption || TEXT.shot(index + 1, title), loading: "lazy" })),
          caption ? el("figcaption", {}, caption) : null,
        ),
      ),
    );
  });
  for (const item of videos) strip.append(el("li", { class: "shot-link" }, external(item.url, pick(item.caption, LANG) || TEXT.video)));
  return el("section", { class: "media", "aria-labelledby": "detail-shots" }, el("h3", { id: "detail-shots", class: "visually-hidden" }, TEXT.shots), strip);
}

function factsSection(listing) {
  const facts = el("dl", { class: "facts" });
  if (listing.license) facts.append(fact(TEXT.licence, listing.license));
  if (listing.category) facts.append(fact(TEXT.category, TEXT.categories[listing.category]));
  const systems = systemNames(listing);
  if (systems) facts.append(fact(TEXT.systems, systems));
  if (listing.languages.length) facts.append(fact(TEXT.languages, listing.languages.join(", ")));
  if (listing.tags.length) facts.append(fact(TEXT.tags, listing.tags.join(", ")));
  if (listing.package) facts.append(fact(TEXT.package, code(listing.package)));
  if (listing.plugin) facts.append(fact(TEXT.belongsTo, el("a", { href: query(listing.plugin), "data-open": listing.plugin }, listing.plugin)));
  if (listing.owner) facts.append(fact(TEXT.owner, listing.owner));
  const links = [
    [listing.source, TEXT.source],
    [listing.bugs, TEXT.bugs],
    [listing.homepage, TEXT.homepage],
  ].filter(([href]) => href);
  for (const [href, label] of links) facts.append(fact(label, external(href, new URL(href, location.href).host || href)));
  return el("section", { class: "facts-box", "aria-labelledby": "detail-facts" }, el("h3", { id: "detail-facts" }, TEXT.facts), facts);
}

function date(text) {
  const when = new Date(text);
  if (!text || Number.isNaN(when.getTime())) return "";
  return el("time", { datetime: text }, new Intl.DateTimeFormat(LANG, { dateStyle: "medium" }).format(when));
}

function versionsSection(listing) {
  const extension = listing.type === "extension";
  const head = el(
    "tr",
    {},
    el("th", { scope: "col" }, TEXT.version),
    el("th", { scope: "col" }, TEXT.published),
    extension ? null : el("th", { scope: "col" }, TEXT.tierLabel),
    el("th", { scope: "col" }, extension ? TEXT.serverApi : TEXT.pluginApi),
    el("th", { scope: "col" }, TEXT.worksWith(context.release)),
    el("th", { scope: "col" }, TEXT.notes),
  );
  const rows = listing.versions.map((item) => {
    const notes = [];
    if (item.status === "yanked") notes.push(TEXT.yanked(item.reason));
    if (item.verifiedWith) notes.push(TEXT.tested(item.verifiedWith));
    return el(
      "tr",
      { class: item.status === "yanked" ? "yanked" : null },
      el("th", { scope: "row" }, item.status === "yanked" ? el("s", {}, item.version) : item.version),
      el("td", {}, date(item.published)),
      extension ? null : el("td", {}, TEXT.tiers[item.tier] || ""),
      el("td", {}, item.api ? code(item.api) : ""),
      el("td", { class: item.works ? "works" : "fails" }, item.works ? TEXT.yes : TEXT.no),
      el("td", {}, notes.join(". ")),
    );
  });
  return el(
    "section",
    { class: "versions", "aria-labelledby": "detail-versions" },
    el("h3", { id: "detail-versions" }, TEXT.versions),
    el("div", { class: "table-scroll", tabindex: "0", role: "region", "aria-labelledby": "detail-versions" }, el("table", {}, el("thead", {}, head), el("tbody", {}, rows))),
  );
}

function renderDetail(id) {
  const listing = listings.find((item) => item.id === id);
  const back = el("p", { class: "back" }, el("a", { href: query(""), "data-close": "" }, TEXT.back));
  if (!listing) {
    detail.replaceChildren(back, el("h2", { id: "detail-title", tabindex: "-1" }, TEXT.notFoundTitle), el("p", {}, TEXT.notFound(id)));
    document.title = TEXT.pageTitle(TEXT.notFoundTitle);
    return;
  }
  const title = pick(listing.title, LANG) || listing.id;
  detail.replaceChildren(
    ...present(
    back,
    el(
      "header",
      { class: "detail-head" },
      icon(listing, "large"),
      el(
        "div",
        {},
        el("h2", { id: "detail-title", tabindex: "-1" }, title),
        el("p", { class: "badges" }, typeBadge(listing), tierBadge(listing.tier), code(listing.id)),
      ),
    ),
    listing.deprecated ? el("p", { class: "flag flag-wide" }, TEXT.deprecatedNote(listing.reason)) : null,
    pick(listing.description, LANG) ? el("p", { class: "detail-text" }, pick(listing.description, LANG)) : null,
    mediaSection(listing, title),
    el("div", { class: "detail-grid" }, installSection(listing), factsSection(listing)),
    versionsSection(listing),
    ),
  );
  document.title = TEXT.pageTitle(title);
}

// -- views ---------------------------------------------------------------------------------------

function render({ focus = false } = {}) {
  if (state.p) {
    renderDetail(state.p);
    results.hidden = true;
    filters.hidden = true;
    detail.hidden = false;
    if (focus) detail.querySelector("#detail-title")?.focus();
  } else {
    detail.hidden = true;
    detail.replaceChildren();
    results.hidden = false;
    filters.hidden = false;
    document.title = baseTitle;
    renderList();
  }
}

function open(id) {
  const from = state.p;
  state.p = id;
  history.pushState({ p: id }, "", query(id));
  render({ focus: true });
  if (!from) window.scrollTo({ top: main.offsetTop });
}

function close() {
  const id = state.p;
  state.p = "";
  history.pushState({}, "", query(""));
  render();
  tiles.querySelector(`[data-open="${CSS.escape(id)}"]`)?.focus();
}

function update(name, value) {
  state[name] = value;
  history.replaceState(history.state, "", query(state.p));
  if (state.p) {
    // Searching from a listing goes back to the list.
    state.p = "";
    history.pushState({}, "", query(""));
    render();
  } else {
    renderList();
  }
}

function showNotice(title, text, ...links) {
  notice.replaceChildren(...present(el("h2", {}, title), el("p", {}, text), links.length ? el("p", { class: "notice-links" }, ...links) : null));
  notice.hidden = false;
}

async function load() {
  let response;
  try {
    response = await fetch(indexUrl, { headers: { Accept: "application/json" }, cache: "no-cache" });
  } catch {
    showNotice(TEXT.errorTitle, TEXT.error(TEXT.network), el("a", { href: indexUrl }, TEXT.rawIndex));
    return false;
  }
  // Until the registry is deployed, the index is missing (404): that is the empty state.
  if (response.status === 404) {
    showNotice(
      TEXT.missingTitle,
      TEXT.missing,
      el("a", { href: "/docs/hosting/plugins/", hreflang: LANG === "de" ? "en" : null }, TEXT.missingLink),
    );
    return false;
  }
  if (!response.ok) {
    showNotice(TEXT.errorTitle, TEXT.error(`HTTP ${response.status}`), el("a", { href: indexUrl }, TEXT.rawIndex));
    return false;
  }
  try {
    listings = readIndex(await response.json(), context);
  } catch {
    showNotice(TEXT.errorTitle, TEXT.error(TEXT.unreadable), el("a", { href: indexUrl }, TEXT.rawIndex));
    return false;
  }
  if (!listings.length) {
    showNotice(TEXT.emptyTitle, TEXT.empty);
    return false;
  }
  return true;
}

// -- wiring --------------------------------------------------------------------------------------

finder.addEventListener("submit", (event) => event.preventDefault());
filters.addEventListener("submit", (event) => event.preventDefault());
search.addEventListener("input", () => update("q", search.value.trim()));

filters.addEventListener("change", (event) => {
  const field = event.target;
  if (field.name === "works") update("works", field.checked ? "1" : "");
  else if (FILTERS.includes(field.name)) update(field.name, field.value);
});

document.addEventListener("click", (event) => {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const target = event.target.closest("[data-open], [data-close], [data-clear]");
  if (!target) return;
  if (target.hasAttribute("data-clear")) {
    for (const name of FILTERS) state[name] = "";
    history.replaceState(history.state, "", query(""));
    syncFilters();
    renderList();
    search.focus();
    return;
  }
  if (!listings.length) return;
  event.preventDefault();
  if (target.hasAttribute("data-close")) close();
  else open(target.dataset.open);
});

window.addEventListener("popstate", () => {
  const was = state.p;
  state = readState();
  if (!listings.length) return;
  syncFilters();
  render({ focus: Boolean(state.p) && state.p !== was });
  if (was && !state.p) tiles.querySelector(`[data-open="${CSS.escape(was)}"]`)?.focus();
});

main.setAttribute("aria-busy", "true");
status.textContent = TEXT.loading;
const ready = await load();
main.removeAttribute("aria-busy");
status.textContent = "";
if (ready) {
  systemTitles = new Map(systemsOf(listings, LANG));
  finder.hidden = false;
  setUpFilters();
  render();
} else {
  results.hidden = true;
}
