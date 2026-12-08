// The client plugin of the tutorial "Your first server extension"
// (docs/extending/first-server-extension.md): it draws the clocks and offers the game master
// menu entries for them. The server extension clocks_table creates and changes the clocks, since
// a plugin can't write objects in plugin API 1.0. Its tests are in tests/test_clocks.mjs.
import { TableObject } from "@taflor/api";

const SVG = "http://www.w3.org/2000/svg";

/** A point on the circle of radius 1 around 0, 0, at `turn` (0 to 1) clockwise from the top. */
function point(turn) {
  const angle = turn * 2 * Math.PI;
  return `${Math.sin(angle).toFixed(4)} ${(-Math.cos(angle)).toFixed(4)}`;
}

/** The SVG path of segment `index` of a clock with `count` segments. */
export function segmentPath(index, count) {
  return `M0 0 L${point(index / count)} A1 1 0 0 1 ${point((index + 1) / count)} Z`;
}

/** A clock on the table: a circle of segments, the first `filled` of them red. */
class Clock extends TableObject {
  renderContent() {
    const { segments = 4, filled = 0 } = this.data.data;
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", "-1.1 -1.1 2.2 2.2");
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", "100%");
    for (let index = 0; index < segments; index++) {
      const segment = document.createElementNS(SVG, "path");
      segment.setAttribute("d", segmentPath(index, segments));
      segment.setAttribute("fill", index < filled ? "#b3261e" : "#f4efe6");
      segment.setAttribute("stroke", "#2b2b2b");
      segment.setAttribute("stroke-width", "0.05");
      svg.append(segment);
    }
    this.content.replaceChildren(svg);
  }
}

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    const t = ctx.plugin.t;

    // Sends a command to the server extension. The server checks it and changes the clock, and
    // the change reaches every table as any other change does. A refusal becomes a notice.
    const send = (name, payload) =>
      ctx.messages.send(name, payload).catch((error) => {
        const known = { "x.clocks.full": "error.full", "x.clocks.empty": "error.empty" }[error.code];
        ctx.ui.notify(known ? t(known) : t("error.other", { reason: error.message }), "error");
      });

    ctx.registry.objectKinds.register("clock", {
      Class: Clock,
      label: "kind.clock",
      // The clock's own entries in its context menu, for the game master only.
      menu: (clock) =>
        ctx.me.isGm
          ? [
              { label: t("menu.fill"), action: () => send("tick", { id: clock.id, by: 1 }) },
              { label: t("menu.clear"), action: () => send("tick", { id: clock.id, by: -1 }) },
            ]
          : [],
    });

    // The empty table's context menu: a new clock where the game master clicked.
    ctx.ui.contextMenu.contribute("table", (_target, _selection, at) =>
      ctx.me.isGm
        ? [4, 6, 8].map((segments) => ({
            label: t("menu.add", { segments }),
            action: () => send("add", { x: Math.round(at.x), y: Math.round(at.y), segments }),
          }))
        : [],
    );
  },
};
