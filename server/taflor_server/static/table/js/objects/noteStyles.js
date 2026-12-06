// @ts-check
import { CORE_OWNER, registries, RegistryError } from "../plugins/registry.js";

/**
 * The looks of a note: paper (`data.style`), font (`data.font`), text size (`data.size`),
 * alignment (`data.align`) and, for a text label, its ink (`data.ink`). All are optional; a note
 * without them looks like the original sticky note.
 *
 * Papers, fonts and inks are the registries `notePapers`, `noteFonts` and `noteInks`, which the
 * bundled `papers` plugin fills with its CSS and fonts (`plugins/papers/`). The core registers
 * the text label and, until the sea-pack plugin brings them, the seafaring papers and font. The
 * server accepts the same ids (`protocol.note_styles()`, `note_fonts()`, `note_inks()`) and the
 * sizes and alignments here (`NOTE_SIZES`, `NOTE_ALIGNS`).
 *
 * The style `label` is no paper: the text alone with an outline, to name what lies on a map or
 * picture. Its colour is the ink; a paper's is `data.color`.
 */

/** @typedef {string} NoteStyle  an id of `notePapers` */
/** @typedef {string} NoteFont  an id of `noteFonts` */
/** @typedef {"s" | "m" | "l" | "xl" | "2xl" | "3xl" | "4xl"} NoteSize */
/** @typedef {"left" | "center" | "right" | "justify"} NoteAlign */
/** @typedef {string} NoteInk  an id of `noteInks` */
/** @typedef {import("../i18n.js").LabelKey} LabelKey */

/**
 * A paper (SPEC §7.6): its label and its own font, used while the note names none; the text
 * label also with its own size and alignment (the server's `LABEL_DEFAULTS`), so a label whose
 * creator may set only its style still looks like one.
 * @typedef {{label: string, font?: NoteFont, size?: NoteSize, align?: NoteAlign}} NotePaper
 */
/**
 * A font: its label. The font itself is the stylesheet's (`.table-note[data-note-font="<cssId(id)>"]`
 * with its `@font-face`), so the def carries no CSS value.
 * @typedef {{label: string}} NoteFontDef
 */
/** @typedef {{label: string}} NoteInkDef */

/** The style that is no paper: a text label. */
export const LABEL_STYLE = "label";
/** What a note without a (known) paper, font or ink shows: the registries' defaults. */
export const DEFAULT_PAPER = "papers:sticky";
export const DEFAULT_FONT = "papers:default";
export const DEFAULT_INK = "papers:light";

/** @returns {import("../plugins/registry.js").Registry<NotePaper>} */
export const notePapers = () => /** @type {any} */ (registries.registry("notePapers"));
/** @returns {import("../plugins/registry.js").Registry<NoteFontDef>} */
export const noteFonts = () => /** @type {any} */ (registries.registry("noteFonts"));
/** @returns {import("../plugins/registry.js").Registry<NoteInkDef>} */
export const noteInks = () => /** @type {any} */ (registries.registry("noteInks"));

// A skin's data file may fill these (`DATA_DEF_REGISTRIES`): plain data of the shapes above, used
// as label keys, ids and enum values, never as markup.
const isText = (/** @type {unknown} */ value) => typeof value === "string";
const optional = (/** @type {unknown} */ value, /** @type {(value: unknown) => boolean} */ test) => value === undefined || test(value);
/**
 * @param {string} registry
 * @param {Record<string, (value: unknown) => boolean>} fields  every field the def may have
 */
