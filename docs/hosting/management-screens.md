---
id: management-screens
summary: The screens under /manage/ for instance admins and game masters, the library of 3D objects, and what stays in the Django admin.
kind: how-to
since: 0.9.0
applies_to: pre-release
---

# Management screens { #management-screens }

The management screens under `/manage/` run the instance: games, plugins, systems, users, server
extensions, 3D objects, security, the audit log and the status. `/manage/` opens the first tab,
*Games*, and *Status* is the last. Instance admins see all of them
([Users and sign-in](users.md#admins)). A game master sees the screens marked GM below, limited to
the games they lead. A few things still live in the Django admin at `/admin/` ([below](#admin)).

The screens load neither the table client nor any plugin, so they work while a plugin is broken and
in safe mode. Like Taflor's other pages (the game pages, the setup wizard and the login and password
pages), they have a dark design, whatever the browser or the operating system prefers. The table
keeps its own look, which its skin sets.

## The admin's home page { #home }

The start page of the site, *Your games* ([Games](../using/games.md#your-games)), is also the
admin's overview. Beside the games it has the tabs *Systems*, with the installed systems and how
many games use each, and *Plugins*, with the installed plugins and *Manage plugins*. The panel
*This server* shows the version, the number of games and the server extensions, with a mark for
those that don't run, and lists what needs a look: a check of `taflor doctor` that fails or warns,
and a restart the server waits for. *Technical status* opens the *Status* screen below. In the bar at
the top of every page, *Management* shows the admin the number of things that need a look and then
leads to the *Status* tab, which shows the number too.

![The home page of an admin, with the tabs Games, Systems and Plugins and the panel This server](img/cockpit-admin.webp)

## The screens { #screens }

| screen | for | what it does |
|---|---|---|
| *Status* | admin | the versions of Taflor, the plugin API and the table protocol, the process model, the checks of `taflor doctor`, safe mode, the server extensions, and the plugin errors that players' browsers reported in the last seven days |
| *Plugins* | admin, GM | the installed plugins with every version, its source and hash, and the games that use it. A plugin's page updates, rolls back, switches it off in every game or uninstalls it ([Plugins](plugins.md)). When a catalogue lists a newer version, the plugin's card has *Update to*. *Install a plugin* opens a dialog that installs from a catalogue when the instance names one (`plugins.catalogs`), a folder on the server, a zip archive, a GitHub repository or a manifest URL. A GM installs content, and skins where allowed, into a game they lead. Without JavaScript the button opens the same form as a page of its own |
| *Games* | admin, GM | the games with their keys and tables, *New game* and *Import a game* ([Backup and restore](backup.md#import)). Each game links its own management page under the game, `/g/<key>/manage/`, with its plugins, skin, system, documents, export and archive ([Managing a game](../using/managing-a-game.md)) |
| *Systems* | admin, GM | the installed [systems](../glossary.md#system), which games use them, how many documents they hold and the last migration of those documents. An admin installs a system from here |
| *Users* | admin, GM | accounts, sessions, sign-in methods and OIDC providers, game accounts and invites ([Users and sign-in](users.md#users-screen)) |
| *Server extensions* | admin | the server extensions, their Django apps and migrations, and the installation of a new one |
| *3D objects* | admin | the library of 3D objects the tables offer ([below](#props)) |
| *Security* | admin | where plugins may come from, which tiers may be installed, what game masters may install, the catalogues, the origins plugins may add to the page's security policy, the origin of plugin frames, and safe mode |
| *Audit log* | admin, GM | installs, updates, enable changes, setting changes and logins, with who, when, what and which hash, grouped by day. Filters by area (plugins, games, accounts, 3D objects, settings), action, person, game and date. A GM sees the rows of their own games |

A setting the operator made in the environment or in `taflor.toml` can't be changed on these
screens, which say who set it ([Configuration](configuration.md#instance-settings)).

The audit log keeps a row for 365 days. `taflor serve` deletes older rows at every start.

## The Django admin { #admin }

`/admin/` is Django's own admin, for instance admins. It holds what the management screens don't
have yet:

- *Users*: creating instance accounts, superusers and the permission `table.manage_instance`.
- *Memberships*: to look into and correct. Game masters change roles on the game page.
- *Invites*, *Game accounts* and *Characters*, to look into and correct.
- *Games*: a game's *Settings*, where `"manual_rolls"` makes it roll real dice
  ([Dice](../using/dice.md#roll-field)).

## 3D objects { #props }

A new instance has no 3D objects, so the drawer *Objects* on the table is empty
([Decorating the table](../using/decorating.md#objects)). An admin adds them on the screen
*3D objects* with *Add 3D objects*:

- paste links to models on Poly Haven, Poly Pizza or Sketchfab, or to any `.glb` file,
- search Poly Haven and Poly Pizza, or
- upload a `.glb` file with its licence, author and source.

Poly Haven needs no key. Poly Pizza and Sketchfab need `POLY_PIZZA_API_KEY` and
`SKETCHFAB_API_TOKEN` in the environment ([Settings](settings-reference.md#files)). Only CC0,
CC BY and CC BY-SA licences are taken. Imported objects stay inactive until an admin has looked at
them in the preview and switched them on with *Offer at the tables*. An object's *Settings* change
its names, size, light and credits. Tables name their authors under *Credits*. The audit log
records every import, change, switch and deletion of a 3D object.
