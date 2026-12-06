// @ts-check
import { Access } from "../access.js";
import { t } from "../i18n.js";
import { renderPathExtras } from "../objects/pathExtras.js";
import { pathStyle, pathStyleIds } from "../objects/pathStyles.js";
import { pathStyleSwatch } from "../objects/pathSwatch.js";
import { findBundledPlugins } from "../plugins/offline.js";
import { startOfflinePlugins } from "../plugins/page.js";

// Most styles are the paths plugin's: started as on dev.html, for a page without a table.
{
  const { plugins, base } = await findBundledPlugins(new URL("../../", import.meta.url));
  const access = new Access({ role: "gm", me: { user_id: 1, is_gm: true } });
  await startOfflinePlugins({ plugins, base, host: /** @type {any} */ ({}), table: /** @type {any} */ ({ access, hud: { notify: console.warn } }) });
}

/** Every path style rendered like on the table, at three zoom levels, plus its swatch. */

const params = new URLSearchParams(location.search);
const ZOOMS = [0.5, 1, 2];
const DEMO_BOX = { width: 340, height: 120 };
/** A curve with a bend and a turn back, so stamps show how they follow the tangent. */
const DEMO_NODES = [
  { x: 20, y: 90, in: null, out: /** @type {[number, number]} */ ([60, -70]), type: /** @type {const} */ ("smooth") },
  { x: 170, y: 60, in: /** @type {[number, number]} */ ([-40, -30]), out: /** @type {[number, number]} */ ([40, 30]), type: /** @type {const} */ ("smooth") },
  { x: 320, y: 40, in: /** @type {[number, number]} */ ([-50, 60]), out: null, type: /** @type {const} */ ("smooth") },
];
/** For the extras: a curve running right to left, so the label must flip to stay upright. */
const BACKWARDS_NODES = DEMO_NODES.slice()
  .reverse()
  .map((node) => ({ ...node, in: node.out, out: node.in }));

document.body.classList.add(`bg-${params.get("bg") || "table"}`);

const controls = /** @type {HTMLElement} */ (document.getElementById("paths-dev-controls"));
for (const [label, key, value] of /** @type {const} */ ([
  ["Table", "bg", ""],
  ["Parchment", "bg", "parchment"],
  ["Grass", "bg", "grass"],
  ["Own motion", "motion", "own"],
  ["Step by step", "motion", "trail"],
  ["Extras", "extras", "1"],
])) {
  const link = document.createElement("a");
  const next = new URLSearchParams(params);
  if (value && next.get(key) !== value) next.set(key, value);
  else next.delete(key);
  link.href = `?${next}`;
  link.textContent = label;
  link.style.color = "inherit";
  controls.append(link);
}

const root = /** @type {HTMLElement} */ (document.getElementById("paths-dev"));
const only = params.get("style");
const extras = params.has("extras");
for (const id of pathStyleIds()) {
  const style = pathStyle(id);
  if (only && only !== id) continue;
  const row = document.createElement("div");
  row.className = "paths-dev__row";
  row.dataset.style = id;
  const name = document.createElement("div");
  name.textContent = `${t(style.label)} (${id})`;
  const zooms = document.createElement("div");
  zooms.className = "paths-dev__zooms";
  for (const zoom of ZOOMS) {
    const demo = pathStyleSwatch(id, {
      nodes: extras && zoom === 2 ? BACKWARDS_NODES : DEMO_NODES,
      viewBox: `0 0 ${DEMO_BOX.width} ${DEMO_BOX.height}`,
      seed: `demo-${id}`,
      data: {
        motion: params.get("motion") || "none",
        motion_speed: Number(params.get("speed")) || 1,
        ...(extras ? { start: "paths:dot", end: params.get("end") || (zoom === 1 ? "paths:cross" : zoom === 2 ? "paths:flag" : "paths:arrow"), label: "To the old mill", label_side: zoom === 1 ? "below" : "above" } : {}),
      },
      render: extras ? renderPathExtras : undefined,
    });
    demo.classList.remove("table-path-swatch");
    demo.setAttribute("width", String(DEMO_BOX.width * zoom));
    demo.setAttribute("height", String(DEMO_BOX.height * zoom));
    zooms.append(demo);
  }
  row.append(name, pathStyleSwatch(id), zooms);
  root.append(row);
}
