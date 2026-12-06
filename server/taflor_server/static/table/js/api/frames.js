// @ts-check
/**
 * `@taflor/api` `frames` (D5): the helpers of the frame registries, shared by the core's frames
 * and the bundled `token-frames`, `image-frames` and `sea-pack` plugins. **Experimental:** it
 * may change within API 1.x until a third-party frame plugin needs it (§13.4).
 * `frames.token` draws along a token's
 * outline (`tokenFrames` builders), `frames.image` holds the image frame layer's contract and
 * drawing helpers (`imageFrames` renders).
 */
export * as token from "./tokenFrames.js";
export * as image from "./imageFrames.js";
