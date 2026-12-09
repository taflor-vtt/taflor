// @ts-check
import { t } from "./i18n.js";

/**
 * Hints in empty pickers (since 1.1.0): what the host says about filling the token picker, a
 * library or the prop picker when it lists nothing (`host.hints` of the page config,
 * `TableHost.empty_hints`). A hint is a text and links to the host's pages, which open in a new
 * tab, so the table stays open. Without one, a picker shows the core's neutral text.
 */

/** @typedef {import("./types.js").EmptyHint} EmptyHint */
/** @typedef {import("./types.js").EmptyHints} EmptyHints */

/**
 * A link's URL if it is http(s) or a path on this site, else null (no `javascript:` or `data:`).
 * @param {unknown} href
 * @returns {string | null}
 */
function safeUrl(href) {
  if (typeof href !== "string" || !href) return null;
  try {
    const url = new URL(href, globalThis.location?.href || "http://localhost/");
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

/**
 * One hint of the page config, null when it has no text. Links without a label or a safe URL are
 * left out.
 * @param {unknown} value
 * @returns {EmptyHint | null}
 */
function readHint(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const record = /** @type {Record<string, unknown>} */ (value);
  const text = typeof record.text === "string" ? record.text.trim() : "";
  if (!text) return null;
  const links = (Array.isArray(record.links) ? record.links : []).flatMap((link) => {
    const url = safeUrl(link?.url);
    const label = typeof link?.label === "string" ? link.label.trim() : "";
    return url && label ? [{ url, label }] : [];
  });
  return { text, links };
}

/**
 * Hints by id (`tokenKinds`, `libraries`), the malformed ones left out.
 * @param {unknown} value
 * @returns {Map<string, EmptyHint>}
 */
function readHintsById(value) {
  /** @type {Map<string, EmptyHint>} */
  const hints = new Map();
  if (!value || typeof value !== "object" || Array.isArray(value)) return hints;
  for (const [id, entry] of Object.entries(value)) {
    const hint = readHint(entry);
    if (id && hint) hints.set(id, hint);
  }
  return hints;
}

/**
 * The page config's `host.hints`, read: every part there, none of them required.
 * @param {unknown} value
 * @returns {EmptyHints}
 */
export function readHints(value) {
  const record = /** @type {Record<string, unknown>} */ (value && typeof value === "object" && !Array.isArray(value) ? value : {});
  return {
    tokens: readHint(record.tokens),
    tokenKinds: readHintsById(record.tokenKinds),
    library: readHint(record.library),
    libraries: readHintsById(record.libraries),
    props: readHint(record.props),
  };
}

/** No hints: every picker shows the core's text. */
export function noHints() {
  return readHints(null);
}

/**
 * What an empty picker shows: the host's hint with its links, else `fallback` alone, in the
 * muted style of a list's message.
 * @param {EmptyHint | null | undefined} hint
 * @param {string} fallback  the core's neutral text
 */
export function emptyHint(hint, fallback) {
  const box = document.createElement("div");
  box.className = "table-panel__muted table-empty-hint";
  const text = document.createElement("p");
  text.className = "table-empty-hint__text";
  text.textContent = hint?.text || fallback;
  box.append(text);
  if (!hint?.links.length) return box;
  const links = document.createElement("ul");
  links.className = "table-empty-hint__links";
  for (const link of hint.links) {
    const item = document.createElement("li");
    const anchor = document.createElement("a");
    anchor.className = "table-empty-hint__link";
    anchor.href = link.url;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    anchor.textContent = link.label;
    // The visible arrow says "new tab" to the eye, the label says it to a screen reader.
    anchor.setAttribute("aria-label", t("hints.newTab", { label: link.label }));
    item.append(anchor);
    links.append(item);
  }
  box.append(links);
  return box;
}
