---
id: integrating-token-sources
summary: The token source provider of the walkthrough. The picker's kinds, filters, entries and badges, resolve, initial_data, initiative, image and the core's cache, shown with CharacterProvider.
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# Token sources { #token-sources }

A token can stand for one of the host's records, a character here. It stores a reference to it,
`{"provider", "kind", "id"}`, and the provider that `token_providers(table)` returns answers for
that reference: what the picker lists, what a token shows, how it rolls initiative. A character's
reference is `SourceRef("characters", "character", str(pk))`, which the model gives as
`character.ref`. The core treats all three parts as opaque text.

The reference's contract is in [Token sources](../extending/reference/host.md#token-sources), member by
member. This page follows `CharacterProvider` through them.

## The picker { #picker }

*Add > Tokens* opens the picker. Its groups and filters come from `kinds`, its lines from `list`:

```python
--8<-- "provider.py:list"
```

`kinds` gives one group with a filter "Played by", and `list` reads the filter's value from
`filters`. The query is the search text, and the picker asks again shortly after each change of
it, so `list` takes one query and stops at 200 lines.

A line's `badges` show beside the name. The first names the player, or marks an NPC. The second is
a meter of five bars for the initiative bonus, and a bonus the meter can't draw gets no badge. A
badge's `title` is its tooltip, and screen readers read it instead of the bars, so a meter badge
says its value in words. The core leaves out a badge it can't draw (a text over 60 characters, a
meter over 10 bars) and logs why, which is why the app shortens long player names itself.

## The record { #resolve }

`resolve(table, ref)` turns a reference into a `SourceRecord`, what every token of the character
shows and who controls it:

```python
--8<-- "provider.py:resolve"
```

`LookupError` means the reference isn't a character of the table's game. The core then refuses
to create a token for it, and a token that links it gets nothing from the source. The helper
`character()` checks the game in the same query, so a reference from one game never resolves at
another game's table.

The record names the character's owner in `owner_user_ids`: they control every token of it, and
its tokens wear their token frame (`frame_user_id`). `mirrored_keys` are the `data` keys the core
keeps equal to the character, health and condition. [Token data](table-data.md) shows how they
travel both ways.

The core caches records per table and reference for `TABLE_SOURCE_CACHE_SECONDS` (300 seconds by
default). A cold table of 50 tokens of 10 characters resolves 10 references, one query each. When
the character's name, picture or owner changes, the app tells the core with `api.object_changed`
instead of waiting for the cache.

## A new token's data { #initial-data }

The record leaves `data` empty. The core asks `initial_data` only when it creates or copies a
token:

```python
--8<-- "provider.py:initial_data"
```

A host whose starting data costs more, such as a character's skills read from several tables,
pays for it once per new token here, never for a table's state.

## Initiative { #initiative }

The record leaves `initiative` empty too, and the core asks `initiative(table, ref)` when a token
joins a combat and when its initiative is rolled:

```python
--8<-- "provider.py:initiative"
```

It returns an `InitiativeSpec`, the dice expression with the tiebreak and the label the dice log
shows:

```python
--8<-- "provider.py:initiative_spec"
```

The answer isn't cached. It runs on the thread that every table's socket messages wait for, so it
has to be quick. The [dice system](dice.md) gets the record with this answer filled in and decides
last.

## The portrait { #image }

`image(table, ref, user, size)` is the picture a user opens large from the token:

```python
--8<-- "provider.py:image"
```

The character's picture is a media file that everyone at the table loads anyway (`image_url` of
the record). A host with private portraits returns the URL of a view of its own that checks `user`
here, and keeps `image_url` to a picture everyone may see.
