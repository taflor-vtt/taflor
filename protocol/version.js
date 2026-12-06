/**
 * The versions of the protocol package, without any Node API, so the browser client can import
 * them as they are (no build step). Node code may use index.js, which re-exports these.
 */

/**
 * The wire protocol version (SPEC §6.2). Version 2 was Taflor's first. Version 3 names every
 * plugin's registry entries and object kinds '<plugin>:<name>' (SPEC §3.6, §7.7).
 */
export const PROTOCOL_VERSION = 3;

/** The plugin API version (SPEC §3.7). Pre-release: no API has been published yet. */
export const API_VERSION = "1.0.0";

/** Every schema's `$id` starts with this. */
export const BASE_URI = "https://taflor.org/schemas/";
