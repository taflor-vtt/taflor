// @ts-check
import { kinds } from "@taflor/api";

import { audioMasterVolume } from "./AudioMasterVolume.js";
import { t } from "./labels.js";
import { MediaObject } from "./MediaObject.js";

/** A compact player card; the `<audio>` element itself is invisible. */
export class AudioObject extends MediaObject {
  createMedia() {
    return document.createElement("audio");
  }

  /**
   * @param {HTMLMediaElement} media
   * @param {HTMLElement} controls
   */
  layout(media, controls) {
    this.content.classList.add("table-audio");
    const header = document.createElement("div");
    header.className = "table-audio__header";
    const symbol = document.createElement("span");
    symbol.className = "table-audio__icon";
    symbol.append(kinds.icon("music"));
    this.titleElement = document.createElement("span");
    this.titleElement.className = "table-audio__title";
    header.append(symbol, this.titleElement);
    this.content.append(media, header, controls);
    // `_build` made the controls and the sync before it called this.
    const { volume: slider } = /** @type {import("./MediaControls.js").MediaControls} */ (this.controls);
    const sync = /** @type {import("./PlaybackSync.js").PlaybackSync} */ (this.sync);
    slider.setAttribute("aria-label", t("media.masterVolume"));
    slider.title = t("media.masterVolume");
    this.unsubscribeMaster = audioMasterVolume.subscribe((volume) => {
      sync.setLocalVolume(volume);
      this._updateControls();
    });
  }

  /** The MP3 slider changes only this user's master, for every MP3 on this page.
   * @param {number} volume
   * @param {boolean} final  the slider was released
   */
  _changeVolume(volume, final) {
    audioMasterVolume.set(volume, final);
  }

  /** @param {number} volume
   *  @param {boolean} final
   */
  setSharedVolume(volume, final) {
    if (!this.viewer.mayManage) return;
    const media = /** @type {HTMLMediaElement} */ (this.media);
    media.volume = Math.min(1, volume * /** @type {import("./PlaybackSync.js").PlaybackSync} */ (this.sync).localVolume);
    if (final) this._share({ volume });
  }

  /** @param {boolean} [fade] */
  destroy(fade = false) {
    this.unsubscribeMaster?.();
    super.destroy(fade);
  }

  renderContent() {
    super.renderContent();
    if (this.titleElement) this.titleElement.textContent = this.data.name || t("media.untitled");
  }
}
