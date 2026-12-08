// @ts-check
/**
 * The bundled plugins for a page without a server config: the dev harness (`dev.html`) and the
 * website's demo (`startOfflinePlugins` in `page.js` loads them). They read each plugin's manifest and build its lock entry the way
 * `bundled.page_entries()` does, without integrity or asset version (the URLs carry `?v=dev`).
 *
 * The plugins' folder is looked for, in this order:
 * - `plugins/` next to the page's `table/` folder, as Django serves them (`BundledPluginsFinder`:
 *   `STATIC_URL/table/plugins/<id>/`, so `dev.html` under runserver) and as the demo's build
 *   copies them;
 * - `../../plugins/` from `static/table/`: the source tree (`server/taflor_server/plugins/`), for
 *   `dev.html` served by a plain file server from the repository's root.
 * A page served from `static/table/` itself (a file server started there) reaches neither: it runs
 * without plugins.
 */

/**
 * The bundled plugins the offline pages load, in the server's load order (`bundled.py`: system
 * plugins, then client ones, then skins, then content ones, each by id). The code plugins import
 * `@taflor/api`, so a page that loads them maps that name in an import map (`dev.html`, the demo's
 * `index.html`). `test_bundled` holds the list to the server's order.
 */
export const OFFLINE_PLUGIN_IDS = Object.freeze([
  "standard",
  "cursors",
  "dice",
  "dice-effects",
  "dice-skins",
  "effects-magic",
  "effects-water",
  "effects-weather",
  "effects-wonders",
  "fog-styles",
  "gminfo",
  "image-frames",
  "markers",
  "measure",
  "media",
  "paths",
  "pings",
  "props-basic",
  "sea-pack",
  "token-frames",
  "papers",
  "trails",
  "cloth-patterns",
]);

/** The manifest fields the page config sends (`bundled.PAGE_MANIFEST_FIELDS`). */
const PAGE_MANIFEST_FIELDS = ["kind", "requires", "contributes", "performance", "styles", "labels", "sheets", "messages"];

/**
 * The namespaced messages the plugins' manifests declare (`messages`), by type
 * (`x.<id>.<name>`), as `OfflineSync` checks them where it is the authority. Without a payload
 * check: the page has no JSON Schema validator, and an offline page runs its own plugins.
 * @param {readonly import("../types.js").PluginLockEntry[]} plugins
 * @returns {Record<string, import("../OfflineSync.js").OfflineMessage>}
 */
export function offlineMessages(plugins) {
  /** @type {Record<string, import("../OfflineSync.js").OfflineMessage>} */
  const declared = {};
  for (const plugin of plugins) {
    for (const message of plugin.manifest?.messages ?? []) {
      declared[`x.${plugin.id}.${message.name}`] = {
        mode: message.mode,
        roles: [...message.roles],
        ...(message.to ? { to: message.to } : {}),
        ...(message.rate ? { rate: message.rate } : {}),
      };
    }
  }
  return declared;
}

/**
 * @param {URL} tableDir  the URL of the core's `table/` folder (ending in "/")
 * @param {readonly string[]} [ids]
 * @returns {Promise<{plugins: import("../types.js").PluginLockEntry[], base: (id: string) => string}>}
 */
export async function findBundledPlugins(tableDir, ids = OFFLINE_PLUGIN_IDS) {
  for (const folder of [new URL("plugins/", tableDir), new URL("../../plugins/", tableDir)]) {
    const manifests = await Promise.all(ids.map((id) => readManifest(new URL(`${id}/table-plugin.json`, folder))));
    if (manifests.some((manifest) => !manifest)) continue;
    const plugins = manifests.map((manifest) => {
      const found = /** @type {Record<string, any>} */ (manifest);
      const base = new URL(`${found.id}/`, folder).href;
      return /** @type {import("../types.js").PluginLockEntry} */ ({
        id: found.id,
        version: found.version,
        url: found.entry ? `${base}${found.entry}?v=dev` : null,
        integrity: null,
        settings: {},
        asset_version: "dev",
        manifest: Object.fromEntries(PAGE_MANIFEST_FIELDS.filter((field) => field in found).map((field) => [field, found[field]])),
      });
    });
    return { plugins, base: (id) => new URL(`${id}/`, folder).href };
  }
  console.warn("[table] the bundled plugins are not reachable from this page: it runs without them");
  return { plugins: [], base: (id) => new URL(`plugins/${id}/`, tableDir).href };
}

/** @param {URL} url */
async function readManifest(url) {
  try {
    const response = await fetch(url);
    if (!response.ok) return null;
    const manifest = await response.json();
    return manifest && typeof manifest.id === "string" ? manifest : null;
  } catch {
    return null;
  }
}
