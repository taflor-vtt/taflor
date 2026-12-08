// The PbtA example system's character sheet: a page in a sandboxed frame of the table, which
// talks to the table only through the sheet protocol (SPEC §7.14, taflor-sheet.js, a copy of
// @taflor/testkit's). It reads its character with doc.get, marks harm with doc.update (the
// token's health follows on the server), renames it the same way, and rolls 2d6 plus a stat with
// roll.request: the server
// rolls by the system's dice spec, and the tray shows the result to the table.
import { connectSheet } from "./taflor-sheet.js";

const STATS = ["cool", "hard", "hot", "sharp"];
const TEXT = {
  en: {
    name: "Name",
    stats: "Stats",
    harm: "Harm",
    roll: (stat) => `Act with ${stat}`,
    mark: (n, max) => `Harm ${n} of ${max}`,
    result: (label, total, outcome) => `${label}: ${total}${outcome ? `, ${outcome}` : ""}`,
    outcomes: { fail: "miss", "weak-hit": "weak hit, at a cost", success: "strong hit" },
    stat: { cool: "Cool", hard: "Hard", hot: "Hot", sharp: "Sharp" },
    conflict: "The character changed meanwhile. Shown again as it is now.",
  },
  de: {
    name: "Name",
    stats: "Werte",
    harm: "Schaden",
    roll: (stat) => `Handeln mit ${stat}`,
    mark: (n, max) => `Schaden ${n} von ${max}`,
    result: (label, total, outcome) => `${label}: ${total}${outcome ? `, ${outcome}` : ""}`,
    outcomes: { fail: "Fehlschlag", "weak-hit": "Teilerfolg, mit Preis", success: "voller Erfolg" },
    stat: { cool: "Kühl", hard: "Hart", hot: "Heiß", sharp: "Scharf" },
    conflict: "Der Charakter hat sich inzwischen geändert und wird neu gezeigt.",
  },
};

const sheet = await connectSheet({ caps: ["refresh", "theme"] });
const text = TEXT[sheet.lang?.startsWith("de") ? "de" : "en"];
document.documentElement.lang = sheet.lang || "en";
const $ = (id) => /** @type {HTMLElement} */ (document.getElementById(id));
/** The character as last read: `{id, revision, name, data}`. */
let doc = null;
let busy = false;

/** @param {{tokens?: Record<string, string>}} theme */
function applyTheme(theme) {
  for (const [name, value] of Object.entries(theme?.tokens ?? {})) {
    if (name.startsWith("--table-")) document.documentElement.style.setProperty(name, String(value));
  }
}

/** @param {string} message */
function notice(message) {
  sheet.send("notice", { message });
}

async function load() {
  try {
    doc = await sheet.get(sheet.ref.id);
    render();
  } catch (error) {
    notice(error.message);
  }
}

function render() {
  const data = doc.data ?? {};
  const name = /** @type {HTMLInputElement} */ ($("name"));
  // A refresh while the player types keeps what they typed.
  if (document.activeElement !== name) name.value = doc.name;
  name.setAttribute("aria-label", text.name);
  document.title = doc.name;
  $("look").textContent = data.look ?? "";
  $("look").hidden = !data.look;
  $("stats-title").textContent = text.stats;
  $("harm-title").textContent = text.harm;
  $("stats").replaceChildren(...STATS.map((stat) => statButton(stat, Number(data.stats?.[stat] ?? 0))));
  const max = Number(data.harm?.max ?? 6);
  // The schema can't say that left is at most max: a GM's edit may leave it above, and the
  // clock then shows no harm instead of a negative count.
  const left = Math.min(Math.max(Number(data.harm?.left ?? max), 0), max);
  const marked = max - left;
  $("harm").setAttribute("aria-label", text.mark(marked, max));
  $("harm").replaceChildren(...Array.from({ length: max }, (_, index) => harmBox(index, marked, max)));
  $("sheet").setAttribute("aria-busy", "false");
}

/**
 * @param {string} stat
 * @param {number} value
 */
function statButton(stat, value) {
  const button = document.createElement("button");
  button.type = "button";
  const name = document.createElement("span");
  name.textContent = text.stat[stat];
  const number = document.createElement("span");
  number.className = "value";
  number.textContent = value > 0 ? `+${value}` : String(value);
  button.append(name, number);
  button.title = text.roll(text.stat[stat]);
  button.addEventListener("click", () => void roll(stat, value));
  return button;
}

/**
 * One segment of the harm clock: a click marks it and every one before it, a click on the last
 * marked one clears it.
 * @param {number} index
 * @param {number} marked
 * @param {number} max
 */
function harmBox(index, marked, max) {
  const box = document.createElement("button");
  box.type = "button";
  box.setAttribute("aria-pressed", String(index < marked));
  box.setAttribute("aria-label", text.mark(index + 1, max));
  box.disabled = busy;
  box.addEventListener("click", () => void markHarm(index + 1 === marked ? index : index + 1));
  return box;
}

/**
 * Rename the character: the document's own name, as the token picker lists it. A token placed
 * before keeps its own name.
 * An empty name or the same one changes nothing.
 * @param {string} wanted
 */
async function rename(wanted) {
  const name = wanted.trim().slice(0, 200);
  if (busy || !doc || !name || name === doc.name) {
    render();
    return;
  }
  busy = true;
  try {
    doc = await sheet.update(doc.id, doc.revision, [{ op: "replace", path: "/name", value: name }]);
  } catch (error) {
    if (error.code === "doc.conflict") notice(text.conflict);
    else notice(error.message);
    await load();
  } finally {
    busy = false;
    render();
  }
}

/** @param {number} marked */
async function markHarm(marked) {
  if (busy || !doc) return;
  const max = Number(doc.data?.harm?.max ?? 6);
  busy = true;
  try {
    doc = await sheet.update(doc.id, doc.revision, [{ op: "replace", path: "/data/harm/left", value: max - marked }]);
  } catch (error) {
    if (error.code === "doc.conflict") notice(text.conflict);
    else notice(error.message);
    await load();
  } finally {
    busy = false;
    render();
  }
}

/**
 * @param {string} stat
 * @param {number} value
 */
async function roll(stat, value) {
  // The sheet adds the stat itself: a socket roll's expression has numbers, not references.
  const spec = value === 0 ? "2d6" : `2d6${value > 0 ? "+" : "-"}${Math.abs(value)}`;
  const label = text.roll(text.stat[stat]);
  try {
    const { roll: rolled } = await sheet.roll(spec, { label });
    const outcome = (rolled.classes ?? []).map((name) => text.outcomes[name]).find(Boolean);
    $("result").textContent = text.result(label, rolled.total, outcome);
  } catch (error) {
    notice(error.message);
  }
}

$("name").addEventListener("change", (event) => void rename(/** @type {HTMLInputElement} */ (event.target).value));
applyTheme(sheet.theme);
sheet.on("theme", applyTheme);
sheet.on("refresh", () => void load());
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") sheet.send("key", { key: "Escape" });
});
await load();
