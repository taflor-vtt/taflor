// The bundled base plugins for the client's tests: started through the testkit's loader
// (`mountPlugin`) into the page's registries, as the table page starts them, so the core's
// readers (papers, fog styles, ...) see what a page with the plugins sees.
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { mountPlugin, readManifest } from "../../../../testkit/index.js";

const PLUGINS = fileURLToPath(new URL("../../plugins/", import.meta.url));

/**
 * Start the bundled plugins `ids` once per test module, their ids under their prefix
 * (`<plugin>:<name>`, N1), as on the page.
 * @param {...string} ids
 * @returns {Promise<Awaited<ReturnType<typeof mountPlugin>>[]>}
 */
export async function startBundled(...ids) {
  globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
  const { registries } = await import("../../static/table/js/plugins/registry.js");
  const mounted = [];
  for (const id of ids) {
    const dir = join(PLUGINS, id);
    mounted.push(await mountPlugin(readManifest(dir), { dir, bundled: true, registries }));
  }
  return mounted;
}
