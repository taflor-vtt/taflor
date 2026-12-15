---
id: managing-a-game
summary: "The management screens of a game for its game master: plugins, skin, system, real dice, documents, export and archive."
kind: how-to
since: 0.6.0
applies_to: pre-release
---

# Managing a game { #managing-a-game }

Besides its tables, a game has a management page of its own, at `/g/<key>/manage/` under the
game's address. There the game master chooses the game's [plugins](../glossary.md#plugin), its
[skin](../glossary.md#skin) and its [system](../glossary.md#system), decides whether the players
roll real dice, sets who may read the game's documents, exports the game and archives it. The instance admin sees the same page for every
game, and more screens for the whole instance
([Management screens](../hosting/management-screens.md)).

## Opening the management page { #open }

On the [game page](games.md#game-page), click *Manage* at the top, or one of the cards under
*Manage* to open that part of the page. On [Your games](games.md#your-games), the card of a game
you may manage has a button with the management icon that opens the page. At a table of the game,
open *Settings* instead, and in the tab *Table*, under *Game*, click *Plugins and skin of this
game*. The management page opens in a new tab.

The page shows the game's name, *Back to the game*, which leads to the game page, and two tabs:
*Settings* with the sections below, and *Documents* ([Documents](#documents)). Links and bookmarks
to the addresses from before 1.3.0, under `/manage/games/g/<key>/`, lead to the same place.

*Management* in the bar at the top of every page opens the management screens of the whole
instance. Their tab *Games* lists the games you lead, and every game for the instance admin,
each with a link to its management page.

The navigation of the management screens lists what you may open. A game master who isn't the
instance admin sees *Plugins*, *Install*, *Games*, *Systems* and *Audit log*, each limited to
the games they lead. The *Audit log* lists the changes to those games: plugins, logins of their
game accounts, deleted tables, role changes, removed members and new passwords for game accounts.

## Plugins { #plugins }

The section *Plugins* lists the plugins the game can use, each with its version and whether it is
on. *Switch off* and *Switch on* change that for this game.

Plugins come from three places:

- *Bundled with Taflor*: they update with Taflor. A game can only switch them off.
- *For the whole instance*: installed by the admin. Each game decides whether it uses them.
- *This game's own plugins*: content and skins the game master installed for this game alone.
  The page says how much of the game's storage limit they take.

*Install a plugin into this game* opens the install screen. You can install content, and skins
where the instance allows it, from the sources the admin allows. *Fetch and check* shows a review
of what the plugin asks for, and nothing is installed before you have seen it. [Installing
plugins](../hosting/plugins.md) describes the review and the sources. Removing a version of the
game's own plugin keeps what the tables made with it. Switch the plugin off first.

When a plugin is switched on or moves to another version, Taflor checks the game's objects of that
plugin against the version now in use. Objects the version doesn't take stay on the tables as
plain boxes with their name, and the plugin's row says how many there are. They keep their data:
another version of the plugin that takes them makes them normal objects again. A game with very
many such objects is checked on the server's command line, and the page names the command.

The plugins marked *required by the operator* or *Set by the operator* are set by whoever runs
the instance, in its [operator file](../glossary.md#operator-file) or its environment
([Plugins](../hosting/plugins.md#locked)). The game can't change them.

*Key conflicts* lists two plugins of the game that want the same key. Neither gets it until you
switch one of them off.

## Skin { #skin }

*Skin* sets how the game's tables look. The skins come from the plugins switched on above. Choose
one and click *Save*.

## System { #system }

*System* sets the rules the game's character sheets and documents follow. A game changes its
system only while it has no documents of the current one, so choose it before the players create
their characters.

## Real dice { #real-dice }

*Real dice* decides whether the players roll their own dice and enter the results at the table:

- *Off*: Taflor rolls every roll.
- *For initiative*: the combat tracker asks for each initiative, and the sheet offers no
  initiative roll ([Combat](combat.md#enter)).
- *For every roll*: the combat tracker asks for each initiative as well, the dice log's field
  gives way to a line that says so, and the sheets roll nothing ([Dice](dice.md#roll-field)).

The change counts from the next roll. Open tables show the new roll field after a reload. Until
then, the dice log's field answers a roll the game no longer allows with "This game rolls real
dice: roll and enter the result", a sheet open since before the change refuses such a roll, and
the combat tracker asks for initiative by hand. A game system can ask for more real dice than you
chose. Its tables then follow the system, and the page says so. Where Taflor runs inside another site,
that site may keep this setting itself, and the page doesn't show it.

## Documents { #documents }

The tab *Documents*, or the link *N documents: owners and access* under *System*, lists the
game's documents, such as characters, with their type. For each document you set its owner and
who may read it. Embedded documents follow the document they belong to. Players without a level
of their own get the default.

## Export { #export }

*Export this game* downloads the game as one archive: its tables, documents and the files they
use. Use it to move the game to another instance or to keep a copy. Players, members and the roll
log stay on this instance. Plugins are named in the archive but not included, so the other
instance needs them installed. The admin exports very large games on the command line
([Backup and export](../hosting/backup.md)).

## Archiving { #archive }

*Archive this game* puts a finished campaign away. An archived game keeps its tables, plugins and
data, but its tables don't open until the game is restored. *Restore*, on the game's management
page or in the list under *Games*, brings it back.

## Safe mode { #safe-mode }

When the page says "Safe mode is on", the admin has switched the instance to load only the bundled
plugins, for example to find a plugin that breaks the tables. The game's settings stay as they
are and apply again when safe mode is off.
