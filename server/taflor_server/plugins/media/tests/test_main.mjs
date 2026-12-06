// The bundled plugin media through @taflor/testkit (SPEC §7.7, D6, D21): the kinds `media:audio`
// and `media:video` with the manifest's half merged in, the audio kind's table parts
// (`attach`: the user's own volume, the inspector's track volume) and the offline rules.
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

await import("../../../tests/js/dom.mjs");
globalThis.window.requestAnimationFrame ??= () => 0;
globalThis.window.cancelAnimationFrame ??= () => {};
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { kindDef } = await import("../../../static/table/js/objects/registry.js");
const { Access } = await import("../../../static/table/js/access.js");
const { fakeStore, fakeTable } = await import("../../../tests/js/fakes.mjs");
const { audioMasterVolume } = await import("../AudioMasterVolume.js");
const { AUDIO_SIZE, DEFAULT_PLAYBACK, VIDEO_SIZE, playbackProblem } = await import("../offline.js");
const { AUDIO_KIND, VIDEO_KIND } = await import("../MediaObject.js");

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
const plugin = { ...manifest, bundled: true };

test("the manifest: a client plugin with code, its stylesheet and its two kinds", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "client");
  assert.deepEqual(manifest.styles, ["media.css"]);
  // The manifest declares the kinds by their short names.
  assert.deepEqual(Object.keys(manifest.contributes.objectKinds), ["audio", "video"]);
});

test("its kinds: media:audio and media:video, the manifest's box and layer, snapped, not carried", async () => {
  assert.deepEqual([AUDIO_KIND, VIDEO_KIND], ["media:audio", "media:video"]);
  const kinds = registries.registry("objectKinds");
  assert.equal(kinds.has(AUDIO_KIND) || kinds.has(VIDEO_KIND), false, "the core has no media any more");
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assertRegisteredAsDeclared(mounted.registry, plugin);
    assert.equal(kinds.has("audio") || kinds.has("video"), false, "a bare kind is the core's");
    for (const [id, min] of [[AUDIO_KIND, 64], [VIDEO_KIND, 16]]) {
      const kind = kindDef(id);
      assert.equal(kinds.owner(id), "media");
      const medium = { kind: id, data: {} };
      assert.deepEqual([kind.layer, kind.snaps({}), kind.carried, kind.minSize(medium)], ["objects", true, null, min], id);
      assert.equal(kind.Class.name, id === AUDIO_KIND ? "AudioObject" : "VideoObject");
    }
  } finally {
    await mounted.unmount();
  }
  assert.equal(kinds.has(AUDIO_KIND) || kinds.has(VIDEO_KIND), false);
});

test("an upload makes what the manifest declares, and object.create refuses them like the server", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    for (const [name, id, size] of [["audio", AUDIO_KIND, AUDIO_SIZE], ["video", VIDEO_KIND, VIDEO_SIZE]]) {
      const declared = manifest.contributes.objectKinds[name].defaults;
      const { upload, create } = kindDef(id).offline;
      assert.deepEqual([upload.width, upload.height], [declared.width, declared.height], id);
      assert.deepEqual([upload.width, upload.height], [size.width, size.height], id);
      const { updated_at: _stamp, ...playback } = upload.data.playback;
      assert.deepEqual(playback, declared.data.playback, id);
      assert.deepEqual(playback, { ...DEFAULT_PLAYBACK });
      assert.equal(create({}, { is_gm: true, dice_skin: "" }).refused.code, "kind.unavailable");
    }
  } finally {
    await mounted.unmount();
  }
});

test("the offline playback rules are the server's clean_playback", () => {
  for (const ok of [{}, { playing: true, loop: false, volume: 0, position: 0, updated_at: 5 }, { volume: 1, position: 1_000_000 }]) {
    assert.equal(playbackProblem(ok), null, JSON.stringify(ok));
  }
  for (const [bad, problem] of [
    [null, "playback must be an object"],
    [[], "playback must be an object"],
    [{ speed: 2 }, "unknown playback field speed"],
    [{ playing: 1 }, "playback playing must be a boolean"],
    [{ volume: "1" }, "playback volume must be a number"],
    [{ volume: true }, "playback volume must be a number"],
    [{ volume: 1.5 }, "playback volume is out of range"],
    [{ position: -1 }, "playback position is out of range"],
  ]) {
    assert.equal(playbackProblem(bad), problem, JSON.stringify(bad));
  }
});

test("attach: the user's own volume follows who they are, the GM's inspector gets the track volume", async () => {
  const saved = new Map([["table.audioMasterVolume.7", "0.25"], ["table.audioMasterVolume.8", "0.5"]]);
  const storage = globalThis.localStorage;
  globalThis.localStorage = /** @type {any} */ ({ getItem: (key) => saved.get(key) ?? null, setItem: (key, value) => saved.set(key, value) });
  const store = fakeStore({ me: { user_id: 7, is_gm: true } });
  store.access = new Access({ me: store.me });
  const table = fakeTable({ store });
  table._attachKinds();
  const owned = () => table.mounts.inspector.ids().filter((id) => table.mounts.inspector.owner(id) === "media");
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assert.equal(audioMasterVolume.volume, 0.25, "the saved volume of user 7");
    store.access.update({ me: { user_id: 8, is_gm: true } });
    assert.equal(audioMasterVolume.volume, 0.5, "a new state's user, before its objects are made");
    assert.deepEqual(owned(), ["media:audio"]);
    const part = table.mounts.inspector.get("media:audio");
    assert.equal(part.kind, AUDIO_KIND);
    const audio = Object.create(kindDef(AUDIO_KIND).Class.prototype);
    assert.equal(part.when([audio], { mayManage: true }), true);
    assert.equal(part.when([audio], { mayManage: false }), false, "the GM's alone");
    assert.equal(part.when([audio, audio], { mayManage: true }), false);
  } finally {
    await mounted.unmount();
    globalThis.localStorage = storage;
  }
  assert.deepEqual(owned(), [], "detached when the plugin stopped");
  table._detachKinds();
});
