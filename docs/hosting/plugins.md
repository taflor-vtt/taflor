---
id: installing-plugins
summary: "For instance admins: installing a plugin from the management pages, what the review screen shows, the four trust tiers, and what plugins.locked and required mean."
kind: how-to
since: 0.9.0
applies_to: pre-release
---

# Installing plugins { #installing-plugins }

An instance admin installs plugins under *Manage > Plugins > Install a plugin*. A game master
installs content packs into a game they lead, and skins where the instance allows it. What may be
installed, from where and by whom is the install policy: `[plugins]` in
[taflor.toml](settings-reference.md#taflor-toml) on a standalone instance, `TABLE_PLUGINS` on
a host ([Upgrading a host](../integrating/upgrading.md#table-plugins)).

## Install { #install }

Give a source the policy allows: a zip file, a folder on the server, a GitHub repository with a
tag, or the URL of a manifest. Where the instance names catalogues (`plugins.catalogs`), you can
also pick a plugin from one. A new instance names the official Taflor registry
([below](#registry)). Taflor fetches the plugin and checks it before
you see anything. A plugin with a bad manifest, a file type its tier doesn't allow, a malformed
data file or an SVG with a script is refused, with one line per reason. On a standalone instance
the CLI does the same with `taflor plugin install` (`taflor plugin --help` lists the commands).

## Review { #review }

A checked plugin waits on the review screen until you confirm it. The screen shows:

- its tier (below), computed from its files, not taken from the manifest
- the plugin API and table protocol it needs, and the plugins it requires or conflicts with
- what it adds to the table (its registries and object kinds), its permissions with their
  reasons, and the table capabilities it needs
- for a [system](../glossary.md#system): its document types with their schema version, whether
  players create them and whether they can be tokens, its sheets, and its named rolls and result
  classes. `taflor plugin install` prints the same
- extra CSP origins, per directive
- for a plugin with code, how many modules the table loads for it, with a warning above 10
- its size, source and hash, and whether the hash is verified. It is verified when a catalogue
  or a manifest named it. Otherwise Taflor records the hash on first use.

A module plugin needs the box "I trust this code" ticked. An update shows what changed since the
installed version, and asks again if the new version wants more permissions, more CSP origins or a
higher tier.

Installing changes no game. Each game switches the plugin on under *Manage > Games* and pins its
version there. An update moves a game only when its GM updates it, or when you use "Update all
games".

## The tiers { #tiers }

| tier | what the plugin brings | what it can do |
|---|---|---|
| content (T0) | data and assets: marker styles, papers, cloth patterns, pictures | add entries to the table's catalogues. Its data is checked against the protocol's schemas and is never used as markup or code |
| skin (T1) | CSS, fonts and content data | restyle the table, which includes hiding or imitating parts of it. Without CSP origins of its own, its CSS can't send data out |
| iframe (T2) | pages in its `frames` folder | run inside a sandboxed frame, such as a character sheet, with only what the sheet protocol allows |
| module (T3) | JavaScript for the table page | everything a player's browser can do on the table page, the GM's session included. Install only code you trust |

Game masters may install only into their own game, and only the tiers in `gm_may_install`
(content by default). The `hosted` preset and a host without `TABLE_PLUGINS` allow no module
plugins.

## The registry { #registry }

`plugins.catalogs` lists the official registry, `https://taflor.org/registry/index.json`, from
the start. The install dialog shows its plugins with their icon, screenshots, category, systems
and licence. Pictures come only from the registry's mirror on taflor.org, and a video is a link.
A version marked "needs Taflor 1.2" can't be installed on Taflor 1.1. To switch the registry off,
remove its address from the list under *Manage > Security* or from `plugins.catalogs` in
`taflor.toml`.

The registry signs its index. Taflor checks the signature with the keys it ships, the CI's key
`10752545BCEBBCD6` and the spare `74516BB28BC99427` (the `.pub` files in the registry's `keys/`
folder), and refuses an index that has expired, claims a time in the future or is older than the
last one it accepted.
The catalogue tab of the install dialog says why it refused one. Other catalogues aren't signed.

Every catalogue can mark a version:

| mark | what Taflor does |
|---|---|
| yanked | doesn't offer it as the newest version or as an update. A game or an install that names that exact version still gets it, with the reason on the review screen and the plugin's page |
| blocked | refuses it from every source and in every game that doesn't have it on yet. Where it is on, it keeps running, and a banner on every management page shows the reason |
| blocked as malware, by the official registry | switches it off in every game at once, writes a row per game to the audit log, and shows it in the banner and on the plugin's page. Open tables of those games reload at once, with a notice. The plugin stays installed, so its data stays. Nothing switches it on again by itself |

After a false positive, once the registry has lifted the block, the plugin's page offers "Switch
back on": the games that had it on get it back, their open tables reload, and the audit log
records who did it. A malware block from a catalogue other than the official one only blocks and
warns, it switches nothing off.

Taflor reads its catalogues again when you install or check for an update, and once a day when an
admin opens the management screen *Status*. When the index it read last lists a newer version of an
installed plugin, its card under *Manage > Plugins* has *Update to* with the version. The button
leads to the review of what changed, as in the catalogue. The list never reads a catalogue itself:
the button shows only once Taflor has read the index, and goes away when the catalogue can't be
read or Taflor hasn't read it for two days. A GM sees it on the plugins of their own game. To check on a schedule of your own, run
`taflor manage taflor_catalogues_check` from cron. An instance without a network loses only the
browsing: what is installed keeps running, a game import or a lock installs from the recorded
source and hash, and the blocks Taflor already knows stay in force until a newer index lifts
them.

## Required and locked plugins { #locked }

Two policy lists keep plugins out of everyone else's hands:

- `required`: the plugin is on in every game, and no GM can switch it off.
- `locked`: no changes except by the operator. No screen and no `taflor plugin` command switches
  the plugin on or off, moves its version or changes its settings, in one game or in all. The
  pages show it as "set by the operator". To change it, edit the policy and restart.

When a game moves a plugin to another version, Taflor checks the game's objects of that plugin
against the new version, and those it doesn't take show as placeholders
([Managing a game](../using/managing-a-game.md#plugins)). A version that changes because you
edited the policy and restarted skips that check. Run `taflor plugin recheck <plugin>` afterwards,
or with `--game <key>` for one game. The command holds each game while it checks it, and changes to
that game's objects wait for it. For a game with many thousands of objects, run it when nobody is
playing.

If a plugin breaks the tables, `taflor safe-mode on` (or `TABLE_SAFE_MODE=1`) switches off every
plugin that isn't bundled, on every table. The management pages keep working, because they load
no plugins.
