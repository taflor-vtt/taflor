// @ts-check
/**
 * The bundled plugin media (SPEC §7.16, row 8 of the base plugins; D6): audio and video on the
 * table. It brings the kinds `media:audio` and `media:video`: their players (`AudioObject`,
 * `VideoObject` on `MediaObject`, with `MediaControls`), the playback the GM shares, kept in step
 * on the server's clock (`PlaybackSync`), each user's own audio volume (`AudioMasterVolume`), and
 * through the audio kind's `attach` (D21) the inspector's track volume. Both come from uploads
 * alone; the server keeps its own rules for them (`operations.create_file_object`, its upload
 * checks of type and size, `protocol.clean_playback`), which the manifest declares (D17).
 */
import { kinds } from "@taflor/api";

import { audioMasterVolume } from "./AudioMasterVolume.js";
import { AudioObject } from "./AudioObject.js";
import { AUDIO_KIND } from "./MediaObject.js";
import { t, useLabels } from "./labels.js";
import { AUDIO_SIZE, mediaOffline, VIDEO_SIZE } from "./offline.js";
import { readPlayback } from "./PlaybackSync.js";
import { VideoObject } from "./VideoObject.js";

/** @typedef {import("../../static/table/js/Table.js").Table} Table */
/** @typedef {import("../../static/table/js/access.js").Access} Access */

/** Who owns what `attach` registers on the table. */
const OWNER = "media";

/**
 * The audio kind's browser half (§7.7); the manifest brings the rest (layer, snap, its 64 px
 * minimum, player fields).
 * @type {import("../../static/table/js/objects/kind.js").KindDef}
 */
export const audioKind = {
  Class: AudioObject,
  offline: mediaOffline(AUDIO_SIZE),
  attach: (table) => attach(table),
};

/** @type {import("../../static/table/js/objects/kind.js").KindDef} */
export const videoKind = {
  Class: VideoObject,
  offline: mediaOffline(VIDEO_SIZE),
};

export default {
  /** @param {any} ctx */
  activate(ctx) {
    useLabels(ctx.plugin.t);
    ctx.registry.objectKinds.register("audio", audioKind);
    ctx.registry.objectKinds.register("video", videoKind);
  },
};

/**
 * The audio kind's table parts: the user's saved audio volume, and the inspector's track volume
 * for the GM. What it returns takes them down.
 * @param {Table} table
 * @returns {() => void}
 */
export function attach(table) {
  /** @type {(() => void)[]} */
  const offs = [];
  // Each user's own volume: the access learns who it is before a state's objects are made, so a
  // playing track starts at the saved volume.
  const access = table.store.access;
  const follow = () => audioMasterVolume.setUser(access.userId ?? null);
  follow();
  offs.push(access.on("change", follow));
  const mix = trackVolume(table);
  offs.push(table.mounts.inspector.register(`${OWNER}:audio`, {
    kind: AUDIO_KIND,
    element: mix.element,
    when: (/** @type {any[]} */ objects, /** @type {Access} */ access) => access.mayManage && objects.length === 1 && objects[0] instanceof AudioObject,
    show: (/** @type {any[]} */ objects) => mix.show(objects[0]),
  }, OWNER));
  return () => {
    for (const off of offs.splice(0).reverse()) off();
  };
}

/**
 * The inspector's "track volume for everyone": the shared volume of the one selected track,
 * which the GM sets (each user's own volume multiplies it).
 * @param {Table} table
 */
export function trackVolume(table) {
  const input = /** @type {HTMLInputElement} */ (kinds.ui.input("range", { min: "0", max: "100", step: "1" }));
  const element = kinds.ui.field(t("inspector.audioMix"), input);
  element.classList.add("table-inspector__gm");
  /** @param {boolean} final */
  const change = (final) => {
    const objects = table.inspector.objects;
    const audio = objects.length === 1 ? objects[0] : null;
    if (audio instanceof AudioObject && table.store.access.mayManage) audio.setSharedVolume(Number(input.value) / 100, final);
  };
  input.addEventListener("input", () => change(false));
  input.addEventListener("change", () => change(true));
  return {
    element,
    input,
    /** @param {any} audio */
    show: (audio) => kinds.ui.setValue(input, String(Math.round(readPlayback(audio.data.data.playback).volume * 100)), true),
  };
}
