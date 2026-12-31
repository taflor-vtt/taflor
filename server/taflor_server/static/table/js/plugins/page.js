// @ts-check
import { frameScheduler } from "./frame.js";
import { hooks } from "./hooks.js";
import { ErrorReporter, loadPlugins } from "./loader.js";
import { pluginMessages } from "./messages.js";
import { offlineMessages } from "./offline.js";
import { registries } from "./registry.js";
import { pluginObjects } from "./objects.js";
import { pluginTable } from "./tableExt.js";

/**
 * The table page's plugins (SPEC §7.4): the loader with the page's services. Its `plugin.error`
 * reports go out through the socket once it is open (`ErrorReporter` keeps them until then).
 * @param {{plugins: import("../types.js").PluginLockEntry[], host: import("../types.js").ClientHost,
 *   sync: import("../SyncClient.js").SyncClient, table: import("../Table.js").Table}} page
 * @returns {Promise<import("./loader.js").PluginLoader> | null}  null without plugins (or access)
 */
export function startPlugins({ plugins, host, sync, table }) {
  if (!plugins.length || table.access.role === "denied") return null;
  const reporter = new ErrorReporter({ send: (message) => sync.reportPluginError(message) });
  sync.on("status", (status) => {
    if (status === "open") reporter.flush();
  });
  return loadPlugins(plugins, {
    registries,
    host,
    access: table.access,
    frame: frameScheduler(),
    hooks,
    notify: (message, level) => table.hud.notify(message, level),
    mounts: table.mounts,
    tools: table.tools,
    messages: pluginMessages(sync),
    table: pluginTable({ store: table.store, sync, access: table.access }),
    objects: pluginObjects({ store: table.store, sync, access: table.access }),
    reporter,
    search: location.search,
  });
}

/**
 * The plugins of a page without a socket: a host's sandbox and preview, the dev harness, the
 * website's demo (SPEC §7.4). The same loader, with no `plugin.error` reports (there is no server
 * to send them to; the console has them). `plugins` is the lock with its manifest fields, as
 * `bundled.page_entries()` makes it: a host puts it into the page's config as `plugins`.
 * @param {{plugins: import("../types.js").PluginLockEntry[], table: import("../Table.js").Table,
 *   host?: import("../types.js").ClientHost, base?: (id: string) => string}} page  `host`: the
 *   page's ClientHost, else the table's; `base`: the URL of a plugin's folder (ending in "/"),
 *   else `table/plugins/<id>/` next to the core's `table/js/`
 * @returns {Promise<import("./loader.js").PluginLoader> | null}  null without plugins (or access)
 */
export function startOfflinePlugins({ plugins, table, host, base }) {
  if (!plugins.length || table.access.role === "denied") return null;
  // The page's OfflineSync is the authority of the plugins' messages: it learns what they declare.
  /** @type {{declareMessages?: (messages: ReturnType<typeof offlineMessages>) => void} | null} */ (table.sync)?.declareMessages?.(offlineMessages(plugins));
  return loadPlugins(plugins, {
    registries,
    host: host ?? table.host,
    access: table.access,
    frame: frameScheduler(),
    hooks,
    notify: (message, level) => table.hud.notify(message, level),
    // The page's chrome and tool chain, as on a table page: a plugin's "Add" entries, HUD
    // buttons, menus and tools show there.
    mounts: table.mounts,
    tools: table.tools,
    // The page's sync (OfflineSync) answers them as the offline authority.
    ...(table.sync ? { messages: pluginMessages(table.sync) } : {}),
    ...(table.store
      ? {
          table: pluginTable({ store: table.store, sync: table.sync, access: table.access }),
          objects: pluginObjects({ store: table.store, sync: table.sync, access: table.access }),
        }
      : {}),
    reporter: new ErrorReporter(),
    search: location.search,
    ...(base ? { base } : {}),
  });
}
