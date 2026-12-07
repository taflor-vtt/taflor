// The stand-in host's token overlays (testing/standin, a test fixture): a character's civic stars
// and status effects, the data the stand-in mirrors onto its tokens (`civic`, `status_effects`) and
// the GM hides from players (`hide_civic`, `hide_status`). Until 0.9.0 the core drew both itself.
// Now a host draws them in its own plugin, as this one does, so the client tests of the data-key
// policies keep a client. It isn't shipped: the wheel and the sdist leave the stand-in out.
//
// - `status`: up to four small discs down the right edge, a fifth place counting the rest.
// - `civic`: a pill of five stars above the head, as many lit as the character has.
//
// Players never write either key (the server does), but the overlays build with DOM methods only,
// as every overlay should.

/** Status effect discs shown at most; with more, the last place counts the rest ("+3"). */
export const MAX_STATUS_BADGES = 4;
export const CIVIC_STARS = 5;

/** Colours a status effect may have. */
export const STATUS_COLORS = ["white", "info", "success", "primary", "secondary", "warning", "danger"];
const STATUS_ICON = /^(fas|far|fab) fa-[a-z0-9-]+$/;
const SVG = "http://www.w3.org/2000/svg";
const STAR = "M10 1.6l2.5 5.4 5.9.7-4.4 4 1.2 5.8L10 14.6 4.8 17.5 6 11.7 1.6 7.7l5.9-.7z";

/**
 * A character's civic score: 0 to 100, with 0 (unrated) to 5 stars. Null for every other token.
 * @param {Record<string, any>} data
 * @returns {{score: number, stars: number} | null}
 */
export function readCivic(data) {
  const raw = data && data.civic;
  if (!raw || typeof raw !== "object") return null;
  const score = Number(raw.score);
  const stars = Number(raw.stars);
  if (!Number.isInteger(score) || !Number.isInteger(stars)) return null;
  return { score: Math.min(100, Math.max(0, score)), stars: Math.min(CIVIC_STARS, Math.max(0, stars)) };
}

/**
 * A character's status effects, checked, with the name in the page's language; [] for none.
 * @param {Record<string, any>} data
 * @returns {{name: string, icon: string, color: string, value: number}[]}
 */
export function readStatusEffects(data) {
  const raw = data && data.status_effects;
  if (!Array.isArray(raw)) return [];
  const lang = (document.documentElement.lang || "en").slice(0, 2);
  return raw
    .filter((effect) => effect && typeof effect === "object" && STATUS_ICON.test(effect.icon))
    .map((effect) => {
      const names = effect.name && typeof effect.name === "object" ? effect.name : {};
      const name = names[lang] || names.en || Object.values(names).find((n) => typeof n === "string" && n) || "";
      return {
        name: String(name),
        icon: effect.icon,
        color: STATUS_COLORS.includes(effect.color) ? effect.color : "white",
        value: Math.max(1, Math.min(99, Math.trunc(Number(effect.value)) || 1)),
      };
    });
}

/**
 * The two overlay defs, with `t` the plugin's labels. Status first: the GM's switches list status
 * effects before civic stars.
 * @param {(key: string, vars?: Record<string, unknown>) => string} t
 */
export function overlays(t) {
  return {
    status: {
      label: "status.label",
      slot: "right",
      key: "status_effects",
      hiddenBy: "hide_status",
      when: (token) => readStatusEffects(token.data).length > 0,
      render: (token, element) => renderStatus(readStatusEffects(token.data), element, t),
    },
    civic: {
      label: "civic.label",
      slot: "above",
      key: "civic",
      hiddenBy: "hide_civic",
      when: (token) => readCivic(token.data) !== null,
      render: (token, element) => renderCivic(/** @type {{score: number, stars: number}} */ (readCivic(token.data)), element, t),
    },
  };
}

/** The civic stars, built once and kept: a change only toggles which stars are lit. */
function renderCivic(civic, element, t) {
  if (!element.classList.contains("standin-civic")) {
    element.classList.add("standin-civic");
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", `0 0 ${CIVIC_STARS * 20} 20`);
    svg.setAttribute("aria-hidden", "true");
    for (let index = 0; index < CIVIC_STARS; index++) {
      const path = document.createElementNS(SVG, "path");
      path.setAttribute("transform", `translate(${index * 20} 0)`);
      path.setAttribute("d", STAR);
      svg.append(path);
    }
    element.append(svg);
  }
  element.classList.toggle("is-unrated", civic.stars === 0);
  element.title = civic.stars ? t("civic.title", { score: civic.score, stars: civic.stars }) : t("civic.unrated");
  element.querySelectorAll("path").forEach((path, index) => {
    path.classList.toggle("is-lit", index < civic.stars);
  });
}

/** The status discs: the effect's icon in its colour, how often it stacks in the corner. */
function renderStatus(effects, element, t) {
  element.classList.add("standin-status");
  const key = JSON.stringify(effects);
  if (element.dataset.key === key) return;
  element.dataset.key = key;
  const shown = effects.length > MAX_STATUS_BADGES ? effects.slice(0, MAX_STATUS_BADGES - 1) : effects;
  element.replaceChildren(
    ...shown.map((effect) => {
      const badge = document.createElement("span");
      badge.className = "standin-status__badge";
      badge.dataset.color = effect.color;
      const icon = document.createElement("i");
      icon.className = effect.icon;
      icon.setAttribute("aria-hidden", "true");
      badge.append(icon);
      if (effect.value > 1) {
        const count = document.createElement("span");
        count.className = "standin-status__count";
        count.textContent = String(effect.value);
        badge.append(count);
      }
      const label = effect.value > 1 ? `${effect.name}: ${effect.value}` : effect.name;
      badge.title = label;
      badge.setAttribute("role", "img");
      badge.setAttribute("aria-label", label);
      return badge;
    }),
  );
  const rest = effects.length - shown.length;
  if (rest > 0) {
    const more = document.createElement("span");
    more.className = "standin-status__badge standin-status__more";
    more.textContent = `+${rest}`;
    more.title = effects.slice(shown.length).map((effect) => effect.name).join(", ");
    more.setAttribute("role", "img");
    more.setAttribute("aria-label", t("status.more", { count: rest }));
    element.append(more);
  }
}

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    for (const [name, def] of Object.entries(overlays(ctx.plugin.t))) {
      ctx.registry.tokenOverlays.register(name, def);
    }
  },
};
