// @ts-check
/**
 * What a table object stands for and who owns it, in the v2 object shape (SPEC §5.4, §6.5):
 * `source` is a token source provider's reference `{provider, kind, id}`, `owner` the users who
 * control the token through its source and whose token frame it wears, `meta` what the server's
 * host and extensions add (read-only). Every part of the client asks this module instead of
 * reading the fields itself.
 *
 * The core treats a reference as opaque; only the host's own features (the character panel, the
 * token picker, pets and vehicles) know the kinds of their provider, listed in
 * `SOURCE_KINDS` (SPEC §12.2).
 *
 * Hot paths (P-7): `ownerOf` reads an object's `owner` once per upsert. The server sends a new
 * `owner` with every upsert and the client copies objects shallowly, so the parsed owner is cached
 * by the identity of that wire object.
 */

/** @typedef {import("./types.js").SourceRef} SourceRef */
/** @typedef {import("./types.js").ObjectOwner} ObjectOwner */
/** @typedef {{source?: SourceRef | null, owner?: ObjectOwner | null, meta?: Record<string, any>}} Linked */

/**
 * The provider's own kinds of the host's token sources (`SourceRef.kind`, SPEC §5.4): a player
 * character and an NPC are both a "character", a plot foe and a world foe both a "foe". The
 * token picker's groups (`TokenSource.group`) tell them apart.
 */
export const SOURCE_KINDS = Object.freeze({
  character: "character",
  pet: "pet",
  vehicle: "vehicle",
  foe: "foe",
});

/** Sources with a character sheet: player characters and NPCs (also under the picker's name "npc"). */
export const CHARACTER_KINDS = /** @type {ReadonlySet<string>} */ (new Set([SOURCE_KINDS.character, "npc"]));
/** Foes, each token with its own health (also under the picker's names "plot_foe", "world_foe"). */
export const FOE_KINDS = /** @type {ReadonlySet<string>} */ (new Set([SOURCE_KINDS.foe, "plot_foe", "world_foe"]));

/**
 * The key of the host's part of `meta` (`TableHost.extend_object`, SPEC §5.8): the page config's
 * `host_id`, set once by `setHostId` when the page starts (`bootstrap.readPage`).
 */
let hostId = "host";

/** The page config's `host_id`: the provider of the host's own sources where no other is known. */
export function getHostId() {
  return hostId;
}

/**
 * Name the host whose additions `hostMeta` reads (the page config's `host_id`).
 * @param {unknown} id
 */
export function setHostId(id) {
  if (typeof id === "string" && id) hostId = id;
}

/**
 * The token picker group a listed source belongs to: the listing's `group`, else its kind (an NPC
 * lists as kind "character", group "npc").
 * @param {{kind: string, group?: string}} entry  a `TokenSource`
 * @returns {string}
 */
export function sourceGroup(entry) {
  return entry.group || entry.kind;
}

/**
 * Whether a listed source is a player character: a "character" that the picker lists as one, not
 * as an NPC (only their tokens explore the fog and roll 3 dice for initiative).
 * @param {{kind: string, group?: string}} source  a `TokenSource`
 */
export function isPcSource(source) {
  return source.kind === SOURCE_KINDS.character && sourceGroup(source) === SOURCE_KINDS.character;
}

/**
 * A reference as the client sends it in `object.create` and `showcase.show`: ids are strings.
 * @param {string} provider
 * @param {string} kind
 * @param {string | number} id
 * @returns {SourceRef}
 */
export function sourceRef(provider, kind, id) {
  return { provider, kind, id: String(id) };
}

/**
 * The object's source, or null for an object without one (or a malformed one).
 * @param {Linked | null | undefined} object  an `ObjectData`
 * @returns {SourceRef | null}
 */
export function sourceOf(object) {
  const source = object?.source;
  if (!source || typeof source !== "object") return null;
  if (typeof source.kind !== "string" || source.id == null) return null;
  return source;
}

/**
 * The kind of the object's source, or null.
 * @param {Linked | null | undefined} object
 * @returns {string | null}
 */
export function sourceKind(object) {
  return sourceOf(object)?.kind ?? null;
}

/**
 * The id of the object's source when it is of one of `kinds`, else null.
 * @param {Linked | null | undefined} object
 * @param {string | ReadonlySet<string>} kinds
 * @returns {string | null}
 */
export function sourceIdOf(object, kinds) {
  const source = sourceOf(object);
  if (!source) return null;
  const match = typeof kinds === "string" ? source.kind === kinds : kinds.has(source.kind);
  return match ? String(source.id) : null;
}

/**
 * Whether two references name the same source.
 * @param {SourceRef | null | undefined} a
 * @param {SourceRef | null | undefined} b
 */
export function sameSource(a, b) {
  return !!a && !!b && a.provider === b.provider && a.kind === b.kind && String(a.id) === String(b.id);
}

/**
 * Whether the object is a token of the character with this id (a player character or an NPC):
 * the host's page config names the user's own characters by id only.
 * @param {Linked | null | undefined} object
 * @param {string | number | null | undefined} characterId
 */
export function isCharacter(object, characterId) {
  if (characterId == null) return false;
  return sourceIdOf(object, CHARACTER_KINDS) === String(characterId);
}

/** @typedef {{userIds: readonly number[], frameUserId: number | null}} Owner */

/** @type {Owner} */
const NO_OWNER = Object.freeze({ userIds: Object.freeze([]), frameUserId: null });
/** @type {WeakMap<object, Owner>} */
const owners = new WeakMap();

/**
 * Who owns the object through its source (`owner.user_ids`) and whose frame it wears
 * (`owner.frame_user_id`); nobody for an object without an owner. Cached per upsert (P-7).
 * @param {Linked | null | undefined} object
 * @returns {Owner}
 */
export function ownerOf(object) {
  const wire = object?.owner;
  if (!wire || typeof wire !== "object") return NO_OWNER;
  let owner = owners.get(wire);
  if (!owner) {
    const userIds = Array.isArray(wire.user_ids) ? wire.user_ids.filter((id) => Number.isInteger(id)) : [];
    const frame = wire.frame_user_id;
    owner = Object.freeze({ userIds: Object.freeze(userIds), frameUserId: Number.isInteger(frame) ? frame : null });
    owners.set(wire, owner);
  }
  return owner;
}

/**
 * Whether the user owns the object through its source.
 * @param {Linked | null | undefined} object
 * @param {number | null | undefined} userId
 */
export function isOwner(object, userId) {
  return userId != null && ownerOf(object).userIds.includes(userId);
}

/**
 * The host's part of the object's `meta`, or an empty object.
 * @param {Linked | null | undefined} object
 * @returns {Record<string, any>}
 */
export function hostMeta(object) {
  const meta = object?.meta?.[hostId];
  return meta && typeof meta === "object" ? meta : {};
}

/**
 * The actor a roll for this token names (`DiceRoll.actor`): a character's or a pet's source; foes
 * roll as the campaign (null).
 * @param {Linked | null | undefined} object
 * @returns {SourceRef | null}
 */
export function rollActor(object) {
  const source = sourceOf(object);
  return source && (CHARACTER_KINDS.has(source.kind) || source.kind === SOURCE_KINDS.pet) ? source : null;
}
