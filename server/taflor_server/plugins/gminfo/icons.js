// @ts-check
/** The icon of a GM info pin (`data.icon`, the server's `protocol.GMINFO_ICONS`), by the core's icon names. */

/** The core icon of each GM info `data.icon`. */
const PIN_ICONS = /** @type {const} */ ({
  info: "gmInfo",
  clue: "clue",
  person: "person",
  secret: "secret",
  creature: "creature",
  danger: "danger",
});

/**
 * The icon of a GM info: a bookmark for a section, else its `icon`'s (an unknown one shows `gmInfo`).
 * @param {{icon?: unknown, section?: unknown} | null | undefined} data  the object's `data`
 * @returns {"section" | "gmInfo" | (typeof PIN_ICONS)[keyof typeof PIN_ICONS]}
 */
export function gmInfoIcon(data) {
  if (data?.section === true) return "section";
  const name = typeof data?.icon === "string" ? data.icon : "";
  return Object.hasOwn(PIN_ICONS, name) ? PIN_ICONS[/** @type {keyof typeof PIN_ICONS} */ (name)] : "gmInfo";
}
