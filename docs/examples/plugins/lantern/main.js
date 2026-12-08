// The example plugin of the plugin authoring guide (docs/extending/plugins.md): a table effect,
// a context menu entry and a tool with a key. Its test is
// server/taflor_server/tests/js/test_docs_examples.mjs.
import { effects } from "@taflor/api";

/** @type {import("@taflor/api").EffectDef} */
const glow = {
  label: "effect.glow",
  // One of the core's effect groups (effect-weather, -nature, -water, -sky, -magic, -tech).
  group: "effect-magic",
  fps: 30,
  // The plugin's own Performance switch (manifest `performance`); the core stills the effect
  // when it is off or effects are reduced.
  perfKey: "glow",
  create() {
    let motes = [];
    return {
      resize(view) {
        const random = effects.seeded(7);
        motes = Array.from({ length: effects.particleCount(40, view) }, () => ({
          x: random() * view.width,
          y: random() * view.height,
          phase: random() * Math.PI * 2,
        }));
      },
      frame(ctx, time) {
        for (const mote of motes) {
          ctx.globalAlpha = 0.4 + 0.4 * Math.sin(time * 2 + mote.phase);
          ctx.fillStyle = "#ffd27a";
          ctx.fillRect(mote.x, mote.y, 3, 3);
        }
        ctx.globalAlpha = 1;
      },
      still(ctx) {
        ctx.fillStyle = "#ffd27a";
        for (const mote of motes) ctx.fillRect(mote.x, mote.y, 3, 3);
      },
    };
  },
};

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    const t = ctx.plugin.t;
    // Stored as `lantern:glow`; the short name is declared in `contributes.tableEffects`.
    ctx.registry.tableEffects.register("glow", glow);

    // An entry of the empty table's context menu, in the default group `plugin`.
    ctx.ui.contextMenu.contribute("table", (_target, _selection, at) => [
      { label: t("menu.here"), action: () => ctx.ui.notify(t("lit", { x: Math.round(at.x), y: Math.round(at.y) })) },
    ]);

    // A tool: with `activate` and a `label` it gets a HUD button in the "tools" group, and
    // presses reach it only while it is the active tool. The key `n` switches it. A key the core
    // or a bundled plugin already takes would leave the tool out (the core pans with a d w s and
    // h j k l, the ruler takes m, the dice r and the digits).
    ctx.tools.register({
      id: "lantern",
      slot: "draw",
      label: t("tool"),
      icon: "star",
      activate() {},
      deactivate() {},
      pointerDown(_event, at) {
        ctx.ui.notify(t("lit", { x: Math.round(at.x), y: Math.round(at.y) }));
        return true;
      },
      keys: [{ key: "n", run: () => ctx.tools.activate("lantern") }],
      escape: () => (ctx.tools.isActive("lantern") ? (ctx.tools.deactivate("lantern"), true) : false),
      readOnlyCancel: true,
    });
  },
};
