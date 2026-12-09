---
id: game-transfer
summary: Whether a host offers game export and import, the three hooks that control it, and what an archive holds.
kind: how-to
since: 0.11.0
applies_to: pre-release
---

# Game export and import { #game-transfer }

A [game](../glossary.md#game) can be exported as one archive, `<key>.taflor.zip`, and imported as a
new game on another instance. The management screens offer both on the game's page and under
*Games* ([Backup and restore](../hosting/backup.md#export) shows them on a standalone instance). In
a host, both are off until the host switches them on, because an imported game has none of the
host's own links: no campaign, no characters in the host's tables, no members.

## Switching it on { #switch }

`game_transfer()` on the host class says what the screens offer:

```python
from taflor_server.host import TRANSFER_EXPORT, DefaultHost


class CampaignHost(DefaultHost):
    def game_transfer(self):
        return TRANSFER_EXPORT
```

| answer | the screens offer |
|---|---|
| `TRANSFER_NONE` (`"none"`, the default) | neither |
| `TRANSFER_EXPORT` | *Export this game* for the game's game masters and the instance admins |
| `TRANSFER_IMPORT` | *Import a game* under *Games* |
| `TRANSFER_BOTH` | both |

Export alone is safe for most hosts: it gives game masters a copy of their tables and documents
without bringing foreign games in. The standalone hosts answer `TRANSFER_BOTH`.

## Who may import { #may-import }

With import on, `may_import_game(user)` decides who sees *Import a game*. `DefaultHost` says no to
everyone. The standalone hosts let whoever may create games.

```python
    def may_import_game(self, user):
        return user.has_perm("campaigns.add_campaign")
```

## Linking the new game { #imported }

`game_imported(game, user)` runs inside the import's transaction, once the new game and its
tables and documents exist. It is the place to create the host's own records for the game and to
make the importing user its game master, as `role_for` will ask for it later:

```python
    def game_imported(self, game, user):
        campaign = Campaign.objects.create(name=game.name, game=game)
        campaign.members.create(user=user, role="gm")
```

An exception there rolls the whole import back. The standalone host only makes the user a member
with the role GM.

## What an archive holds { #archive }

An archive holds the game record, its tables with their objects, fog and combat, its documents and
the files they use. Its schemas are `protocol/schemas/export/v1/` in `@taflor/protocol`. Plugins
and the game's system are named with their version and hash, never included. An archive imports
into the release that made it or a newer one: an older release refuses what it doesn't know, such
as a 1.1 archive's game cover in 1.0.

It holds no people: no users, memberships, game accounts, invites, saved views, document access
or roll log. The import makes the importing user the owner of every document, clears who controls
which object, and keeps a token's data where its source's provider doesn't exist on this instance.

An import is untrusted input. Taflor checks the archive's size, entries and compression, validates
every record against the schemas, checks every file like an upload, assigns new ids and refuses
documents of a system the instance doesn't have. A refused import writes nothing. The limits are
the instance settings `import.max_archive_mb`, `import.max_uncompressed_mb` and
`import.max_entries`.

## Settings it needs { #settings }

Export and import write their files into `transfer/` below `TABLE_DATA_DIR`. Without that setting
they raise `ImproperlyConfigured` ([Adding Taflor to a Django project](installing.md#settings)).
