---
id: sheet-protocol
summary: "The sheet protocol v1 between a sheet page in its frame and the table: the handshake, the requests for documents and rolls, the events in both directions and the sandboxed frame."
kind: reference
since: 0.11.0
applies_to: pre-release
---

# The sheet protocol { #sheet-protocol }

A [sheet](../../glossary.md#sheet) page in a frame talks to the table with `postMessage`. Every
message is `{proto: "taflor-sheet", v: 1, type, id?, re?, ...}`: a request carries `id`, and its
answer carries the same value as `re`. The testkit's `taflor-sheet.js` does all of it for a page.
Copy it into the plugin's frames folder:

```js
import { connectSheet } from "./taflor-sheet.js";

const sheet = await connectSheet({ caps: ["refresh", "theme"] });
const actor = await sheet.get(sheet.ref.id);
sheet.on("refresh", () => reload());
```

[Systems](../systems.md#sheets) shows a complete sheet page. A host's own sheet pages use the
same protocol once the host turns it on ([Sheets and rolls](../../integrating/sheets-and-rolls.md#protocol-v1)).

## The handshake { #handshake }

1. When the frame has loaded, the table sends
   `hello {versions, origin, lang, theme, ref, token?, caps?, content?, docs?}`.
   `ref` is what the sheet shows, `{provider, kind, id}`, for a document
   `{provider: "docs", kind: "actor", id: <document id>}`. `token` is the token the sheet was
   opened for, if any. `caps` and `content` are there since Taflor 1.8 and only for the sheets of the
   game's system: `caps: ["content"]` says that the table answers `content.get`, and `content` lists
   the [content packs](#content) of the game. `docs` in `caps` stands for the
   [other documents of the system](#docs).
2. The page answers `ready {caps}`, the events of the table it handles: `refresh`,
   `token.changed` and `theme`.
3. A page that doesn't answer within 10 seconds is shown as it is, without the protocol.

The page takes messages only from `window.parent` and from the origin that `hello` named.
`connectSheet` checks both.

## Requests { #requests }

| request | fields | answer |
|---|---|---|
| `doc.get` | `doc` (the document's id) | `doc.get.result {doc}` |
| `doc.update` | `doc`, `base`, `patch` | `doc.update.result {doc}` |
| `doc.list` | `query`, `fields?`, `cursor?`, `follow?` | `doc.list.result {docs, cursor}` ([Other documents](#docs)) |
| `doc.create` | `doc` | `doc.create.result {doc}` ([Other documents](#docs)) |
| `content.get` | `plugin`, `path` | `content.get.result {plugin, path, data}`, `data` the file as an `ArrayBuffer` ([Content packs](#content)) |
| `roll.request` | `spec`, `label`, `actorRef`, `description?`, `token?`, `context?` | `roll.request.result {roll}`, the `dice.rolled` the table got |

A refusal is `error {re, code, message}`. `connectSheet` turns it into a rejected promise with a
`SheetError` that has `code` and `message`.

- `doc.get` and `doc.update` work on the sheet's own document, the documents embedded in it and the
  state documents of the sheet's own plugin. Any other id is refused as `object.unknown` without
  asking the server. Within that set the user's own access level applies, as in [the document
  API](documents.md). A system can ask for [more](#docs).
- `roll.request` rolls for the sheet's own actor (`actorRef` equal to `ref`), and only on the token
  of `hello`. The table rolls through its socket with the game's dice. `spec` is an expression with
  plain numbers, so the page adds what it reads from its document.
- `sheet.roll` waits up to 150 seconds (since Taflor 1.9, before that 15), since the dice may have
  fallen although the answer is late, for example while the table draws its first 3D dice on a slow
  computer. The table itself gives up after 120 seconds, at once when its connection closes, or
  within about 40 seconds when the connection is dead, and the sheet gets `internal.error`. The roll may still have happened then, so send the user to the
  table's dice log instead of rolling again on your own.
- All other requests wait 15 seconds, or as long as `connectSheet({ timeout })` says, and
  `getContent` [longer](#content).

## Content packs { #content }

Since Taflor 1.8 a sheet can read the files of a [content plugin](../content-plugins.md) made for its
system, such as a catalogue of spells. The sheets of the game's system get the content plugins that
are installed, switched on in the game and name the system in `systems`:

```js
for (const pack of sheet.content ?? []) {
  const catalogue = await sheet.getContent(pack.id, "data/catalogue.json");
}
```

`sheet.content` is a list of `{id, version, title}`, with the title in the language of the page. It
is empty when the game has no such pack, and null on a table before Taflor 1.8, where `getContent`
is refused as `capability.missing` at once. The list is the one of the page load, so a pack
switched on later shows up after a reload of the table.

The table page fetches the file with the session of the user and hands it to the sheet. A pack that
is installed into one game can therefore be read by the sheets of that game, although the sheet
itself has no session and gets no answer for such a file.

`getContent` returns a `.json` file parsed and a `.bin` file as an `ArrayBuffer`. A packed catalogue
is smaller on the way: name the gzip file `.bin`, as `.gz` isn't an allowed file type, and unpack it
in the sheet:

```js
const bytes = await sheet.getContent(pack.id, "data/catalogue.bin");
const unpacked = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
const catalogue = await new Response(unpacked).json();
```

| code | when |
|---|---|
| `object.unknown` | the pack isn't in `sheet.content`, or it has no such file |
| `payload.invalid` | the path isn't a `.json` or `.bin` file inside the pack. Refused are `..` and every other segment that starts with a dot, absolute paths, backslashes, `%`, `?` and `#`. `getContent` also uses it for a `.json` file that can't be parsed |
| `payload.too_large` | the file is larger than 8 MiB |
| `rate.limited` | more than 100 requests of the sheet are waiting already |
| `capability.missing` | the table has no packs for this sheet |
| `internal.error` | the file couldn't be fetched, for example without a connection or because of a redirect, or `getContent` waited 120 seconds |

The table loads two files at a time for a sheet, and further requests wait in order. `getContent`
gives up with `internal.error` after 120 seconds, counted from the call, so the time in line counts.
Put a catalogue into a few larger files rather than into hundreds of small ones. Downloads end when
the sheet is closed or reloads.

A sheet runs in a sandbox, but it can send what it reads to another server. Whoever installs a
private pack should trust the system whose sheets read it.

## Other documents of the system { #docs }

Since Taflor 1.8 a system's sheets can use every document of the system, for a game master's board
that shows all characters, or an adversary the sheet creates. The manifest has to ask for it, and the
admin sees it at install:

```json
"permissions": [{"name": "documents", "reason": "The GM board shows and changes all characters"}]
```

A manifest with this permission needs Taflor 1.8. Taflor 1.7 doesn't know the name and refuses the
plugin as invalid, so a version of the system for older tables has to leave it out.

`sheet.docs` is then `{gm, creatable}`. Without the permission it is null, and `sheet.list` and
`sheet.create` are refused as `capability.missing` at once.

```js
if (sheet.docs) {
  const query = {type: "actor", subtypes: ["character"]};
  const characters = await sheet.list(query, {fields: ["/data/stress"], follow: true});
  const [first] = characters;
  const doc = await sheet.get(first.id);
  await sheet.update(doc.id, doc.revision, [{op: "replace", path: "/data/stress", value: 0}]);
  if (sheet.docs.creatable.some((item) => item.subtype === "adversary")) {
    await sheet.create({type: "actor", subtype: "adversary", name: "Wolf"});
  }
}
```

- `sheet.list(query, {fields, follow})` reads to the end of the list. `query` has a `type` and, if
  wanted, `subtypes` (up to 10), `ids` (up to 200) and `parent`. `fields` cuts `data` to the parts the
  page needs. The table cuts it, so the server still sends it the whole documents. The table adds the system itself.
- With `follow` the list's documents count as the page's own for [`refresh`](#refresh): it comes for a
  changed, a new and a removed one, with their ids in `docs`. A page follows up to 4 queries, where
  each subtype is one.
- `sheet.create({type, subtype, name, data, parent})` returns the new document. `data` goes over the
  subtype's starting data, key by key at the top level. A player's new document belongs to them.
- `sheet.docs.creatable` lists the subtypes the user may create, as `{type, subtype, title}`.
  `sheet.docs.gm` says whether the user is a game master. Only a game master reads all documents, so
  only their list is complete. Both are from the load of the sheet, and the server decides about each
  request.

The sheet acts as the person who has it open, with their rights and no others. `access` in each
document says what they may do with it: 3 is writing. There is no request to delete a document or to
change who may see it. State documents can't be listed or created this way. A document that doesn't
exist, one the user can't read and one of another system are all refused as `object.unknown`, and a
list leaves them out.

For these documents a page gets 5 reads and 5 writes a second. A list is one read, or one per subtype,
however many pages it has. Faster requests wait, up to 20 of them, and `rate.limited` comes beyond that
and beyond 60 new documents a minute. So change many documents one after the other, with `await`. The
sheet's own document, the ones embedded in it and the state documents don't count here. Only the
server's limits apply to them, 10 changes and 10 reads a second for everything the user's table sends.

!!! warning "Never put a document's text into the page as HTML"

    Names and notes in these documents are written by players. A script that gets into a game
    master's sheet through them can change every document of the system as the game master. Set text
    with `textContent`, never with `innerHTML`, and put only `http` and `https` addresses into links.

## Events { #events }

From the table:

| event | when |
|---|---|
| `refresh {reason, docs?}` | the sheet should read its document again, see [below](#refresh). At most every 250 ms |
| `token.changed {id, patch}` | the token's fields changed |
| `theme {skin, tokens}` | the skin changed. `tokens` holds the skin's `--table-*` custom properties |
| `close` | the panel closes |

From the page:

| event | what the table does |
|---|---|
| `key {key}` | `Escape` closes the panel |
| `notice {message}` | shows the message on the table, cut to 300 characters |
| `portrait {actorRef, name, imageUrl}` | shows the name and picture in the panel's portrait card, only for the sheet's own actor and only with an `http` or `https` picture URL |
| `resize {height}` | nothing: the frame fills the panel |
| `open {ref}` | opens another sheet, only for a document embedded in the sheet's own |

### When `refresh` comes { #refresh }

Since Taflor 1.8 a sheet that lists `refresh` hears of every change of the documents it can read: its
own, the ones embedded in it and the state documents of its plugin. It doesn't matter whether it was
opened from a token or from the *Characters* drawer. Before 1.8 only a sheet opened for a token
got `refresh`, for the token's data, which of the document includes little more than the health.

- `reason` is `document` for such a change, `token` for the token's data and `reconnect` after the
  table lost its connection. The page reads its document again whatever the reason.
- `docs` holds the ids of the documents that changed, are new or are gone. Without it the page
  reads everything again.
- Changes that come together are one `refresh`.
- The page's own `doc.update` brings none, because the answer has the new document already. Only a
  write that changes the sheet's token, such as its health, still comes back as `token`.
- The first second after `ready` is no gap: a change the page's first read didn't have is reported
  afterwards.

A `refresh` can come while the viewer types. Redraw the fields, but leave the one with the focus
alone.

## The frame { #frame }

A plugin's sheet runs in `<iframe sandbox="allow-scripts allow-forms allow-popups">`, and the page's
response carries the same flags in its Content Security Policy. The page has an opaque origin: no
cookies, no storage that lasts and no access to the table page. It loads its own files from
`/plugin-frames/<id>/<version>/`, which allows that across origins. Nothing secret goes into
`hello`, and a sandboxed page never gets an access token: it reaches its documents through the
table.
