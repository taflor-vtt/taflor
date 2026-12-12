// The PbtA example system's character sheet: a page in a sandboxed frame of the table, which
// talks to the table only through the sheet protocol (SPEC §7.14, taflor-sheet.js, a copy of
// @taflor/testkit's). It reads its character with doc.get and rolls 2d6 plus a stat with
// roll.request: the server rolls by the system's dice spec, and the tray shows the result to the
// table. It has two modes. In play a click on a stat rolls and a click on the harm clock marks
// harm. In edit mode the name, the look, the stats, the size of the harm clock and the notes are
// fields, and each change goes to the server with doc.update (the token's health follows there).
import { connectSheet } from "./taflor-sheet.js";

const STATS = ["cool", "hard", "hot", "sharp"];
const TEXT = {
  en: {
    name: "Name",
    look: "Look",
    stats: "Stats",
    harm: "Harm",
    harmMax: "Harm segments",
    notes: "Notes",
    edit: "Edit",
    done: "Done",
    roll: (stat) => `Act with ${stat}`,
    mark: (n, max) => `Harm ${n} of ${max}`,
    result: (label, total, outcome) => `${label}: ${total}${outcome ? `, ${outcome}` : ""}`,
    outcomes: { fail: "miss", "weak-hit": "weak hit, at a cost", success: "strong hit" },
    stat: { cool: "Cool", hard: "Hard", hot: "Hot", sharp: "Sharp" },
    conflict: "The character changed meanwhile. Shown again as it is now.",
  },
  de: {
    name: "Name",
    look: "Aussehen",
    stats: "Werte",
    harm: "Schaden",
    harmMax: "Felder der Schadensuhr",
    notes: "Notizen",
    edit: "Bearbeiten",
    done: "Fertig",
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
const field = (id) => /** @type {HTMLInputElement} */ (document.getElementById(id));
/** The character as last read: `{id, revision, access, name, data}`. */
let doc = null;
let busy = false;
/** Edit mode: this viewer's, never saved with the character. */
let editing = false;
/** The writes in the order they were made: each waits for the one before. */
let writes = Promise.resolve();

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

/** Whether this viewer may change the character: its owner and the GM have level 3. */
function mayWrite() {
  return !(Number(doc?.access) < 3);
}

async function load() {
  try {
    const first = doc === null;
    doc = await sheet.get(sheet.ref.id);
    // A character nobody has written to yet opens in edit mode, so its owner names it first. (A
    // sandboxed frame may not take the focus by itself, so the name field waits for a click.)
    if (first && doc.revision === 1 && mayWrite()) editing = true;
    render();
  } catch (error) {
    notice(error.message);
  }
}

function render() {
  const data = doc.data ?? {};
  if (!mayWrite()) editing = false;
  $("title").textContent = doc.name;
  document.title = doc.name;
  const mode = $("mode");
  mode.hidden = !mayWrite();
  mode.textContent = editing ? text.done : text.edit;
  mode.setAttribute("aria-pressed", String(editing));
  $("play").hidden = editing;
  $("edit").hidden = !editing;
  if (editing) renderEdit(data);
  else renderPlay(data);
  $("sheet").setAttribute("aria-busy", "false");
}

/** @param {Record<string, any>} data */
function renderPlay(data) {
  $("look").textContent = data.look ?? "";
  $("look").hidden = !data.look;
  $("notes").textContent = data.notes ?? "";
  $("notes").hidden = !data.notes;
  $("stats-title").textContent = text.stats;
  $("harm-title").textContent = text.harm;
  $("stats").replaceChildren(...STATS.map((stat) => statButton(stat, Number(data.stats?.[stat] ?? 0))));
  const max = Number(data.harm?.max ?? 6);
  const marked = max - harmLeft(data);
  $("harm").setAttribute("aria-label", text.mark(marked, max));
  $("harm").replaceChildren(...Array.from({ length: max }, (_, index) => harmBox(index, marked, max)));
}

/**
 * The fields show the character as it is, except the one the viewer is typing in: a refresh
 * meanwhile keeps what they typed.
 * @param {Record<string, any>} data
 */
function renderEdit(data) {
  $("name-label").textContent = text.name;
  $("look-label").textContent = text.look;
  $("stats-legend").textContent = text.stats;
  $("harm-max-label").textContent = text.harmMax;
  $("notes-label").textContent = text.notes;
  const show = (id, value) => {
    if (document.activeElement !== field(id)) field(id).value = String(value);
  };
  show("name", doc.name);
  show("look-input", data.look ?? "");
  for (const stat of STATS) show(`stat-${stat}`, Number(data.stats?.[stat] ?? 0));
  show("harm-max", Number(data.harm?.max ?? 6));
  show("notes-input", data.notes ?? "");
}

/**
 * Harm left, between 0 and max. The schema can't say that left is at most max: a GM's edit may
 * leave it above, and the clock then shows no harm instead of a negative count.
 * @param {Record<string, any>} data
 */
function harmLeft(data) {
  const max = Number(data.harm?.max ?? 6);
  return Math.min(Math.max(Number(data.harm?.left ?? max), 0), max);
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
  box.disabled = busy || !mayWrite();
  box.addEventListener("click", () => void markHarm(index + 1 === marked ? index : index + 1));
  return box;
}

/** The edit form's number fields for the stats, made once: a render only sets their values. */
function statInputs() {
  return STATS.map((stat) => {
    const label = document.createElement("label");
    label.className = "stat-input";
    const name = document.createElement("span");
    name.textContent = text.stat[stat];
    const input = document.createElement("input");
    input.id = `stat-${stat}`;
    input.type = "number";
    input.min = "-3";
    input.max = "3";
    input.step = "1";
    input.addEventListener("change", () => void setStat(stat, input.value));
    label.append(name, input);
    return label;
  });
}

/**
 * Send a change to the server. `patchFor` makes the patch from the character as it is when the
 * write before has come back, and an empty patch sends nothing.
 * @param {(doc: Record<string, any>) => Record<string, unknown>[]} patchFor
 */
function write(patchFor) {
  writes = writes.then(async () => {
    const patch = doc ? patchFor(doc) : [];
    if (!patch.length) {
      render();
      return;
    }
    busy = true;
    try {
      doc = await sheet.update(doc.id, doc.revision, patch);
    } catch (error) {
      if (error.code === "doc.conflict") notice(text.conflict);
      else notice(error.message);
      await load();
    } finally {
      busy = false;
      render();
    }
  });
  return writes;
}

/**
 * Rename the character: the document's own name, as the token picker and the table's list of
 * characters show it. A token placed before keeps its own name. An empty name or the same one
 * changes nothing.
 * @param {string} wanted
 */
function rename(wanted) {
  const name = wanted.trim().slice(0, 200);
  return write((current) => (name && name !== current.name ? [{ op: "replace", path: "/name", value: name }] : []));
}

/**
 * @param {string} stat
 * @param {string} wanted
 */
function setStat(stat, wanted) {
  const value = Number(wanted);
  return write((current) =>
    wanted.trim() !== "" && Number.isInteger(value) && value >= -3 && value <= 3 && value !== current.data?.stats?.[stat]
      ? [{ op: "replace", path: `/data/stats/${stat}`, value }]
      : [],
  );
}

/**
 * A new size of the harm clock keeps the harm marked, as far as it fits.
 * @param {string} wanted
 */
function setHarmMax(wanted) {
  const max = Number(wanted);
  return write((current) => {
    const data = current.data ?? {};
    const old = Number(data.harm?.max ?? 6);
    if (wanted.trim() === "" || !Number.isInteger(max) || max < 1 || max > 12 || max === old) return [];
    const marked = old - harmLeft(data);
    return [{ op: "replace", path: "/data/harm", value: { left: Math.max(max - marked, 0), max } }];
  });
}

/**
 * Look and notes: an empty field removes the key.
 * @param {"look" | "notes"} key
 * @param {string} wanted
 * @param {number} limit
 */
function setText(key, wanted, limit) {
  const value = wanted.trim().slice(0, limit);
  return write((current) => {
    const had = current.data?.[key];
    if (value === (had ?? "")) return [];
    return value ? [{ op: "add", path: `/data/${key}`, value }] : [{ op: "remove", path: `/data/${key}` }];
  });
}

/** @param {number} marked */
function markHarm(marked) {
  if (busy || !doc) return;
  return write((current) => [{ op: "replace", path: "/data/harm/left", value: Number(current.data?.harm?.max ?? 6) - marked }]);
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

$("stat-inputs").replaceChildren(...statInputs());
$("mode").addEventListener("click", () => {
  editing = !editing;
  render();
});
$("edit").addEventListener("submit", (event) => event.preventDefault());
$("name").addEventListener("change", () => void rename(field("name").value));
$("look-input").addEventListener("change", () => void setText("look", field("look-input").value, 300));
$("harm-max").addEventListener("change", () => void setHarmMax(field("harm-max").value));
$("notes-input").addEventListener("change", () => void setText("notes", field("notes-input").value, 4000));
applyTheme(sheet.theme);
sheet.on("theme", applyTheme);
sheet.on("refresh", () => void load());
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") sheet.send("key", { key: "Escape" });
});
await load();
