---
id: integrating-sheets-and-rolls
summary: The character sheet of the walkthrough in the table's side panel. host.sheets, framing and frame-src, panel_embed.js and the refresh event, changes through the sheet, rolls on the server with api.broadcast_game_roll, and the roll log.
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# Sheets and rolls { #sheets-and-rolls }

The table has a side panel for a token's sheet, and the sheet is a page of the host's. The table
frames it and talks to it through a few messages, and the host renders whatever its game needs.
The characters app's sheet is a narrow Django page with the character's health, condition and two
rolls. Its forms post to the server and come back to the sheet, so it works without the table's
JavaScript and opened on its own.

## Telling the table where the sheet is { #host-sheets }

The host names the sheet in [`page_config`](host-class.md#page-config):

```python
--8<-- "host.py:sheets"
```

For a token of the kind `character`, the table puts the source's id into `{id}` and frames the
page. The sheet is on the table's own site, so `origins` stays empty: the core allows `'self'` in
the table page's `frame-src` for a sheet URL without a host part, and the origin of each absolute
sheet URL. A host that serves sheets from more origins lists them in `origins`.

## The sheet page { #page }

```python
--8<-- "views.py:sheet"
```

Django sends `X-Frame-Options: DENY` by default, which keeps the table from framing the page.
`xframe_options_sameorigin` allows it for the site's own pages. `participant_or_404` and
`character_or_404` give the sheet to the game master and to the player who plays the character,
and a 404 to everyone else, a player who asks for an NPC's sheet included.

The template marks the part the table may ask to reload, and loads the core's `panel_embed.js`
after its own content:

```django
--8<-- "templates/taflor_characters/sheet.html:panel"
```

```django
--8<-- "templates/taflor_characters/sheet.html:scripts"
```

`panel_embed.js` connects the framed page to the table: it forwards Escape so the panel closes,
and it shows a refused action's reason as a toast on the table. When the health or the used
protection (`data.health`, `data.protection_used`) of a token of the character changes on the
table, the table posts `table-panel-refresh` to the open panel. The characters app has no
protection, but a host whose sheet shows it gets the same refresh. `panel_embed.js` passes it on
as the event named in `data-panel-refresh` on the document, and the app's `sheet.js` reloads the
sheet when it arrives, unless the condition or the roll field holds text that isn't sent yet:

```js
--8<-- "static/taflor_characters/sheet.js"
```

### The sheet protocol v1 { #protocol-v1 }

`panel_embed.js`'s messages are the table's legacy ones. A host that sets `"v1": True` in
`host.sheets` gets the sheet protocol v1 (SPEC §7.14) instead: the table sends `hello` with the
sheet's source reference when the frame loads, and after the page's `ready` it sends a v1
`refresh` in place of `table-panel-refresh`. A page may send v1 `key`, `notice` and `portrait`
then, and `roll.request` to roll through the table's own socket. The legacy messages still reach
the table with or without the flag, so a host turns it on once its pages answer `hello`. [The
sheet protocol](../extending/reference/sheet-protocol.md) describes the messages for the page's
author.

The four keys cover the sources the table has always opened. A host with more kinds of sources
names their sheets in `kinds`:

```python
"sheets": {
    "character": "/sheets/character/{id}/",
    "v1": True,
    "kinds": [
        {"provider": "mygame", "kind": "ship", "url": "/sheets/ship/{id}/", "by": "source"},
    ],
},
```

`by` says whether `{id}` is the source's id or the token's. Documents of the store (provider
`docs`) open only in their system plugin's sandboxed frames, never in a host's page.

## Changing the character { #changes }

The health buttons post to a view that changes the row and comes back to the sheet:

```python
--8<-- "views.py:sheet_health"
```

The row is locked while it changes, and the tokens follow after the commit, as
[Token data](table-data.md#sync-source) explains. On the table, the game master sees the token's
health change, and the player's own open sheet reloads.

## Rolling from the sheet { #rolls }

A roll from the sheet is made on the server, with the dice a game without a system rolls with at
the table ([The standalone server's dice](dice.md#standalone)), and shown at every table of the game:

```python
--8<-- "views.py:sheet_roll"
```

`DICE.evaluate` rolls with `random.SystemRandom()`, which the [dice system](dice.md) takes as
`rng`. `api.broadcast_game_roll` shows the result at each of the game's tables, on the character's
token where it has one (`actor`), and `record=True` keeps it in the roll log once for all tables.
An initiative roll is also entered for each of the character's tokens in a running combat, unless
it has an initiative already (`keep_existing`).

The sheet offers only the rolls the game rolls on the server. A game whose players roll
initiative with real dice gets no initiative button, and one that rolls everything by hand gets
none at all. The view refuses those rolls as well. Both ask the host's `manual_rolls`.

## The roll log { #roll-log }

`roll_log(table)` returns where rolls are kept. Without one, the dice log forgets them on reload,
and the table offers no `rolls` capability. The app keeps no log of its own: `StandaloneHost`
returns the core's, `api.rolls.record_log()`, which keeps every roll of a game in `RollRecord`.
A host with its own store writes a class with the same two methods:

```python
class ChatRollLog:
    def record(self, game, table, user, actor, result, visibility, entry):
        return ChatRoll.objects.create(game_id=game.pk, entry=entry)

    def history(self, game, user, cursor, limit):
        rows = ChatRoll.objects.filter(game_id=game.pk).order_by("-pk")
        if isinstance(cursor, str) and cursor.isdigit():
            rows = rows.filter(pk__lt=int(cursor))
        page = list(rows.values_list("pk", "entry")[: limit + 1])
        following = str(page[limit - 1][0]) if len(page) > limit else None
        return {"records": [entry for _pk, entry in page[:limit]], "cursor": following}
```

`record` stores the entry exactly as the core gives it and returns at once. The core calls it
before the roll goes out, on the thread every table socket of the worker waits for, so slow work
such as posting to a chat belongs in a queue. `history` pages backwards with a cursor of the
host's own, here the id of the oldest entry already sent. [When `record`
runs](../extending/reference/host.md#roll-log-record) lists every path that reaches it.
