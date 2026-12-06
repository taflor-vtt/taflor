// @ts-check
/**
 * The demo table's entry module (taflor.org/demo/): the table client on SandboxSync, an
 * in-memory stand-in for the server, with the scene of `scene.js`. There is no server, socket
 * or account: nothing a visitor does leaves the browser. `?as=player` shows the scene as a
 * player sees it.
 *
 * `build.sh` puts the client (server/taflor_server/static/table) next to this file in `table/`.
 */
import { setLabels } from "./table/js/i18n.js";
import { offlineClientHost } from "./table/js/clientHost.js";
import { findBundledPlugins } from "./table/js/plugins/offline.js";
import { startOfflinePlugins } from "./table/js/plugins/page.js";
import { SandboxSync } from "./table/js/sandbox/SandboxSync.js";
import { Table } from "./table/js/Table.js";
import { GM_ID, PLAYER_ID, props, scene } from "./scene.js";

/** @typedef {{x: number, y: number, width: number, height: number}} ViewBox  centre and size */

const asPlayer = new URLSearchParams(window.location.search).get("as") === "player";
const root = /** @type {HTMLElement} */ (document.getElementById("table-root"));
setLabels({ "status.offline": "Demo" });

const demo = scene(asPlayer);
// The camera starts on a part of the desk that is readable, as large as it fits.
const portrait = window.matchMedia("(orientation: portrait)").matches;
// On a phone the heroes wear the plain token frame: an animated frame costs it frames.
const small = window.matchMedia("(max-width: 700px), (max-height: 500px)").matches;
const layout = portrait ? "portrait" : small ? "small_landscape" : "landscape";
/** @type {ViewBox} */
const view = demo.views[layout];
/** @type {Record<string, {x: number, y: number}>} */
const moved = layout === "portrait" ? demo.views.portrait_objects : layout === "small_landscape" ? demo.views.small_landscape_objects : {};

const sync = new SandboxSync({
  table: {
    id: "demo",
    name: "Demo",
    settings: { background_color: "", start_view: null, pattern: { enabled: true, key: "cloth-patterns:linen", opacity: 0.25 } },
    ext: {},
  },
  me: asPlayer ? { user_id: PLAYER_ID, is_gm: false, role: "player" } : { user_id: GM_ID, is_gm: true, role: "gm" },
  // The user's name in the presence list (the HUD's dot), as the page's switch names the seats.
  name: asPlayer ? "Player" : "Game master",
  objects: demo.objects.map((object) => (moved[object.id] ? { ...object, ...moved[object.id] } : object)),
  sources: demo.sources,
  props: props(),
  looks: { gm: "classic", gm_id: GM_ID, frames: small ? {} : { [PLAYER_ID]: "token-frames:crystal" } },
  roll: { header: "Test roll", expression: "4d6" },
  savedViews: demo.savedViews,
});
const table = new Table(root, {
  sync,
  host: offlineClientHost(sync, {
    members: demo.players.map((player) => ({ userId: player.user_id, name: player.name })),
    maxUploadMb: 20,
    // No endpoint: the Dice and Appearance settings apply to this page and are stored nowhere.
    prefs: { token_frame: "classic", ping_style: "ripple", color: "", cursor_style: "arrow", trail_style: "trails:steps" },
    dicePrefs: { skin: "dice-skins:light", effects: { one: "none", six: "dice-effects:glow", explode: "dice-effects:burst", crit: "dice-effects:glow", megacrit: "dice-effects:flash" }, effect_tint: "event" },
  }),
});
sync.rollLook = () => {
  const dice = table.dicePanel?.saved;
  if (!dice) return null;
  const color = table.looksPanel?.saved.color || null;
  return { ...dice, player_color: dice.effect_tint === "player" ? color : null };
};
{
  // Measured now that the root is the table's: never larger than life.
  const scale = Math.min(1, root.clientWidth / view.width, root.clientHeight / view.height);
  sync.table = { ...sync.table, settings: { ...sync.table.settings, start_view: { x: view.x, y: view.y, scale } } };
}
// The bundled plugins the build copied to table/plugins/ (the cloth patterns, ...).
{
  const { plugins, base } = await findBundledPlugins(new URL("./table/", import.meta.url));
  await startOfflinePlugins({ plugins, table, base });
}
table.start();

// The bar's "Roll dice": on the selected token, if there is one.
document.querySelector("[data-demo-roll]")?.addEventListener("click", () => {
  const [id] = table.selection.ids;
  const object = id ? table.store.get(id)?.data : null;
  sync.rollDice(object?.kind === "token" ? object : null);
  // Back to the table, so its keys (M, the arrows) work again.
  table.viewport.focus({ preventScroll: true });
});

// The bar: which view is open, and Reset keeps it.
for (const link of document.querySelectorAll("[data-demo-view]")) {
  if ((link.getAttribute("data-demo-view") === "player") === asPlayer) link.setAttribute("aria-current", "page");
}
document.querySelector("[data-demo-reset]")?.setAttribute("href", asPlayer ? "./?as=player" : "./");
