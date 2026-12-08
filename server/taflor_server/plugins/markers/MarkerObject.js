// @ts-check
import { kinds, TableObject } from "@taflor/api";

/** The kind's short name, which the plugin registers, and its id on the wire and in storage. */
export const MARKER_NAME = "marker";
export const MARKER_KIND = "markers:marker";

/**
 * A server-owned marker in its creator's colour. A position marker is a symbol of fixed size;
 * an effect covers an area: its content fills the object's box and shows `effectArt`. The art
 * changes only when its style does; the colour reaches it as `--marker-color`.
 */
export class MarkerObject extends TableObject {
  /**
   * What a marker without a name of its own is called (the inspector's title): its style.
   * @param {{data?: Record<string, any>}} object
   */
  static fallbackName(object) {
    const style = object.data?.style;
    return typeof style === "string" && style ? kinds.markers.styleLabel(style) : "";
  }

  get group() {
    return this.data.data?.group === "effect" ? "effect" : "position";
  }

  renderContent() {
    const data = this.data.data || {};
    // An unknown style shows the first of its group (R-2), and nothing is written back.
    const { group, style } = kinds.markers.resolve(data.group, data.style);
    const color = kinds.markers.objectColor(this.data);
    // A colour change only sets `--marker-color`: art tints itself through it, also an effect's.
    const key = `${group}:${style}`;
    this.content.classList.add("table-marker");
    this.content.dataset.group = group;
    this.content.dataset.style = style;
    this.content.style.setProperty("--marker-color", color);
    if (this.renderedStyle !== key) {
      this.content.replaceChildren(kinds.markers.art(group, style));
      /** The style the content shows, as `group:style`. @type {string | undefined} */
      this.renderedStyle = key;
    }
  }
}