function checkDataDef(registry, fields) {
  return (/** @type {any} */ def, /** @type {string} */ id) => {
    const fine = def && typeof def === "object" && isText(def.label)
      && Object.keys(def).every((key) => Object.hasOwn(fields, key) && fields[key](def[key]));
    if (!fine) throw new RegistryError(`${registry}: ${id} needs a label and may have only ${Object.keys(fields).join(", ")}`);
  };
}
for (const [registry, fields] of /** @type {[any, Record<string, (value: unknown) => boolean>][]} */ ([
  [notePapers(), {
    label: isText,
    font: (value) => optional(value, isText),
    size: (value) => optional(value, (size) => Object.hasOwn(NOTE_SIZES, /** @type {string} */ (size))),
    align: (value) => optional(value, (align) => Object.hasOwn(NOTE_ALIGNS, /** @type {string} */ (align))),
  }],
  [noteFonts(), { label: isText }],
  [noteInks(), { label: isText }],
])) {
  registry.freezeDefs();
  registry.addCheck(checkDataDef(registry.name, fields));
}

/**
 * The ids of a registry for a picker: the plugins' in the order they registered (the plugins'
 * load order), then the core's (the text label).
 * @param {import("../plugins/registry.js").Registry<any>} registry
 * @returns {string[]}
 */
export function pickerIds(registry) {
  const ids = registry.ids();
  return [...ids.filter((id) => registry.owner(id) !== CORE_OWNER), ...ids.filter((id) => registry.owner(id) === CORE_OWNER)];
}

/**
 * Text sizes in world px (the server's `NOTE_SIZE_PX`); `m` is the original size. 2xl to 4xl
 * are headings, to name a room or a region on a battlemap: the inspector offers them for text
 * labels only (`LABEL_SIZES`).
 * @type {Record<NoteSize, {label: LabelKey, px: number}>}
 */
export const NOTE_SIZES = {
  s: { label: "note.size.s", px: 14 },
  m: { label: "note.size.m", px: 18 },
  l: { label: "note.size.l", px: 24 },
  xl: { label: "note.size.xl", px: 32 },
  "2xl": { label: "note.size.2xl", px: 48 },
  "3xl": { label: "note.size.3xl", px: 72 },
  "4xl": { label: "note.size.4xl", px: 112 },
};

/** The sizes only text labels are offered. */
export const LABEL_SIZES = new Set(["2xl", "3xl", "4xl"]);

/**
 * Text alignments; `left` is the original.
 * @type {Record<NoteAlign, LabelKey>}
 */
export const NOTE_ALIGNS = {
  left: "note.align.left",
  center: "note.align.center",
  right: "note.align.right",
  justify: "note.align.justify",
};

/** A paper's colour (`data.color`) as the server takes it. */
const NOTE_COLOR = /^#[0-9a-f]{6}$/i;

/**
 * The note's look with every missing or unknown part filled in: an unregistered paper, font or
 * ink shows as the default (R-2; the stored id stays). `color` is the paper's own colour when it
 * is a valid one (notes stored before the server checked it may hold anything).
 * @param {Record<string, any>} data  the note's `data`
 * @returns {{style: NoteStyle, font: NoteFont, size: NoteSize, align: NoteAlign, ink: NoteInk, color: string | null}}
 */
export function readNoteLook(data) {
  const papers = notePapers();
  const style = papers.has(data.style) ? data.style : DEFAULT_PAPER;
  const paper = papers.get(style);
  const font = noteFonts().has(data.font) ? data.font : paper?.font ?? DEFAULT_FONT;
  const size = /** @type {NoteSize} */ (Object.hasOwn(NOTE_SIZES, data.size) ? data.size : paper?.size ?? "m");
  const align = /** @type {NoteAlign} */ (Object.hasOwn(NOTE_ALIGNS, data.align) ? data.align : paper?.align ?? "left");
  const ink = noteInks().has(data.ink) ? data.ink : DEFAULT_INK;
  const color = typeof data.color === "string" && NOTE_COLOR.test(data.color) ? data.color : null;
  return { style, font, size, align, ink, color };
}

/**
 * Whether a note's `data` makes it a text label.
 * @param {Record<string, any> | undefined} data
 */
export function isLabel(data) {
  return data?.style === LABEL_STYLE;
}

// The text label is the core note kind's own: last in the paper picker, as before.
notePapers().register(LABEL_STYLE, { label: "note.style.label", font: "papers:oldprint", size: "xl", align: "center" }, CORE_OWNER);
