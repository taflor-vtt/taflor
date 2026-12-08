// @ts-check
import { offlineClientHost } from "../clientHost.js";
import { setLabels } from "../i18n.js";
import { OFFLINE_CAPABILITIES, OfflineSync } from "../OfflineSync.js";
import { findBundledPlugins } from "../plugins/offline.js";
import { startOfflinePlugins } from "../plugins/page.js";
import { Table } from "../Table.js";
import { demoCombat, demoObjects, demoProps, demoSources } from "./demoObjects.js";

const params = new URLSearchParams(window.location.search);
/** The dev game's dice: plain rolls and two named ones, as a system plugin's `dice`. */
const DEMO_DICE_SPEC = {
  rolls: {
    act: { expression: "2d6", label: { en: "Act", de: "Handeln" } },
    check: { expression: "d20", label: { en: "Check", de: "Probe" } },
  },
};
// `?viewer`: the read-only table of a non-member; `?denied` the access dialog (`&anon`: with
// "Log in"); `?preview`: read-only with everything the GM sees (a master table's preview);
// `?locked`: the GM's table, locked (`table.access.setLocked(false)` in the console unlocks it);
// `?master`: a master plot's table, which opens locked with its card and pill (MasterLock.js).
const viewer = params.has("viewer");
const denied = params.has("denied");
const preview = params.has("preview");
const locked = params.has("locked");
const player = params.has("player") || viewer;
if (params.has("de")) {
  // A few German labels, to check that translated labels from #table-config are used.
  setLabels({ "status.offline": "Offline-Modus", "map.title": "Kampfkarte", "map.use": "Als Kampfkarte nutzen" });
}
const fogRange = Number(params.get("fog"));
const demoFog = {
  enabled: true,
  ...(fogRange > 0 ? { range: fogRange } : {}),
  ...(params.get("fogStyle") ? { style: params.get("fogStyle") } : {}),
};
const sync = new OfflineSync({
  // `?playerNotes`: players may create and style notes and draw paths; `?editAll`: players edit
  // everything.
  table: {
    id: "dev",
    name: "The Sunken Crypt",
    settings: {
      background_color: "",
      player_permissions: {
        ...(params.has("playerNotes")
          ? { note: { create: true, text: true, style: true, font: true, size: true, color: true, align: true }, path: { create: true } }
          : {}),
        ...(params.has("editAll") ? { edit_all: true } : {}),
      },
    },
    ext: {},
  },
  // A master plot's table has no players (SPEC §6.4).
  ...(params.has("master") ? { capabilities: OFFLINE_CAPABILITIES.filter((name) => name !== "players") } : {}),
  me: viewer
    ? { user_id: 9, is_gm: false, role: /** @type {const} */ ("viewer") }
    : preview
      ? { user_id: null, is_gm: false, role: /** @type {const} */ ("preview") }
    : player
      ? { user_id: 2, is_gm: false }
      : { user_id: 1, is_gm: true },
  // The user's name in the presence list (the HUD's dots): the player is Mara (`members`).
  name: viewer || preview ? null : player ? "Mara" : "Game master",
  // Players never receive hidden objects; the harness imitates the server filter. `?fog`: the
  // crypt starts with fog of war on (`?fog=2`: with a reveal range of 2 m; `&fogStyle=stars`: in
  // that look).
  objects: demoObjects()
    .filter((object) => !(player && object.hidden))
    .map((object) => (params.has("fog") && object.name === "Crypt" ? { ...object, data: { ...object.data, fog: demoFog } } : object)),
  sources: demoSources(),
  // `?combat=collect|order|gm`: a running combat; `?manual`: initiative is entered by hand.
  combat: demoCombat(params.get("combat")),
  rollOnSite: !params.has("manual"),
  props: demoProps(),
  // `?frame=vine`: the GM's and Sir Aldric's player's (user 2) token frame.
  looks: { gm: params.get("frame") || "classic", frames: { 2: params.get("frame") || "classic" } },
  diceSpec: DEMO_DICE_SPEC,
});
const root = /** @type {HTMLElement} */ (document.getElementById("table-root"));
const members = [
  { userId: 2, name: "Mara" },
  { userId: 3, name: "Jonas" },
];
const table = new Table(root, {
  sync,
  host: offlineClientHost(sync, {
    members,
    // Preferences from a static file: they show, but saving fails (no server).
    prefs: { url: new URL("../../dev-media/table-prefs.json", import.meta.url).href, csrfToken: "", initial: null },
    dicePrefs: { url: new URL("../../dev-media/dice-prefs.json", import.meta.url).href, csrfToken: "", initial: null },
    role: denied ? "denied" : viewer ? "viewer" : preview ? "preview" : undefined,
    // The master table's page says it opens locked (`config.identity.me.locked`).
    locked: params.has("master"),
    loginUrl: params.has("anon") ? "#login" : null,
    backUrl: "#campaign",
    // `?skin=<plugin>:<name>`: a registered skin, as a host's `host.theme.skin`.
    skin: params.get("skin") || "",
    // The dice log with this page's rolls and its roll field (`?realDice`: the game rolls real
    // dice, `?noRoller`: the host has it off).
    rolls: { page: async () => ({ records: [], cursor: null }) },
    dice: {
      roller: !params.has("noRoller"),
      manualRolls: params.has("realDice") ? "all" : "none",
      game: "dev",
      notation: "spec",
      spec: DEMO_DICE_SPEC,
    },
  }),
});
if (locked) table.access.setLocked(true);
// Exposed like a debug page's table (bootstrap.js), for the console and the T24 perf harness.
Object.defineProperty(root, "tableClient", { value: table });
// What reaches the sync while the table is read-only is a gate that failed (`window.leaks`).
// Previews are not watched: they store nothing, and a drag the lock cancelled sends one on
// purpose (the object back in place, for everyone else).
/** @type {string[]} */
const leaks = [];
for (const method of ["update", "create", "delete", "duplicate", "convert", "upload", "updateTable", "setCloth",
  "setSavedViews", "showcase", "combat", "fogReset", "removeBattlemap", "ping", "pullView", "die"]) {
  const original = /** @type {any} */ (sync)[method];
  if (typeof original !== "function") continue;
  /** @type {any} */ (sync)[method] = (/** @type {any[]} */ ...args) => {
    if (table.access.readOnly) {
      leaks.push(method);
      console.error(`table: "${method}" reached the sync on a read-only table`, args);
    }
    return original.apply(sync, args);
  };
}
// The bundled plugins (the cloth patterns, ...): from Django's static files or the source tree.
{
  const { plugins, base } = await findBundledPlugins(new URL("../../", import.meta.url));
  await startOfflinePlugins({ plugins, table, base });
}
table.start();

Object.assign(window, { table, sync, leaks });
