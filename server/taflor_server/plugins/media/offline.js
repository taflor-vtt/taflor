// @ts-check

/** @typedef {import("../../static/table/js/types.js").ObjectData} ObjectData */
/** @typedef {import("../../static/table/js/types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("../../static/table/js/objects/kind.js").KindOffline} KindOffline */

/** A new medium's playback (`protocol.default_playback`); the server stamps `updated_at`. */
export const DEFAULT_PLAYBACK = Object.freeze({ playing: false, loop: false, volume: 0.8, position: 0 });
/** The size audio and video players start with (`operations.DEFAULT_SIZES`). */
export const AUDIO_SIZE = Object.freeze({ width: 320, height: 112 });
export const VIDEO_SIZE = Object.freeze({ width: 480, height: 270 });
/** The longest position the server takes, in seconds (`protocol.MAX_MEDIA_SECONDS`). */
export const MAX_MEDIA_SECONDS = 1_000_000;

const PLAYBACK_FLAGS = ["playing", "loop"];
const PLAYBACK_FIELDS = new Set([...PLAYBACK_FLAGS, "volume", "position", "updated_at"]);

/**
 * Why the server's `clean_playback` refuses `playback`; null: it takes it.
 * @param {unknown} playback
 * @returns {string | null}
 */
export function playbackProblem(playback) {
  if (!playback || typeof playback !== "object" || Array.isArray(playback)) return "playback must be an object";
  const value = /** @type {Record<string, unknown>} */ (playback);
  const unknown = Object.keys(value).filter((field) => !PLAYBACK_FIELDS.has(field)).sort();
  if (unknown.length) return `unknown playback field ${unknown[0]}`;
  for (const flag of PLAYBACK_FLAGS) {
    if (flag in value && typeof value[flag] !== "boolean") return `playback ${flag} must be a boolean`;
  }
  for (const [field, upper] of /** @type {const} */ ([["volume", 1], ["position", MAX_MEDIA_SECONDS]])) {
    if (!(field in value)) continue;
    const number = value[field];
    if (typeof number !== "number" || !Number.isFinite(number)) return `playback ${field} must be a number`;
    if (number < 0 || number > upper) return `playback ${field} is out of range`;
  }
  return null;
}

/**
 * Audio or video on a page without a server (`OfflineSync`: dev harness, sandbox, demo), by the
 * server's rules: they come only from an upload (`operations.create_file_object`, never
 * `object.create`), and `protocol.clean_playback` checks and stamps their playback.
 * @param {{width: number, height: number}} size
 * @returns {KindOffline}
 */
export function mediaOffline(size) {
  return {
    create: () => ({ refused: { message: "unknown kind", code: "kind.unavailable" } }),
    refuse: (_object, patch) => (patch.data && "playback" in patch.data ? playbackProblem(patch.data.playback) : null),
    // The server's clock is this page's here; it stamps every change of the playback.
    update(object, patch) {
      if (patch.data && "playback" in patch.data) object.data.playback = { ...object.data.playback, updated_at: Date.now() };
    },
    upload: { ...size, data: { playback: { ...DEFAULT_PLAYBACK, updated_at: 0 } } },
  };
}
