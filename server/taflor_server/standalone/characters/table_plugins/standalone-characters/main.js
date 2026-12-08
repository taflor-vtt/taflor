// The client half of the standalone characters app (taflor_server.standalone.characters): two token
// overlays, shipped as a host plugin through TABLE_HOST_PLUGIN_DIRS (docs/integrating/host-plugins.md).
// They show the two ways a token gets what it draws:
// - `condition` reads a data key. The host's DataKeyPolicy keeps it from players while the GM's
//   switch `hide_condition` is on, and the GM sees it dimmed then.
// - `npc` reads the host's `meta` (`extend_object`), which the server builds per role and sends
//   only to the GM.
// Players write `condition` on their own tokens, so both overlays build their content with
// textContent only.

/** A token's condition, or "" when it has none. */
export function conditionOf(token) {
  const condition = token?.data?.condition;
  return typeof condition === "string" ? condition.trim() : "";
}

/** Whether the host marked the token as an NPC, which it does for the GM only. */
export function isNpc(token) {
  return token?.meta?.standalone?.npc === true;
}

/**
 * The overlay defs, with `t` the plugin's labels for what they draw. The registry's `label` is a
 * key of the plugin's own labels (i18n/), the overlay's name inside "Players see <label>", which
 * the core reads in the plugin's labels.
 * @param {(key: string, vars?: Record<string, unknown>) => string} t
 */
export function overlays(t) {
  return {
    condition: {
      label: "condition.label",
      slot: "right",
      key: "condition",
      hiddenBy: "hide_condition",
      when: (token) => conditionOf(token) !== "",
      render(token, element) {
        const condition = conditionOf(token);
        element.textContent = condition;
        element.title = t("condition.title", { condition });
      },
    },
    npc: {
      label: "npc.label",
      slot: "above",
      when: isNpc,
      render(_token, element) {
        element.textContent = t("npc.mark");
        element.title = t("npc.title");
      },
    },
  };
}

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    for (const [name, def] of Object.entries(overlays(ctx.plugin.t))) {
      ctx.registry.tokenOverlays.register(name, def);
    }
  },
};
