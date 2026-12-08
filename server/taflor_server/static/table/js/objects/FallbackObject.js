// @ts-check
import { t } from "../i18n.js";
import { TableObject } from "./TableObject.js";

/**
 * Placeholder for kinds this client cannot display (yet), and for objects the server marks
 * `unfit` (their plugin kind refused their data, §7.7): shows kind and name.
 */
export class FallbackObject extends TableObject {
  renderContent() {
    this.content.classList.add("table-fallback");
    this.content.title = this.data.unfit ? t("object.unfit") : "";
    this.content.replaceChildren();
    const kind = document.createElement("span");
    kind.className = "table-fallback__kind";
    kind.textContent = this.data.kind;
    this.content.append(kind);
    if (this.data.name) {
      const name = document.createElement("span");
      name.className = "table-fallback__name";
      name.textContent = this.data.name;
      this.content.append(name);
    }
  }
}
