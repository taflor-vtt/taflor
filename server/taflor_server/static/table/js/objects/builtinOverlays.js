// @ts-check
import { t } from "../i18n.js";
import { CORE_OWNER } from "../plugins/registry.js";
import { CIVIC_STARS, readCivic, readStatusEffects } from "./token.js";
import { TOKEN_OVERLAYS } from "./tokenOverlays.js";

/**
 * The core's own token overlays (`tokenOverlays`, since 0.8.0): PhaseSix's civic stars and status
 * effects, drawn by the core until PhaseSix draws them in its plugin. A plugin's overlay with the
 * key `civic` or `status_effects` takes the place of the one here. These go in the release after
 * PhaseSix's port is live (Phase D).
 *
 * - `civic`: a character's civic score above its head, a pill of five stars, as many lit as it has
 *   (all unlit when it is unrated), the same for everyone at the table.
 * - `status`: a character's status effects down its right edge as small discs, at most four, a
 *   fifth place counting the rest.
 *
 * The GM may hide either from players (`hide_civic`, `hide_status`): players then don't get them
 * at all, the GM sees them dimmed in a dashed outline.
 */

/** Status effect badges shown at most; with more, the last place counts the rest ("+3"). */
export const MAX_STATUS_BADGES = 4;

const STAR = "M10 1.6l2.5 5.4 5.9.7-4.4 4 1.2 5.8L10 14.6 4.8 17.5 6 11.7 1.6 7.7l5.9-.7z";

// Status first: the GM's switches list status effects before civic stars, as before.
TOKEN_OVERLAYS.register(
  "status",
  {
    label: "tokens.statusEffects",
    slot: "right",
    key: "status_effects",
    hiddenBy: "hide_status",
    when: (token) => readStatusEffects(token.data).length > 0,
    render: (token, element) => renderStatus(readStatusEffects(token.data), element),
  },
  CORE_OWNER,
);

TOKEN_OVERLAYS.register(
  "civic",
  {
    label: "tokens.civicStars",
    slot: "above",
    key: "civic",
    hiddenBy: "hide_civic",
    when: (token) => readCivic(token.data) !== null,
    render: (token, element) => renderCivic(/** @type {{score: number, stars: number}} */ (readCivic(token.data)), element),
  },
  CORE_OWNER,
);

/**
 * The civic stars, built once and kept: a change only toggles which stars are lit. Static,
 * nothing animates.
 * @param {{score: number, stars: number}} civic
 * @param {HTMLElement} element
 */
function renderCivic(civic, element) {
  if (!element.classList.contains("table-token__civic")) {
    element.classList.add("table-token__civic");
    element.innerHTML =
      `<svg viewBox="0 0 ${CIVIC_STARS * 20} 20" aria-hidden="true">` +
      Array.from({ length: CIVIC_STARS }, (_, i) => `<path transform="translate(${i * 20} 0)" d="${STAR}"/>`).join("") +
      "</svg>";
  }
  element.classList.toggle("is-unrated", civic.stars === 0);
  element.title = civic.stars ? t("tokens.civic", { score: civic.score, stars: civic.stars }) : t("tokens.civicUnrated");
  element.querySelectorAll("path").forEach((path, index) => {
    path.classList.toggle("is-lit", index < civic.stars);
  });
}

/**
 * The status effect badges: the effect's icon in its colour on a dark disc, how often it stacks
 * in the corner. Rebuilt only when the effects change; static.
 * @param {import("./token.js").StatusEffect[]} effects
 * @param {HTMLElement} element
 */
function renderStatus(effects, element) {
  element.classList.add("table-token__status");
  const key = JSON.stringify(effects);
  if (element.dataset.key === key) return;
  element.dataset.key = key;
  const shown = effects.length > MAX_STATUS_BADGES ? effects.slice(0, MAX_STATUS_BADGES - 1) : effects;
  element.replaceChildren(
    ...shown.map((effect) => {
      const badge = document.createElement("span");
      badge.className = "table-token__status-badge";
      badge.dataset.color = effect.color;
      const icon = document.createElement("i");
      icon.className = effect.icon;
      icon.setAttribute("aria-hidden", "true");
      badge.append(icon);
      if (effect.value > 1) {
        const count = document.createElement("span");
        count.className = "table-token__status-count";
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
    more.className = "table-token__status-badge table-token__status-more";
    more.textContent = `+${rest}`;
    more.title = effects.slice(shown.length).map((effect) => effect.name).join(", ");
    more.setAttribute("role", "img");
    more.setAttribute("aria-label", t("tokens.statusMore", { count: rest }));
    element.append(more);
  }
}
