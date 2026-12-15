// @ts-check
import { readPage, startTable } from "../bootstrap.js";
import { offlineClientHost, portraitReader, readPlugins } from "../clientHost.js";
import { registerKind } from "../objects/registry.js";
import { startOfflinePlugins } from "../plugins/page.js";
import { registries } from "../plugins/registry.js";
import { TableSkin } from "../skin.js";
import { Table } from "../Table.js";
import { PreviewSync } from "./PreviewSync.js";
import { SpoilerSwitch } from "./SpoilerSwitch.js";
import { VEIL_KIND } from "./veil.js";
import { VeilObject } from "./VeilObject.js";

/**
 * The preview page's config (`taflor_server.api.preview_config`): a table as it was when the
 * page was rendered. It has no socket and no CSRF token, and its one endpoint
 * only reads: nothing a visitor does is sent anywhere.
 * @typedef {Object} PreviewConfig
 * @property {import("../types.js").TableInfo} table
 * @property {import("../types.js").Me} me  nobody at the table, role "preview"
 * @property {import("../types.js").ObjectData[]} objects  all of them, the hidden and fogged
 *   ones and GM info too
 * @property {string} portrait_url  a token's whole image (GET, `{id}` is the token's id)
 * @property {import("../types.js").PropDef[]} props
 * @property {import("../types.js").TableLooks} looks
 * @property {import("../types.js").SavedView[]} saved_views  the visitor's own, if they have any
 * @property {number[]} gm_user_ids  whose markers are the game master's (the plot's staff)
 * @property {string[]} [capabilities]  the table's (`state.capabilities`): a master plot's table
 *   has no `players`
 * @property {Record<string, string>} labels
 * @property {boolean} debug
 * @property {{skin?: string}} [theme]  the host's skin (`<plugin>:<name>`), "" for the core's look
 */

/** @type {{config: PreviewConfig, root: HTMLElement}} */
const { config, root } = readPage();
registerKind(VEIL_KIND, VeilObject);
const sync = new PreviewSync({
  table: config.table,
  me: config.me,
  objects: config.objects,
  props: config.props,
  looks: config.looks,
  savedViews: config.saved_views,
  portrait: portraitReader(config.portrait_url || null),
  capabilities: config.capabilities,
});
const table = new Table(root, { sync, host: offlineClientHost(sync, { gmIds: config.gm_user_ids, role: "preview", skin: config.theme?.skin }) });
/** @type {HTMLElement | null} */
const hint = document.querySelector("[data-preview-hint]");
const spoilers = new SpoilerSwitch({
  button: document.querySelector("[data-preview-spoilers]"),
  hint,
  access: table.access,
  sync,
  showcase: table.showcase,
});
// The bar sits outside the table's root: it takes the skin's tokens as well (sandbox.css).
{
  const bar = document.querySelector(".sandbox-bar");
  if (bar instanceof HTMLElement) new TableSkin(bar, registries.registry("skins"), config.theme?.skin ?? "", { stylesheet: false });
}
// The bundled plugins, from the host's config (`plugins`, `bundled.page_entries()`).
startTable(root, table, config, startOfflinePlugins({ plugins: readPlugins(config), table }));
// Where the bar has no room for the hint (preview.css takes it out of sight there), the table
// says it once, above the HUD bar (preview.css).
if (hint && spoilers.available && hint.offsetWidth <= 1) {
  table.hud.notify((hint.textContent || "").replace(/\s+/g, " ").trim());
}
