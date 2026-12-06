// @ts-check
import { readPage, startTable } from "./bootstrap.js";
import { readClientHost, readPlugins } from "./clientHost.js";
import { startPlugins } from "./plugins/page.js";
import { ProtocolReload } from "./protocolVersion.js";
import { SyncClient } from "./SyncClient.js";
import { Table } from "./Table.js";

/** @typedef {import("./types.js").TableConfig} TableConfig */

/** @type {{config: TableConfig, root: HTMLElement}} */
const { config, root } = readPage();
const sync = new SyncClient({ ws_url: config.ws_url || "" });
// The page config is the ClientHost's configuration (SPEC §3.5); while the table is read-only for
// the user, its providers write nothing, like the socket.
const host = readClientHost(config, { readOnly: () => sync.readOnly });
// A server of another protocol version (after a deploy): reload for the JavaScript that fits.
new ProtocolReload({ root }).watch(sync);
const plugins = readPlugins(config);
// The plugins' `ctx.host` is the table's own host object.
const table = new Table(root, { sync, host, plugins });
// The socket opens now and the plugins load meanwhile; the table takes what it brings once they
// have started (`startTable`).
table.connectEarly();
startTable(root, table, config, startPlugins({ plugins, host, sync, table }));
