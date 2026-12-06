// What the client shares with the server for the protocol decisions: the error codes it matches
// on (errorCodes.js), what the offline table offers (OfflineSync, like the default host) and how
// it refuses a player's change of a guarded value. Prints them; test_js_clients.py compares them
// with protocol.ERROR_CODES, host.DEFAULT_CAPABILITIES and permissions.REFUSALS.
globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ setTimeout, clearTimeout, addEventListener() {}, removeEventListener() {} });
const { ERROR } = await import("../static/table/js/errorCodes.js");
const { guardRefusalText, OFFLINE_CAPABILITIES } = await import("../static/table/js/OfflineSync.js");
const { PERMISSION_PROPERTIES } = await import("../static/table/js/permissions.js");

/** @type {Record<string, string>} `kind.property`, `kind.` for a key no switch guards */
const refusals = {};
for (const [kind, properties] of Object.entries(PERMISSION_PROPERTIES)) {
  for (const property of [...Object.keys(properties), ""]) refusals[`${kind}.${property}`] = guardRefusalText(kind, property || undefined);
}
console.log(JSON.stringify({ codes: Object.values(ERROR).sort(), offlineCapabilities: [...OFFLINE_CAPABILITIES].sort(), refusals }));
