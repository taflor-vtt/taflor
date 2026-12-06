// @ts-check
/**
 * Bundled base plugin `token-frames` (SPEC §7.16 row 4): the frames a user puts around their
 * tokens (vine to web), with their colours and motions in `frames.css`. The ids are
 * `token-frames:<name>`, and a token's `data-frame` carries them through cssId
 * (`token-frames--vine`). `classic` and the frame machinery (`tokenLooks`, the camera freeze)
 * stay the core's. The seafaring frames are sea-pack's.
 */
import { BUILDERS } from "./frames.js";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    for (const [id, build] of Object.entries(BUILDERS)) {
      // Every one of them has an animated layer, under the core's switch (R-4).
      ctx.registry.tokenFrames.register(id, { label: `frame.${id}`, animated: true, perfKey: "token-frames", build });
    }
  },
};
