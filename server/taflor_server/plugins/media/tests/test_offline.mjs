// Audio and video on a page without a server (OfflineSync) by the media plugin's rules: an upload
// makes them as the manifest declares, playback is checked and stamped like the server's
// clean_playback, and without the plugin a media file is refused like any unknown file.
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { mountPlugin, readManifest } from "../../../../../testkit/index.js";

const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { OfflineSync } = await import("../../../static/table/js/OfflineSync.js");
const { AUDIO_KIND, VIDEO_KIND } = await import("../MediaObject.js");

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);

/** What the sync sends while `send` runs, once its replies (a timer each) have arrived. */
async function answers(sync, send) {
  const messages = [];
  const listener = (message) => messages.push(message);
  sync.on("message", listener);
  await send();
  await new Promise((resolve) => setTimeout(resolve, 5));
  sync.off?.("message", listener);
  return messages;
}

const file = (type) => new File(["x"], "drone.ogg", { type });

test("an upload makes the kind the manifest declares; playback is checked and stamped", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    const sync = new OfflineSync({ table: { id: 1 }, objects: [] });
    await answers(sync, () => sync.connect());
    for (const [type, name, kind] of [["audio/ogg", "audio", AUDIO_KIND], ["video/webm", "video", VIDEO_KIND]]) {
      const { object } = await sync.upload(file(type), 500, 300);
      const declared = manifest.contributes.objectKinds[name].defaults;
      assert.equal(object.kind, kind);
      assert.deepEqual([object.width, object.height], [declared.width, declared.height]);
      assert.deepEqual([object.x + object.width / 2, object.y + object.height / 2], [500, 300], "centred");
      assert.deepEqual(object.data.playback, { ...declared.data.playback, updated_at: 0 });
    }
    // The uploads' own replies first.
    await answers(sync, () => {});
    const audio = [...sync.objects.values()].find((object) => object.kind === AUDIO_KIND);
    const before = Date.now();
    const [changed] = await answers(sync, () => sync.update(audio.id, { data: { playback: { playing: true, loop: false, volume: 0.5, position: 3, updated_at: 1 } } }));
    assert.equal(changed.type, "object.upserted");
    assert.ok(changed.object.data.playback.updated_at >= before, "stamped on the page's clock");
    assert.equal(changed.object.data.playback.volume, 0.5);
    const [refused] = await answers(sync, () => sync.update(audio.id, { data: { playback: { volume: 2 } } }));
    assert.deepEqual([refused.type, refused.code, refused.message], ["error", "payload.invalid", "playback volume is out of range"]);
    assert.equal(sync.objects.get(audio.id).data.playback.volume, 0.5, "unchanged");
    const [created] = await answers(sync, () => sync.create(AUDIO_KIND, { x: 0, y: 0 }));
    assert.deepEqual([created.type, created.code], ["error", "kind.unavailable"], "from uploads alone, like the server");
  } finally {
    await mounted.unmount();
  }
});

test("without the plugin a media file is refused like any file the table cannot show", async () => {
  const sync = new OfflineSync({ table: { id: 1 }, objects: [] });
  await answers(sync, () => sync.connect());
  await assert.rejects(sync.upload(file("audio/ogg"), 0, 0), /audio\/ogg/);
});
