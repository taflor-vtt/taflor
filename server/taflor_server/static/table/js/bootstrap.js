// @ts-check
import { setLabels } from "./i18n.js";
import { setHostId } from "./objectSource.js";

/**
 * What every table page's entry module starts with (`main.js`, `sandbox/main.js`, the preview):
 * the config the server rendered into `#table-config`, with its labels and host id in place, and the root
 * element the table builds itself in.
 * @returns {{config: any, root: HTMLElement}}  the entry module types its own config
 */
export function readPage() {
  const configElement = document.getElementById("table-config");
  const root = document.getElementById("table-root");
  if (!configElement || !root) {
    throw new Error("table: #table-config or #table-root is missing");
  }
  const config = JSON.parse(configElement.textContent || "{}");
  setLabels(config.labels);
  setHostId(config.host_id);
  return { config, root };
}

/**
 * Start a table, once its plugins have started (`plugins`, the loader's promise; SPEC §7.4). A
 * socket the table opened while they loaded (`Table.connectEarly`) is acted on from then. With
 * `debug` (`settings.DEBUG`) it is exposed as `#table-root.tableClient`, a handle for the browser
 * console and end-to-end checks.
 * @param {HTMLElement} root
 * @param {import("./Table.js").Table} table
 * @param {{debug?: boolean}} config
 * @param {Promise<unknown> | null} [plugins]
 */
export function startTable(root, table, config, plugins = null) {
  const start = () => {
    table.start();
    if (config.debug) Object.defineProperty(root, "tableClient", { value: table });
  };
  if (plugins) plugins.then(start, start);
  else start();
}
