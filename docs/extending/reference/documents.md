---
id: documents
summary: "The document store of a game: the shape of a document, access levels, revisions and JSON Patch updates, the socket messages, the HTTP routes, the error codes, the Python API api.documents and the limits."
kind: reference
since: 0.11.0
applies_to: pre-release
---

# The document API { #documents }

The document store keeps a game's [documents](../../glossary.md#document): the characters, items
and other entities of its [system](../../glossary.md#system) plugin, and the state documents of its
client plugins. A table reaches the store on its socket and over HTTP when the table has the
[capability](../../glossary.md#capability) `docs`. A host reaches it in Python as
`taflor_server.api.documents`. It is a different layer from `api.docs`, which serves tables as
Markdown documents for a host's MCP server ([Server API](server-api.md#docs)).

## A document { #document }

Every reader gets a document in the shape of their own level:

`{id, revision, access, system, type, subtype, schema_version, name, data, parent, image_url}`

`access` is the reader's level, 1 to 3. `parent` is the document it is embedded in, such as an
actor's item, or `null`. The owner, the access rows and the size never go out.

| level | name | reads | writes |
|---|---|---|---|
| 0 | none | nothing: the document doesn't exist for them | nothing |
| 1 | limited | the name, the picture and the top-level data keys marked `x-taflor-limited` | nothing |
| 2 | observer | everything | nothing |
| 3 | owner | everything | the name, the data, the picture, and deleting it |

The game master has level 3 on every document of the game. A player has the higher of the
document's `default_access` and their own access row, and 3 on what they own. A viewer has only
their own row, at most observer. Embedded documents take their parent's level. Only the game
master sets the owner, `default_access` and the rows, and only to members of the game.

The game master creates documents of every declared subtype. A player creates the subtypes the
system marks `playerCreatable` and the state documents of the plugins switched on in the game, and
owns what they create.

## Revisions and patches { #patches }

A document starts at revision 1, and every change raises it: an update, a new picture, an access
change, a migration. An update names the revision it is based on (`base`). If the document has
moved on, the update is refused with `doc.conflict` and the current revision.

An update is a JSON Patch (RFC 6902) of 1 to 100 operations on `{name, data}`: `add`, `remove`,
`replace`, `move`, `copy` and `test`. `/name` takes only `replace` and `test`, and `/data` itself
can't be removed. Owner, access, type, parent, schema version and picture are never patched. The
patch applies as a whole or not at all, and the result is checked against the schema again.

## On the socket { #socket }

Each message carries `request`, a text of the client's that comes back in the answer.

| message | fields | answer |
|---|---|---|
| `doc.subscribe` | `query` {system, type, subtype, parent, ids}, `cursor` | `doc.subscribed` {docs, cursor}, then changes |
| `doc.unsubscribe` | none | none |
| `doc.get` | `id` | `doc.got` {doc} |
| `doc.create` | `doc` {system, type, subtype, name, data, parent} | `doc.upserted` {doc} |
| `doc.update` | `id`, `base`, `patch` | `doc.upserted` {doc} |
| `doc.delete` | `id` | `doc.deleted` {id} |
| `doc.access` | `id`, `owner`, `default_access`, `users` {"<user id>": level} | `doc.upserted` {doc} |

A subscription answers with the first page, at most 500 documents and 256 KiB (4 MiB before 1.8.0),
and a `cursor` for the next. A larger document still comes, on a page of its own. Then the
subscription gets `doc.upserted` and `doc.deleted` for the documents it matches, at most every
250 ms per document, with the latest revision. The writer's own answer comes at once. A reader who
loses access gets `doc.deleted`.

A socket holds at most 20 subscriptions. `doc.update` is limited to 10 per second, `doc.subscribe`
and `doc.get` together to 10 per second. The further pages of an answer, asked for with a `cursor`, have
a limit of their own, 160 per second. Viewers may only subscribe and read.

## Over HTTP { #http }

The routes lie under the table's API prefix, `/api/v2/tables/<table>/docs/` on a standalone
instance, with the session and CSRF like the table's other routes:

| route | methods |
|---|---|
| `docs/` | `GET` with `system`, `type`, `subtype`, `parent`, `cursor`: `{docs, cursor}`. `POST` {system, type, subtype, name, data, parent}: 201 with the document |
| `docs/<id>/` | `GET`. `PATCH` with `If-Match: <revision>` and the JSON Patch as the body. `DELETE`: 204 |
| `docs/<id>/access/` | `GET` (game master): owner, default access, rows and the game's members. `POST` {owner, default_access, users} |
| `docs/<id>/image/` | `POST` a multipart `file`: the picture. `DELETE` |

A refusal is `{error, code}`, with `path` for `doc.invalid` and `revision` for `doc.conflict`.

## Errors { #errors }

| code | HTTP | when |
|---|---|---|
| `object.unknown` | 404 | no such document, one of another game, or one the reader may not read: all three alike |
| `doc.forbidden` | 403 | the reader may read it but not write it, may not create this subtype, or isn't the game master for an access change |
| `role.viewer` | 403 | a viewer tried to write |
| `doc.conflict` | 409 | `base` isn't the current revision |
| `doc.invalid` | 400 | the schema, the name, a patch path, a plugin that isn't on in the game, or a document that waits for a migration |
| `payload.too_large` | 413 | over the size, the depth or the quota |
| `capability.missing` | 404 | the table has no `docs` |
| `rate.limited` | socket only | too many updates, new documents or reads on one socket |

## In Python: `api.documents` { #python }

| name | what |
|---|---|
| `create(game, user, role, *, system, type, subtype, name, data, parent=None)` | a new document at the schema version the game's system has now |
| `get(game, user, role, id)` | `(document, level)` |
| `query(game, user, role, *, limit=500, system=, type=, subtype=, parent=, ids=)` | `[(document, level)]` |
| `update(game, user, role, id, *, base, operations)` | the document after the patch |
| `delete(game, user, role, id, *, base=None)` | the ids deleted, the document's first |
| `set_image(game, user, role, id, upload, *, base=None)` | the document with its new picture, or without one for `None` |
| `set_access(game, user, role, id, *, members, owner=, default_access=, users=)` | the game master's access change |
| `level(document, user, role)`, `shape(document, level, limited_keys)` | a reader's level and the document in that reader's shape |
| `on_change(callback)`, `remove_listener(callback)` | `callback(change)` after every committed change. A callback with `.many(changes)` gets a migration's changes at once |
| `provider()` | the `docs` token source provider, for `TableHost.token_providers` ([Host interface](host.md#docs-provider)) |
| `DocumentError` | the error the functions raise, with `code` and `path` or `revision` |

`role` is the user's role on a table of the game: `"gm"`, `"player"` or `"viewer"`. Every write
locks the game's row, then the document, and listeners run after the commit.

## Limits { #limits }

The setting `TABLE_DOCUMENTS`, a dict with these keys, changes them:

| key | default |
|---|---|
| `max_bytes` | 256 KiB per document, its name and data as compact JSON |
| `max_depth` | 32 |
| `quota_documents` | 5,000 per plugin and game |
| `quota_bytes` | 50 MiB per plugin and game |

Pictures lie under `docs/<game>/` in the media storage.
