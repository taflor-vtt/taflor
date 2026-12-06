// @ts-check
/**
 * Bundled base plugin `image-frames` (SPEC §7.16 row 4): the frames the GM puts around an image or
 * battlemap, from carved wood to tape (sets 1–4), with their colours and motions in `frames.css`.
 * The ids are `image-frames:<name>`, as images store them. The frame layer, the thickness and the
 * pauses stay the core's (`objects/imageFrames.js`), which writes the frame's class `if-<id>`
 * through cssId (`if-image-frames--arcane`). The seafaring frames are sea-pack's.
 */
import { IMAGE_FRAMES_SET1 } from "./set1.js";
import { IMAGE_FRAMES_SET2 } from "./set2.js";
import { IMAGE_FRAMES_SET3 } from "./set3.js";
import { IMAGE_FRAMES_SET4 } from "./set4.js";

/** The frames in picker order. */
export const FRAMES = [...IMAGE_FRAMES_SET1, ...IMAGE_FRAMES_SET2, ...IMAGE_FRAMES_SET3, ...IMAGE_FRAMES_SET4];

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    for (const { name, placement, animated, render } of FRAMES) {
      // An animated frame moves under the core's switch (R-4).
      const perf = animated ? { perfKey: "image-frames" } : {};
      ctx.registry.imageFrames.register(name, { label: `imageFrame.${name}`, placement, animated, ...perf, render });
    }
  },
};
