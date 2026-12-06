// @ts-check
/**
 * Helpers for ping markup (`pingStyles` registry, SPEC §7.6): a def's `markup()` returns the
 * parts of one ping, centred on the spot, in the pinger's colour (`--ping-color`); its CSS moves
 * them (transform and opacity only). Shared by the core's ping styles and the bundled `pings`
 * plugin. **Experimental:** it may change within API 1.x until a third-party ping plugin needs
 * it (§13.4).
 */

/** A dot on the spot. */
export const DOT = '<span class="table-ping__dot"></span>';
/** A ring that grows from the spot. */
export const RING = '<span class="table-ping__ring"></span>';

/**
 * An SVG shape on the ping's grid (-40…40 × -80…40, the spot at 0 0).
 * @param {string} shape  SVG markup
 * @param {string} [className]
 */
export function svg(shape, className = "table-ping__shape") {
  return `<svg class="${className}" viewBox="-40 -80 80 120" aria-hidden="true">${shape}</svg>`;
}

/**
 * A box the size of an SVG shape around SVG parts: it takes one of their motions, so that no
 * element runs two transform animations at once (the compositor can't play those; they would
 * repaint the table every frame).
 * @param {string} className
 * @param {string} parts
 */
export function box(className, parts) {
  return `<span class="table-ping__box ${className}">${parts}</span>`;
}

/**
 * `count` elements of `className`, each knowing its index and the count (`--i`, `--n`) for the
 * CSS to spread them.
 * @param {number} count
 * @param {string} className
 */
export function spread(count, className) {
  return Array.from({ length: count }, (_, index) => `<span class="${className}" style="--i:${index};--n:${count}"></span>`).join("");
}
