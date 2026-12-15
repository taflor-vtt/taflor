---
id: games
summary: Your games and their covers, creating a game, and the game page with its tables, members, roles and invites.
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

The start page of the site, *Your games*, shows the games you are a member of as cards. Each card
has the game's cover, when someone last played at one of its tables, its system and your role in
it. The game played most recently comes first, and a click on the card opens the [game
page](#game-page). *Filter your games* above the cards narrows them to the names that match what
you type. The card of a game you may manage, as its game master or the instance admin, has a
button with the management icon that opens the game's management page ([Managing a
game](managing-a-game.md)). A game account skips this page and opens its game directly. Archived
games don't appear here ([Managing a game](managing-a-game.md) explains archiving).

![Your games, with three games and New game](img/games-your-games.webp)

The button *New game* shows when you may create games. By default every account of the site may,
but the instance admin can limit it to admins. Without a game yet, the page says so and offers
*New game*, or tells you that a game master can invite you.

The instance admin also gets the tabs *Systems* and *Plugins* and a panel *This server* with the
server's state ([Management screens](../hosting/management-screens.md#home)). Beside the games, the
admin's panel *What's new* lists the main changes of the Taflor version the instance runs, and
*Read all changes* opens the whole list.

The bar at the top holds *Management* for game masters and the instance admin ([Managing a
game](managing-a-game.md)), *Account* for the logins and the password of an account of the site,
*Change password* for a game account, and *Log out*.

### A game's cover { #cover }

The game master of a game has a picture button on its card. It opens the dialog *Cover of* and the
game's name. Under *Choose a cover*, pick one of the eight pictures that come with Taflor, or
under *Or upload your own* a JPEG, PNG, GIF or WebP file, then click *Save cover*. Taflor crops
an uploaded picture to 16:9. The cover goes with the game when it is
[exported](managing-a-game.md#export).

![The cover dialog with the eight pictures and an upload](img/games-cover-dialog.webp)

## Creating a game { #new-game }

1. On *Your games*, click *New game*. *New game* on the management screen *Games* opens the same
   page.
2. Enter a *Name*.
3. Choose a *System*, the rules the game's sheets and documents follow. `standard` rolls plain
   dice and is always there. Other systems come from installed [system](../glossary.md#system)
   plugins.
4. Pick a cover if you like: one of the eight pictures, or *Or upload your own* for a JPEG, PNG,
   GIF or WebP picture, which Taflor crops to 16:9. Without a choice the game gets one of the
   eight.
5. Click *Create game*.

You become the [game master](../glossary.md#game-master) of the new game, and its page opens.

## The game page { #game-page }

The game page shows the game's cover and name, your role, its system and how many tables and
members it has. The game master changes the cover with *Change cover* on it, as on *Your games*.
For the game master and the instance admin, *Manage* at the top opens the game's
management page ([Managing a game](managing-a-game.md)). Below are these parts:

![The game page of a game master, with its cover, tables, members, characters, invites and the settings cards](img/games-game-page.webp)

| part | shows | who sees it |
|---|---|---|
| Tables | a card for each of the game's tables that opens it, and a bin button (*Delete*) on each card for the game master, which asks before it deletes. A game without tables says so, and offers the game master *New table* | everyone |
| Characters | the first characters of the game with their health, *All characters* and *New character* (*New character or NPC* for the game master), see [Characters](characters.md) | game master and players |
| Members | everyone in the game with their role. The game master changes roles there, removes members and sets new passwords for game accounts | everyone |
| Invites | the game's invite links and a form for a new one | game master |
| Manage | a card for each part of the game's management page: plugins, system and documents, skin, export and archiving. Each opens that part, *All settings* the whole page | game master and instance admin |

## Creating a table { #new-table }

1. On the game page, click *New table*.
2. Enter a *Name*, for example the place the scene is set in.
3. Click *Create table*.

The table opens. It starts with a token of each player character in a row in the middle, so the
players find their tokens at once. NPCs are left for the game master to place. Beside the tokens
lie two welcome notes in the language you use Taflor in: one for everyone, on moving around and
adding things, and one for the game master, on invites, hiding objects, GM info and fog of war.
The game master's note is hidden from the players, so only the game master sees it. They are
ordinary [notes](notes.md): change, show or delete them as you like. An imported game's tables
and copied tables get none. The game master renames a table later in its settings ([The
table](the-table.md#table-settings)).

## Deleting a table { #delete-table }

1. On the game page, click the bin button (*Delete*) on the table's card.
2. The page "Delete the table" asks again and says how many objects the table holds. Its objects,
   pictures and maps go with it. Rolls stay in the dice log.
3. Click *Delete table*.

Whoever has the table open loses it at once. A deleted table can't be brought back, so
[export](managing-a-game.md#export) the game first if you may want it again.

## Inviting people { #invites }

The game master invites people with a link. Under *New invite*:

1. Choose the *Role* the invited people get: player or viewer.
2. Choose how long the link *Works for*: 1 day, 7 days, 30 days or *No end*.
3. Enter *How many people may use it*, or leave it empty for no limit.
4. Click *Create invite link*.

The page *Invite link* shows the link, the role it gives and until when it works, in the
instance's time zone. Copy the link and send it to the people you invite. Taflor keeps only a
fingerprint of the link, so this page is the only place it is shown. [Joining a
game](joining.md) describes what the invited people see.

The table under *Invites* lists each link with its role, until when it works and how often it was
used. *Revoke* stops a link from working. A link that no longer works shows *Remove* instead,
which deletes it from the list.

An invite makes players and viewers. To make someone a second game master, invite them first and
then change their role.

## Changing a member's role { #roles }

In the *Members* table, the game master's view has a role list in each row: game master, player
or viewer. Choose the new role and click *Change*. A member made game master leads the game as
well: they create and delete tables, invite people and change roles. A member's open
tables reconnect with the new role within a few seconds. A [game
account](../glossary.md#game-account) made game master does this on the game page and at its
tables, but it can't open the game's management page ([Managing a game](managing-a-game.md)),
which only accounts of the site reach. Plugins, skin, system and export stay with the game
masters who have an account of the site, and with the instance admin.

A game always keeps at least one game master, so the last one has no role list. With a second game
master, a game master can step down to player.

## A new password for a game account { #account-password }

A [game account](../glossary.md#game-account) has no e-mail address, so it can't reset a
forgotten password itself. The game master sets a new one:

1. In the *Members* table, click *New password* in the player's row.
2. In the dialog, enter the new password twice. It has to pass the instance's password rules.
   A password the rules refuse opens a page of its own that says why.
3. Click *Set password*.

The account's open sessions end. Tell the player the new password yourself. Taflor doesn't send
it anywhere. They can change it afterwards on their password page ([Joining a
game](joining.md#password)).

*New password* shows only for game accounts of the game that aren't game masters. A game master's
password stays theirs, and accounts of the site reset theirs on the site's login page.

## Removing a member { #remove-member }

The game master removes a member with *Remove* in the *Members* table. The member's open tables
close at their next check.

Deleting a table, a role change, a removal and a new password each appear in the game's audit log
([Managing a game](managing-a-game.md#open)), with who did it and when. The audit log never holds
a password. A game always keeps at least one game master, so the last one can't be
removed. A game master who removes themselves returns to *Your games*.

A removed game account can't join its game again through an invite.
