// @ts-check
import { foeBadges } from "./foeBadges.js";
import { t } from "./i18n.js";

/** @typedef {import("./types.js").TokenSource} TokenSource */
/** @typedef {import("./types.js").SourceBadge} SourceBadge */

/** The most bars a meter draws (`host.BADGE_METER_MAX`). */
export const METER_MAX = 10;

/**
 * A meter as `max` rising bars, `value` of them filled: the amount reads from the form, not from a
 * colour. Decorative; the badge says "value of max" for screen readers.
 * @param {number} value
 * @param {number} max
 */
export function badgeMeter(value, max) {
  const meter = document.createElement("span");
  meter.className = "table-picker-badge__meter";
  meter.setAttribute("aria-hidden", "true");
  for (let step = 1; step <= max; step++) {
    const bar = document.createElement("span");
    if (step <= value) bar.className = "is-on";
    // From a short first bar to a full last one, whatever the count.
    bar.style.setProperty("--step", String(max > 1 ? (step - 1) / (max - 1) : 1));
    meter.append(bar);
  }
  return meter;
}

/**
 * The meter of a badge as the server sends it, or null for none or one the picker can't draw.
 * @param {SourceBadge["meter"]} meter
 */
function readMeter(meter) {
  if (!meter || typeof meter !== "object") return null;
  const { value, max } = meter;
  if (!Number.isInteger(value) || !Number.isInteger(max)) return null;
  if (max < 1 || max > METER_MAX || value < 0 || value > max) return null;
  return { value, max };
}

/**
 * One badge: its label as text, its title as the tooltip, and its meter. Screen readers hear a
 * badge with a meter by its title when it has one ("Tier 2 of 4"), else by its label and "value
 * of max", so a label that names the value isn't read with it twice. The tooltip of such a badge
 * sits on its hidden meter and label, so the title isn't read again as a description. Null for a
 * badge without a label.
 * @param {SourceBadge} badge
 * @returns {HTMLElement | null}
 */
export function pickerBadge(badge) {
  if (!badge || typeof badge.label !== "string" || !badge.label.trim()) return null;
  const element = document.createElement("span");
  element.className = "table-picker-badge";
  const title = typeof badge.title === "string" ? badge.title : "";
  const label = document.createElement("span");
  label.textContent = badge.label;
  const meter = readMeter(badge.meter);
  if (meter) {
    element.classList.add("has-meter");
    const bars = badgeMeter(meter.value, meter.max);
    const spoken = document.createElement("span");
    spoken.className = "table-visually-hidden";
    if (title) {
      label.setAttribute("aria-hidden", "true");
      bars.title = title;
      label.title = title;
      spoken.textContent = title;
    } else {
      spoken.textContent = t("picker.meterOf", meter);
    }
    element.append(bars, label, spoken);
  } else {
    if (title) element.title = title;
    element.append(label);
  }
  return element;
}

/**
 * A picker line's badges (`SourceEntry.badges`, since 0.8.0) in the host's order, or null without
 * any. An entry without `badges` falls back to its deprecated `role` and `tier` (`foeBadges`).
 * @param {TokenSource} source
 * @returns {HTMLElement | null}
 */
export function pickerBadges(source) {
  if (!Array.isArray(source.badges) || !source.badges.length) return foeBadges(source);
  const badges = document.createElement("span");
  badges.className = "table-picker-badges";
  for (const badge of source.badges) {
    const element = pickerBadge(badge);
    if (element) badges.append(element);
  }
  return badges.children.length ? badges : null;
}
