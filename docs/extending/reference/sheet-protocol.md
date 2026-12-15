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

1. When the frame has loaded, the table sends `hello {versions, origin, lang, theme, ref, token?}`.
   `ref` is what the sheet shows, `{provider, kind, id}`, for a document
   `{provider: "docs", kind: "actor", id: <document id>}`. `token` is the token the sheet was
   opened for, if any.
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
| `roll.request` | `spec`, `label`, `actorRef`, `description?`, `token?`, `context?` | `roll.request.result {roll}`, the `dice.rolled` the table got |

A refusal is `error {re, code, message}`. `connectSheet` turns it into a rejected promise with a
`SheetError` that has `code` and `message`.

- `doc.get` and `doc.update` work on the sheet's own document, the documents embedded in it and the
  state documents of the sheet's own plugin. Any other id is refused as `object.unknown` without
  asking the server. Within that set the user's own access level applies, as in [the document
  API](documents.md).
- `roll.request` rolls for the sheet's own actor (`actorRef` equal to `ref`), and only on the token
  of `hello`. The table rolls through its socket with the game's dice. `spec` is an expression with
  plain numbers, so the page adds what it reads from its document.

## Events { #events }

From the table:

| event | when |
|---|---|
| `refresh {reason}` | the sheet should read its document again. For a sheet opened for a token: on every change of the token's data outside `data.ext`, at most every 250 ms |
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

## The frame { #frame }

A plugin's sheet runs in `<iframe sandbox="allow-scripts allow-forms allow-popups">`, and the page's
response carries the same flags in its Content Security Policy. The page has an opaque origin: no
cookies, no storage that lasts and no access to the table page. It loads its own files from
`/plugin-frames/<id>/<version>/`, which allows that across origins. Nothing secret goes into
`hello`, and a sandboxed page never gets an access token: it reaches its documents through the
table.
