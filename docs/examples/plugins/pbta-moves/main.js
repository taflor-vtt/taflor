// The example of the systems guide (docs/extending/systems.md): the two dice providers. The server
// rolls; this plugin only reads the result it gets, in frozen copies. Its test is
// server/taflor_server/tests/js/test_docs_examples.mjs.

/** The data a server-side dice system put into `RollResult.ext`, under its id. */
const own = (roll) => roll.ext?.pbta ?? {};

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    const t = ctx.plugin.t;
    // One line under the total, plain text, asked when the roll is shown (the reader's language).
    ctx.hooks.provide("dice.summary", (roll) => {
      if (typeof roll.total !== "number") return null;
      const move = own(roll).move ? `${own(roll).move}: ` : "";
      if (roll.total >= 10) return move + t("hit.strong");
      if (roll.total >= 7) return move + t("hit.weak");
      return move + t("miss");
    });
    // The chips of single dice: a six marks as "success", a one as "fail".
    ctx.hooks.provide("dice.classify", (die) => (die.value === die.sides ? ["success"] : die.value === 1 ? ["fail"] : []));
  },
};
