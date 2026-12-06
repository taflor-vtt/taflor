// A host's own plugins (TABLE_HOST_PLUGIN_DIRS, test_host_plugins.py on the server's side): from a
// directory outside taflor-server they start in the page's registries beside Taflor's bundled
// plugins, trusted as those are, and their ids are under their prefix as everyone's.
import assert from "node:assert/strict";
import { cpSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.window.matchMedia ??= () => ({ matches: false, addEventListener() {} });
void Element;
const { fakeHost, perfProbe, readManifest, assertRegisteredAsDeclared } = await import("../../../../testkit/index.js");
const { registries } = await import("../../static/table/js/plugins/registry.js");
const { PluginLoader } = await import("../../static/table/js/plugins/loader.js");
const { Mounts } = await import("../../static/table/js/plugins/mounts.js");
const { Tools } = await import("../../static/table/js/tools.js");
const { Access } = await import("../../static/table/js/access.js");

const FIXTURES = fileURLToPath(new URL("../fixtures/host-plugins/", import.meta.url));
const PLUGINS = fileURLToPath(new URL("../../plugins/", import.meta.url));

test("a host's content and code plugin load from outside taflor-server, beside its own", async (t) => {
  const root = mkdtempSync(join(tmpdir(), "taflor-host-plugins-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  cpSync(FIXTURES, root, { recursive: true });
  // The page's lock in load order (bundled.page_entries): Taflor's dice, then the host's plugins,
  // host-lantern after the dice it requires. The server serves all under table/plugins/<id>/.
  const dirs = new Map([["dice", join(PLUGINS, "dice")], ["host-cloth", join(root, "host-cloth")], ["host-lantern", join(root, "host-lantern")]]);
  const base = (/** @type {string} */ id) => `${pathToFileURL(/** @type {string} */ (dirs.get(id))).href}/`;
  const manifests = new Map([...dirs].map(([id, dir]) => [id, readManifest(dir)]));
  const entries = [...manifests].map(([id, manifest]) => ({
    id,
    version: manifest.version,
    url: manifest.entry ? `${base(id)}${manifest.entry}` : null,
    integrity: null,
    settings: {},
    asset_version: "test",
    manifest,
  }));
  const mounts = new Mounts();
  const tools = new Tools();
  const access = new Access({ role: "gm", me: { user_id: 1, is_gm: true } });
  tools.applyAccess(access);
  const errors = [];
  const loader = new PluginLoader(entries, {
    registries,
    host: fakeHost(),
    access,
    frame: perfProbe().scheduler,
    mounts,
    tools,
    base,
    notify: () => {},
    console: { warn: () => {}, error: (/** @type {unknown[]} */ ...args) => errors.push(args.map(String).join(" ")) },
    fetchJson: async (/** @type {string} */ url) => JSON.parse(readFileSync(fileURLToPath(url.split("?")[0]), "utf8")),
    sessionStorage: null,
    document: null,
    window: null,
    search: "",
  });
  await loader.load();
  try {
    assert.deepEqual(errors, []);
    assert.deepEqual([...loader.runs.values()].map((run) => [run.entry.id, run.state]), [["dice", "active"], ["host-cloth", "active"], ["host-lantern", "active"]]);
    for (const [id, manifest] of manifests) if (id !== "dice") assertRegisteredAsDeclared(registries, manifest);
    // Their ids are under their prefix, as every plugin's (N1): a bare id is the core's.
    const patterns = registries.registry("clothPatterns");
    assert.equal(patterns.get("host-cloth:felt")?.label, "pattern.felt");
    assert.equal(patterns.owner("host-cloth:felt"), "host-cloth");
    assert.equal(patterns.get("felt"), undefined);
    assert.ok(registries.registry("tableEffects").get("host-lantern:glow"));
    assert.ok(tools.list().some((one) => one.id === "host-lantern:lantern" && one.owner === "host-lantern"));
    // Trusted as Taflor's bundled plugins are: the core's labels are its fallback.
    assert.equal(loader.runs.get("host-lantern")?.handle?.ctx.plugin.t("menu.delete"), "Delete");
  } finally {
    for (const id of [...loader.runs.keys()].reverse()) await loader.stop(id, "unmount");
  }
});
