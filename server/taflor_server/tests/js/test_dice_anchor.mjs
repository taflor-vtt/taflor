// Where the dice of a `dice.rolled` land (DiceTray._token): the token the roll names, the token of
// its actor's source, and for a pet without a token its owner's character token (v2 `actor`).
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ addEventListener() {}, removeEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) });
const { DiceTray } = await import("../../static/table/js/DiceTray.js");

const ref = (kind, id) => ({ provider: "test", kind, id: String(id) });
const token = (id, kind, sourceId, owner = null) => ({
  id,
  data: {
    id,
    kind: "token",
    source: ref(kind, sourceId),
    owner: owner === null ? null : { user_ids: [owner], frame_user_id: owner },
  },
});
/** `_token` of a tray whose table holds `objects`. */
const anchor = (objects, payload) =>
  DiceTray.prototype._token.call({ store: { all: () => objects, get: (id) => objects.find((o) => o.id === id) } }, payload);

const zora = token("zora", "character", 1, 5);
const ash = token("ash", "pet", 9, 5);
const ghoul = token("ghoul", "foe", 3);

test("a roll lands on the token it names, else on its actor's token", () => {
  const all = [zora, ash, ghoul];
  assert.equal(anchor(all, { token_id: "ghoul", actor: ref("character", 1) }), ghoul);
  assert.equal(anchor(all, { foe_token_id: "ghoul", actor: null }), ghoul);
  assert.equal(anchor(all, { actor: ref("character", 1), by_user_id: 5 }), zora);
  assert.equal(anchor(all, { actor: ref("pet", 9), by_user_id: 5 }), ash);
  assert.equal(anchor(all, { actor: null, by_user_id: 5 }), null);
  // Another provider's character 1 is someone else.
  assert.equal(anchor(all, { actor: { provider: "other", kind: "character", id: "1" }, by_user_id: 7 }), null);
});

test("a pet without a token on the table rolls on its owner's character token", () => {
  assert.equal(anchor([zora, ghoul], { actor: ref("pet", 9), by_user_id: 5 }), zora);
  // Nobody's character but the roller's: a GM rolling owns no character token.
  assert.equal(anchor([zora, ghoul], { actor: ref("pet", 9), by_user_id: 1 }), null);
  // A character's roll without its token lands nowhere, not on another of the user's tokens.
  assert.equal(anchor([ash], { actor: ref("character", 1), by_user_id: 5 }), null);
});
