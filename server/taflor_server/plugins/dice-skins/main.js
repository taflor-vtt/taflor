// @ts-check
/**
 * Bundled base plugin `dice-skins` (SPEC §7.16 row 3): the dice skins, which the core draws on
 * the dice of the tray and the table (`diceSkins.js`, `diceModels.js`), and their families as
 * groups of the skin pickers. The ids are `dice-skins:<name>`, the groups' too
 * (`dice-skins:dice-gem`). The seafaring skins are sea-pack's.
 */
import { FAMILIES, SKINS } from "./skins.js";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    FAMILIES.forEach((family, order) => ctx.registry.groups.register(`dice-${family}`, { label: `dice.family.${family}`, order }));
    for (const [name, def] of Object.entries(SKINS)) ctx.registry.diceSkins.register(name, { label: `dice.skin.${name}`, ...def });
  },
};
