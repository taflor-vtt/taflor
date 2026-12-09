---
id: integrating
summary: A walkthrough of a Taflor host, with the standalone server's characters app as the running example. What a host is, what the example covers, how to run it, and which page explains which seam.
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# Integrating Taflor { #integrating }

A host is the application a table lives in. It knows the people (who is a game master, who plays,
who watches), the game's records (characters, foes, handouts) and the rules (dice, initiative).
Taflor asks the host through one class, set by `TABLE_HOST`, and through the providers that class
hands out. The [host interface](../extending/reference/host.md) lists every member and its contract. This
section shows the same seams in working code, so you can build a host of your own.

## The example { #example }

The standalone server ships a small Django app, `taflor_server.standalone.characters`, and its host
class `CharactersHost` is the standalone default. A game's characters have a name, a picture,
health, an initiative bonus and a condition. A character with an owner is a player character,
without one it is an NPC the game master plays. The app is short enough to read in an afternoon,
and every seam it uses is in it once:

- the token picker lists the game's characters, and a placed token shows their health and
  condition
- a change of health or condition travels both ways between a token and its character
- token overlays show the condition, which the game master can hide from players, and to the
  game master a mark on NPCs
- each character has a small sheet that the table opens in its panel, with rolls that land in the
  dice log
- the dice of the `standard` system, with two rules of the app's own, roll every roll of the table,
  which a roll log keeps across reloads
- a library offers the NPCs and keeps a picture from the table as a new NPC
- a new table starts with a token of each player character.

The app is the standalone server's own feature, and the walkthrough reads its code because it
uses every seam a host has. A character has a handful of values, and the sheet has three buttons.
Character sheets with a game system's rules live in a [system plugin](../extending/systems.md) and
its documents, which a host reaches through [the document
API](../extending/reference/documents.md).

The code lives in `server/taflor_server/standalone/characters/` in the repository. The pages here
include it from there, so what you read is the code as it is.

## Running it { #run }

Start a standalone instance on your own computer ([Try it on your own
computer](../hosting/docker.md#local)), run the setup wizard and invite a player, so that a game
with a game master and a player exists.

1. On the game's page, open *Characters* and create a character for the player and one without
   a player (an NPC).
2. Create a table. It starts with a token of the player's character in the middle.
3. Place the NPC from *Add > Tokens*, or from *Add > From the library* and its library
   *Characters*.
4. In the menu of the player's token, choose *Open character sheet*. The panel shows the
   character's sheet. Click *−1* and the token's health changes with it.

## Your own host { #own-host }

A host is a Django app plus two settings. The standalone server sets them like this, and your
project points them at its own class and plugin directory:

```python
TABLE_HOST = "myhost.taflor.MyHost"
TABLE_HOST_PLUGIN_DIRS = [BASE_DIR / "myhost" / "table_plugins"]
```

The pages follow the order in which you would build a host:

| page | seams |
|---|---|
| [Adding Taflor to a Django project](installing.md) | `INSTALLED_APPS`, URLs, ASGI and Channels, static files, PostgreSQL, Redis, migrations |
| [The host class](host-class.md) | `TABLE_HOST`, `StandaloneHost` or `DefaultHost`, roles, `page_config` (`myActors`, `links`, `sheets`), `empty_hints`, `note_text`, `display_name`, `table_created` |
| [Token sources](token-sources.md) | `token_providers`, `kinds`, `list` and its badges, `resolve`, `initial_data`, `initiative`, `image`, the cache |
| [Token data](table-data.md) | data-key policies, mirrored keys, `apply_token_patch`, `api.sync_source`, `api.object_changed`, `api.source_removed` |
| [Token overlays](overlays.md) | the host plugin, `tokenOverlays`, `hiddenBy` and its policy, `extend_object` and `meta` |
| [Sheets and rolls](sheets-and-rolls.md) | `host.sheets`, framing, `panel_embed.js`, `api.broadcast_game_roll`, `roll_log` |
| [A dice system](dice.md) | `dice_system`: `parse`, `evaluate` with `rng`, classes, `initiative` |
| [Libraries](libraries.md) | `library_providers`: `browse`, `add`, `count`, `keep_kinds`, `keep_as`, `kept` |
| [A host's own plugins](host-plugins.md) | `TABLE_HOST_PLUGIN_DIRS`, the host's client code next to the bundled plugins |
| [Preview and sandbox pages](preview-pages.md) | pages that render the table client without a socket |
| [Table documents](table-documents.md) | `api.docs` for a host's MCP server: mounting, `DocHost`, kinds, uploads |
| [Game export and import](game-transfer.md) | `game_transfer`, `may_import_game`, `game_imported` |
| [Testing a host](testing-a-host.md) | `taflor_server.testing`: fixtures, socket tests, `FakeHost` |
| [Checklist](checklist.md) | what you replace, what the example leaves to the defaults, testing a host, what PhaseSix does differently |
