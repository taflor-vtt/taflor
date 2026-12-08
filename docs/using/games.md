---
id: games
summary: Your games, creating a game, and the game page with its tables, members and invites.
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# Games { #games }

A [game](../glossary.md#game) is where a group plays: it has its members, its tables and its
characters. This page describes the pages around the tables on the standalone server: the list
of your games, a new game, and the game page, where the game master invites people and creates
tables.

## Your games { #your-games }

The start page of the site, *Your games*, lists the games you are a member of, each with your role
in it. A game account skips this page and opens its game directly. Archived games don't appear
here ([Managing a game](managing-a-game.md) explains archiving).

![Your games, with one game and New game](img/games-your-games.png)

The button *New game* shows when you may create games. By default every account of the site may,
but the instance's admin can limit it to admins.

## Creating a game { #new-game }

1. On *Your games*, click *New game*.
2. Enter a *Name*.
3. Choose a *System*, the rules the game's sheets and documents follow. `standard` rolls plain
   dice and is always there. Other systems come from installed [system](../glossary.md#system)
   plugins.
4. Click *Create game*.

You become the [game master](../glossary.md#game-master) of the new game, and its page opens.

## The game page { #game-page }

The game page shows the game's name and your role in it. Below are these parts:

![The game page of a game master, with tables, members and invites](img/games-game-page.png)

| part | shows | who sees it |
|---|---|---|
| Tables | the game's tables, each a link that opens it, and *New table* for the game master | everyone |
| Characters | a link to the game's characters ([Characters](characters.md)) | game master and players |
| Members | everyone in the game with their role, and *Remove* for the game master | everyone |
| Invites | the game's invite links and a form for a new one | game master |

## Creating a table { #new-table }

1. On the game page, click *New table*.
2. Enter a *Name*, for example the place the scene is set in.
3. Click *Create table*.

The table opens. It starts with a token of each player character in a row in the middle, so the
players find their tokens at once. NPCs are left for the game master to place. The game master
renames a table later in its settings ([The table](the-table.md#table-settings)).

The pages of the standalone server don't delete tables yet. The instance's admin can delete one.

## Inviting people { #invites }

The game master invites people with a link. Under *New invite*:

1. Choose the *Role* the invited people get: player or viewer.
2. Choose how long the link *Works for*: 1 day, 7 days, 30 days or *No end*.
3. Enter *How many people may use it*, or leave it empty for no limit.
4. Click *Create invite link*.

The page *Invite link* shows the link. Copy it and send it to the people you invite. Taflor keeps
only a fingerprint of the link, so this page is the only place it is shown. [Joining a
game](joining.md) describes what the invited people see.

The table under *Invites* lists each link with its role, until when it works and how often it was
used. *Revoke* stops a link from working. A link that no longer works shows *Remove* instead,
which deletes it from the list.

An invite makes players and viewers. To make someone a second game master, ask the instance's
admin.

## Removing a member { #remove-member }

The game master removes a member with *Remove* in the *Members* table. The member's open tables
close at their next check. A game always keeps at least one game master, so the last one can't be
removed. A game master who removes themselves returns to *Your games*.

A removed game account can't join its game again through an invite.
