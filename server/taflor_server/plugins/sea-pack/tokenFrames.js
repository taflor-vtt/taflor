// @ts-check
/**
 * sea-pack's token frames (helm, porthole, lifebuoy, compass rose, waves): a builder each, which
 * draws the frame along the token's outline (`@taflor/api` `frames.token`); colours and motion in
 * `sea-pack.css`.
 */
import { frames } from "@taflor/api";

const { place, ring, trace } = frames.token;

/** @typedef {import("@taflor/api").TokenFrameOutline} Outline */
/** @typedef {import("@taflor/api").TokenFrameMarkup} FrameMarkup */

/** @type {Record<string, (o: Outline) => FrameMarkup>} */
export const SEA_BUILDERS = {
  helm(o) {
    // A ship's wheel: a wooden rim bound with brass, and turned handles that rock as if steering.
    const handle =
      '<path class="tf-fa tf-sb" stroke-width="0.4" d="M-0.9 0.5V-3.2C-1.9-3.8-1.9-5.2-1-5.8C-1.8-6.6-1.6-8.4 0-9.4C1.6-8.4 1.8-6.6 1-5.8C1.9-5.2 1.9-3.8 0.9-3.2V0.5Z"/>' +
      '<path class="tf-sc" fill="none" stroke-width="0.35" stroke-linecap="round" d="M-0.4-4.4V-1M-0.5-8.4C-0.7-7.6-0.6-6.8-0.3-6.2"/>';
    const base =
      ring(o, 2.8, "tf-sb", 7.4) +
      ring(o, 2.8, "tf-sa", 6) +
      ring(o, 2.6, "tf-sc", 0.5, 'stroke-dasharray="12 3 7 2 16 3" stroke-opacity="0.6"') +
      ring(o, 0.2, "tf-sd", 1.1) +
      ring(o, 5, "tf-sd", 1.1) +
      place(o.spots(8, 2.6), '<rect class="tf-fd tf-sb" stroke-width="0.35" x="-1.5" y="-3.2" width="3" height="6.4" rx="0.6"/><circle class="tf-fb" r="0.55"/>');
    const anim = place(o.spots(8, 5.4), `<g transform="scale(1.45)">${handle}</g>`);
    return { base, anim, motion: "sway" };
  },

  porthole(o) {
    // A brass porthole: a heavy ring with hex bolts, a hinge and a dog clamp, light catching the
    // glass at its edge.
    const bolt = '<path class="tf-fd tf-sb" stroke-width="0.35" d="M-1.5 0L-0.75-1.3H0.75L1.5 0L0.75 1.3H-0.75Z"/><circle class="tf-fc" cx="-0.3" cy="-0.3" r="0.35"/>';
    const base =
      ring(o, 3.4, "tf-sb", 8.6) +
      ring(o, 3.4, "tf-sa", 7.2) +
      ring(o, 1.2, "tf-sc", 0.6, 'stroke-opacity="0.8"') +
      ring(o, 6.6, "tf-sb", 0.9) +
      ring(o, -0.4, "tf-sb", 1.4) +
      place(o.spots(10, 3.6, 0.5), bolt) +
      place([o.at(0.75, 6.6)], '<rect class="tf-fa tf-sb" stroke-width="0.45" x="-3.6" y="-4" width="7.2" height="4.6" rx="1"/><path class="tf-sb" fill="none" stroke-width="0.6" d="M-2.6-2H2.6"/>') +
      place([o.at(0.25, 7)], '<path class="tf-fa tf-sb" stroke-width="0.45" d="M-1.6 0.6V-3.6H1.6V0.6Z"/><circle class="tf-fd tf-sb" stroke-width="0.4" cy="-5" r="2"/>');
    const anim =
      ring(o, -1.6, "tf-se", 1.2, 'pathLength="100" stroke-dasharray="9 2 3 86" stroke-dashoffset="-80" stroke-linecap="round"') +
      ring(o, 3.4, "tf-se", 1, 'pathLength="100" stroke-dasharray="6 94" stroke-dashoffset="-82" stroke-linecap="round"');
    return { base, anim, motion: "pulse" };
  },

  lifebuoy(o) {
    // A ring buoy: white with four red bands and a grab line looped round it between the bands.
    const quarters = 4;
    const bands = ring(o, 4, "tf-sb", 7.6, `pathLength="${quarters * 4}" stroke-dasharray="1.15 2.85" stroke-dashoffset="0.575"`);
    let line = "";
    for (let index = 0; index < quarters; index++) {
      const from = index / quarters + 0.06;
      const to = (index + 1) / quarters - 0.06;
      // The line hangs loose between two lashings, out past the ring.
      const points = Array.from({ length: 9 }, (_, step) => {
        const u = step / 8;
        return /** @type {[number, number]} */ ([from + (to - from) * u, 7.6 + Math.sin(u * Math.PI) * 3.2]);
      });
      line += trace(o, points);
    }
    const lashings = place(o.spots(quarters, 4, 0.24), '<path class="tf-sd" fill="none" stroke-width="0.9" d="M-0.9-4.4V4.2M0.9-4.4V4.2"/>');
    const base =
      ring(o, 4, "tf-sd", 9) +
      ring(o, 4, "tf-sa", 7.6) +
      bands +
      `<path class="tf-sd" fill="none" stroke-width="2.4" stroke-linecap="round" d="${line}"/>` +
      `<path class="tf-sc" fill="none" stroke-width="1.2" stroke-linecap="round" stroke-dasharray="1.4 0.9" d="${line}"/>` +
      lashings;
    const anim = ring(o, 2.4, "tf-se", 1.6, 'pathLength="100" stroke-dasharray="14 11" stroke-linecap="round"');
    return { base, anim, motion: "breathe" };
  },

  compassrose(o) {
    // A compass card: a band of degree marks that turns, and the points of the winds over it,
    // north in the token's colour.
    const point = (/** @type {number} */ index) => {
      const cardinal = index % 2 === 0;
      const length = cardinal ? 13 : 8;
      const half = cardinal ? 3.2 : 2.2;
      const lit = index === 0 ? "tf-fe" : "tf-fa";
      return `<path class="${lit} tf-sb" stroke-width="0.4" stroke-linejoin="round" d="M0 1L0 ${-length}L${half} 1Z"/><path class="tf-fd tf-sb" stroke-width="0.4" stroke-linejoin="round" d="M0 1L0 ${-length}L${-half} 1Z"/>`;
    };
    const base =
      ring(o, 3.6, "tf-sb", 6.6) +
      ring(o, 3.6, "tf-sa", 5.4) +
      ring(o, 3.6, "tf-sd", 0.4) +
      place(o.spots(8, 0.6), point) +
      place([o.at(0, 15.4)], '<path class="tf-fe tf-sb" stroke-width="0.35" d="M-1.8 1.8V-1.8L1.8 1.8V-1.8" fill="none"/>');
    const anim =
      ring(o, 2.2, "tf-sb", 2, 'pathLength="360" stroke-dasharray="0.7 4.3"') +
      ring(o, 5, "tf-sb", 2, 'pathLength="360" stroke-dasharray="0.7 9.3"') +
      ring(o, 4.6, "tf-sc", 2.8, 'pathLength="360" stroke-dasharray="1.6 43.4"');
    return { base, anim, motion: "spin" };
  },

  waves(o) {
    // Rolling waves: a band of sea round the token with curling foam crests that travel on.
    const count = o.count(13, 3, 10);
    const crest =
      '<path class="tf-fa tf-sb" stroke-width="0.35" d="M-6 1.6C-4.4 1.2-3.2-0.8-1.8-3.6C-0.6-6 1.8-7.4 3.8-6.4C5.6-5.4 5.4-2.8 3.6-2.4C2.4-2.2 1.8-3.4 2.6-4C1.2-4.2 0.4-2.4 0.6-0.4C0.8 0.8 1.8 1.4 2.6 1.6Z"/>' +
      '<path class="tf-sc" fill="none" stroke-width="0.7" stroke-linecap="round" d="M-3.6-0.6C-2.6-2.6-1.4-4.8 0.4-5.8C1.8-6.6 3.6-6.4 4.4-5"/>';
    const base =
      ring(o, 2.6, "tf-sd", 6) +
      ring(o, 1.4, "tf-sb", 1.2) +
      ring(o, 4.4, "tf-sc", 0.5, 'stroke-dasharray="3 2 1 2" stroke-opacity="0.6"');
    const anim =
      place(o.spots(count, 3.4), crest) +
      place(o.spots(count, 7.2, 0.5), '<circle class="tf-fc" r="0.7"/><circle class="tf-fc" cx="1.6" cy="-0.6" r="0.45"/>');
    return { base, anim, motion: "spin" };
  },
};
