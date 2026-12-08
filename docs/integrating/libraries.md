---
id: integrating-libraries
summary: The library of the walkthrough, a LibraryProvider. The game's NPCs to browse and add, count for several tokens of one NPC, and keep_kinds, keep_as and kept to keep a picture on the table as a new NPC.
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# Libraries { #libraries }

A library is content the game master adds to a table from *Add > From the library*: plot elements,
handouts, a pack of maps. `library_providers(table)` returns the libraries, and each one answers
two questions, what it holds and what an entry becomes on the table. The characters app has one
library, *Characters*, with the game's NPCs. Player characters come from the
[token picker](token-sources.md#picker) instead.

## Browsing and adding { #browse }

```python
--8<-- "library.py:library"
```

`browse(table, user, query, path)` returns the entries under `path` that match the search text.
The NPCs need no folders, so the app ignores `path`. An entry's `kind` is a machine word, `label`
is what the game master reads for it, and `icon` picks the picture of an entry without
`image_url`. `count` makes an entry countable: the game master chooses how many tokens it places,
starting at that number.

`add(table, user, entry_id, at)` returns the objects an entry becomes, here one token linked to
the NPC. For a countable entry the core creates that token as many times as the game master asked,
numbered after the NPC's tokens on the table ("Goblin 1", "Goblin 2"), and places them on the drop
cell and the free cells around it. `LookupError` means the entry is gone, for example an NPC deleted
since the list was loaded.

## Keeping a picture as an NPC { #keep }

A game master often drops a picture on the table first and decides later that it is a character.
`keep_kinds` offers *Keep as Character…* for pictures, and `keep_as` does it. Its `preselect: false`
makes the upload dialog start with *Don't keep*, since most pictures a game master uploads aren't
characters, and `battlemaps: false` keeps [battlemaps](../glossary.md#battlemap) out of it:

```python
--8<-- "library.py:keep_as"
```

The app copies the picture into the character's own file, so deleting the picture from the table
doesn't take the character's picture with it. `keep_as` can run inside the core's transaction,
when the game master keeps an upload in the same step, so the copy is saved with `api.save_file`
inside `api.remove_files_on_error()`. A rollback then removes the file with the row.

`api.table_lock(table)` makes a second keep of the same picture (a double click) wait for the
first one, and then it finds the character the first one created. `api.AlreadyKept` answers with
that character, and the table names it with a link. `api.KeepRefused` refuses with a reason the
game master reads, for a file that is no usable picture. The copy goes through the same checks as
the character form's picture: the size cap, the file types and Pillow's verification.

## What the table shows as kept { #kept }

`keep_as` returns what it kept, a name and a link, and `kept` answers the same for all of the
table's objects when the game master loads the table, so "Kept as" survives a reload:

```python
--8<-- "library.py:kept"
```

```python
--8<-- "library.py:describe"
```

The link opens the NPC's edit page, the page where the game master fills in the rest. A host
without such a page leaves `url` out, and the table shows the name only.

The [Libraries reference](../extending/reference/host.md#libraries) has the contract of each member.
