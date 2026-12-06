// @ts-check
/**
 * A deterministic random generator seeded by a text: mulberry32 over the text's FNV-1a hash, as
 * the table client's own (`math.js` `seededRandom`), so a skin paints the same face every time.
 * @param {string} text
 * @returns {() => number}  values in [0, 1)
 */
export function seededRandom(text) {
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 0x01000193);
  let state = hash | 0;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), state | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
