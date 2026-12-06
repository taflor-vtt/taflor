// The bundled `markers` plugin in the page's registries, started through the testkit's loader as
// the table page starts it: its styles (`plugins/markers/styles.json`: bare ids, owner
// "markers") and its kind `marker` (S4-E8c), for client tests that render or place markers. With
// it sea-pack, whose sea styles (`sea-pack:anchor`, ...) complete the server's list (D18).
// Import it after the fake `document` is set up.
import { startBundled } from "./bundled.mjs";

let started = null;

/** Start the plugin once; later calls do nothing. */
export async function registerMarkersPlugin() {
  started ??= startBundled("markers", "sea-pack");
  await started;
}
