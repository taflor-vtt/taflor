// @ts-check
/**
 * The ids of the bundled plugins' object kinds that the core itself names (N1, D3): permissions,
 * the offline server and the props layer treat them by id. A plugin's kind is
 * `<plugin>:<name>` like any entry it owns (`plugins/ids.js`). The core kinds are bare:
 * `image`, `map`, `token`, `note`, `prop`.
 */

export const MARKER_KIND = "markers:marker";
export const PATH_KIND = "paths:path";
export const DIE_KIND = "dice:die";
export const MEASURE_KIND = "measure:measure";
export const GMINFO_KIND = "gminfo:gminfo";
export const AUDIO_KIND = "media:audio";
export const VIDEO_KIND = "media:video";
