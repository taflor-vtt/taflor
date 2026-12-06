// @ts-check
/**
 * Bundled base plugin `dice-effects` (SPEC §7.16 row 3): the effects the core plays for the
 * events of a roll (`DiceEffects.js`), and their groups for the effect pickers. The ids are
 * `dice-effects:<name>`, the groups' too (`dice-effects:dice-light`). The events and their
 * colours stay the core's (D13). The seafaring effects are sea-pack's.
 */
import { EFFECTS, GROUPS } from "./effects.js";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    // Group by group, so the pickers list each group's effects in its order.
    GROUPS.forEach(([group, names], order) => {
      ctx.registry.groups.register(`dice-${group}`, { label: `dice.effectGroup.${group}`, order });
      for (const name of names) {
        ctx.registry.diceEffects.register(name, { label: `dice.effect.${name}`, group: `dice-effects:dice-${group}`, play: EFFECTS[name] });
      }
    });
  },
};
