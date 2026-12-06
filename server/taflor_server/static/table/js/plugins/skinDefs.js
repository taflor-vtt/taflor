// @ts-check
/**
 * The defs of the `skins` registry (SPEC §7.6): a table skin as plain data, which a skin plugin
 * (T1, no code, §10.4) brings in a data file (`DATA_DEF_REGISTRIES`):
 *
 *     {label, stylesheet?, tokens?: {"--table-<name>": value}, defaults?: {frame?, pattern?}}
 *
 * A token's value ends up in a CSS custom property (`style.setProperty`), the sheet frames'
 * `theme.tokens` (§8.3) and from there in any `var()` of the core's stylesheets, so every value
 * must match its token's grammar exactly: no `url()`, no `;`, `{`, quotes, escapes or comments
 * can pass, and a token the core doesn't know is refused. `stylesheet` is a file of the plugin
 * (the loader turns it into an asset URL, `ASSET_FIELDS`); `defaults` names a token frame and a
 * cloth pattern by id.
 *
 * No imports: `registry.js` adds the check to every `Registries`.
 */

/** @typedef {"colour" | "rgb" | "length" | "font"} SkinTokenType */

/**
 * The `--table-*` custom properties a skin may set, with their type. Colours are `#rrggbb` or
 * `#rrggbbaa`; `rgb` is the `R, G, B` triple the core puts in `rgba(var(--table-*-rgb), a)`;
 * lengths are a number with `px`, `rem` or `em`; a font is a family list.
 * @type {Readonly<Record<string, SkinTokenType>>}
 */
export const SKIN_TOKENS = Object.freeze({
  "--table-accent": "colour",
  "--table-accent-text": "colour",
  "--table-text": "colour",
  "--table-muted": "colour",
  "--table-danger": "colour",
  "--table-cloth": "colour",
  "--table-accent-rgb": "rgb",
  "--table-black-rgb": "rgb",
  "--table-white-rgb": "rgb",
  "--table-panel-rgb": "rgb",
  "--table-fog-rgb": "rgb",
  "--table-handle-size": "length",
  "--table-character-panel-width": "length",
  "--table-heading-font": "font",
});

const COLOUR_RE = /^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$/;
const RGB_RE = /^(\d{1,3}), ?(\d{1,3}), ?(\d{1,3})$/;
const LENGTH_RE = /^(\d{1,4}(?:\.\d{1,3})?)(px|rem|em)$/;
/** The largest length a skin may set, in its unit: a panel width, not a page. */
const MAX_LENGTH = { px: 2000, rem: 120, em: 120 };
/** A quoted family name, or a bare one of identifier words. */
const QUOTED_FAMILY_RE = /^"[A-Za-z0-9][A-Za-z0-9 -]{0,62}"$/;
const BARE_FAMILY_RE = /^[A-Za-z][A-Za-z0-9-]{0,31}(?: [A-Za-z][A-Za-z0-9-]{0,31}){0,3}$/;
const GENERIC_FAMILIES = new Set(["serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-serif", "ui-sans-serif", "ui-monospace", "ui-rounded"]);
/** CSS-wide keywords and `default`, reserved in a family list. */
const RESERVED_FAMILIES = new Set(["inherit", "initial", "unset", "revert", "revert-layer", "default"]);
const MAX_FAMILIES = 4;
/** A registry id: a bundled plugin's bare short name, or `<plugin>:<name>`. */
const ENTRY_ID_RE = /^(?:[a-z0-9][a-z0-9-]{1,31}:)?[a-z0-9][a-z0-9-]{0,31}$/;
/**
 * A stylesheet: a path, or an http(s) URL (a static host; `file:` in the testkit), ending in
 * `.css`, without other schemes, a scheme-relative `//host`, spaces, quotes or parentheses.
 */
const STYLESHEET_RE = /^(?:(?:https?|file):\/\/|(?![a-zA-Z][a-zA-Z0-9+.-]*:|\/\/))[^\s"'()<>\\;{}]+\.css(?:\?[^\s"'()<>\\;{}#]*)?$/;

const FIELDS = new Set(["label", "stylesheet", "tokens", "defaults"]);
const DEFAULTS = new Set(["frame", "pattern"]);

/**
 * Whether `value` is a valid value of a token of `type`.
 * @param {SkinTokenType} type
 * @param {unknown} value
 * @returns {boolean}
 */
export function isSkinTokenValue(type, value) {
  if (typeof value !== "string") return false;
  switch (type) {
    case "colour":
      return COLOUR_RE.test(value);
    case "rgb": {
      const match = RGB_RE.exec(value);
      return !!match && match.slice(1).every((part) => Number(part) <= 255);
    }
    case "length": {
      const match = LENGTH_RE.exec(value);
      return !!match && Number(match[1]) <= MAX_LENGTH[/** @type {"px" | "rem" | "em"} */ (match[2])];
    }
    case "font": {
      // Separated by "," or ", " and nothing else: no trim(), which would let line breaks,
      // U+2028 or a BOM through around a name.
      const families = value.split(/, ?/);
      return families.length <= MAX_FAMILIES
        && families.every((family) => GENERIC_FAMILIES.has(family) || QUOTED_FAMILY_RE.test(family)
          || (BARE_FAMILY_RE.test(family) && !RESERVED_FAMILIES.has(family.toLowerCase())));
    }
    default:
      return false;
  }
}

/**
 * What is wrong with a `skins` def, or null when it is fine.
 * @param {unknown} def
 * @returns {string | null}
 */
export function skinDefProblem(def) {
  if (!def || typeof def !== "object" || Array.isArray(def)) return "is not an object";
  const skin = /** @type {Record<string, unknown>} */ (def);
  const extra = Object.keys(skin).filter((key) => !FIELDS.has(key));
  if (extra.length) return `may have only ${[...FIELDS].join(", ")}, not ${extra.join(", ")}`;
  if (typeof skin.label !== "string" || !skin.label) return "needs a label";
  if (skin.stylesheet !== undefined && (typeof skin.stylesheet !== "string" || !STYLESHEET_RE.test(skin.stylesheet))) {
    return "has a stylesheet that is not a .css file";
  }
  if (skin.tokens !== undefined) {
    if (!skin.tokens || typeof skin.tokens !== "object" || Array.isArray(skin.tokens)) return "has tokens that are not an object";
    for (const [name, value] of Object.entries(skin.tokens)) {
      const type = Object.hasOwn(SKIN_TOKENS, name) ? SKIN_TOKENS[name] : null;
      if (!type) return `sets ${JSON.stringify(name)}, which is not a skin token (${Object.keys(SKIN_TOKENS).join(", ")})`;
      if (!isSkinTokenValue(type, value)) return `sets ${name} to ${JSON.stringify(value)}, which is not a ${type} value`;
    }
  }
  if (skin.defaults !== undefined) {
    if (!skin.defaults || typeof skin.defaults !== "object" || Array.isArray(skin.defaults)) return "has defaults that are not an object";
    for (const [key, value] of Object.entries(skin.defaults)) {
      if (!DEFAULTS.has(key)) return `may have only frame and pattern in its defaults, not ${key}`;
      if (typeof value !== "string" || !ENTRY_ID_RE.test(value)) return `has a default ${key} ${JSON.stringify(value)} that is not an id`;
    }
  }
  return null;
}
