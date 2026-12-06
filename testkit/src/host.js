// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
import { OFFLINE_CAPABILITIES, readClientHost } from "./client.js";

/**
 * @typedef {Object} FakeHostOptions
 * @property {"gm" | "player" | "viewer" | "denied"} [role]  the user's role; default "gm"
 * @property {number | null} [userId]  default 1; null: an anonymous viewer
 * @property {string} [name]  default "Tester"
 * @property {{userId: number, role: string, name: string}[]} [members]  default: the user alone
 * @property {Iterable<string>} [capabilities]  what the table offers; default the offline
 *   table's (`OFFLINE_CAPABILITIES`)
 * @property {string} [lang]  default "en"
 * @property {string} [skin]
 * @property {Record<string, any>} [host]  more of the page config's `host` block (`tokens`,
 *   `library`, `sheets`, `rolls`, `props`, `prefs`, `files`), as `page-config/v1.json` has them
 */

/**
 * A `ClientHost` (SPEC §3.5) as a page with this config would build it: read by the client's own
 * `readClientHost`, so it has the real shape. Providers the options don't name are missing, as
 * on a host without them.
 * @param {FakeHostOptions} [options]
 * @returns {import("../../server/taflor_server/static/table/js/types.js").ClientHost}
 */
export function fakeHost({
  role = "gm",
  userId = 1,
  name = "Tester",
  members,
  capabilities = OFFLINE_CAPABILITIES,
  lang = "en",
  skin = "",
  host = {},
} = {}) {
  const me = { userId, role, name, locked: false };
  const config = {
    csrf_token: "test-csrf",
    identity: {
      me,
      members: members ?? (userId === null ? [] : [{ userId, role, name }]),
      gmIds: role === "gm" && userId !== null ? [userId] : [],
      myActors: [],
    },
    host: { theme: { skin }, i18n: { lang }, ...host },
  };
  const clientHost = readClientHost(/** @type {any} */ (config));
  clientHost.capabilities = new Set(capabilities);
  return clientHost;
}
