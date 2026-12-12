---
id: integrating-host-class
summary: The host class of the walkthrough. Subclassing StandaloneHost or DefaultHost, TABLE_HOST, roles, the table page's config (myActors, links, sheets) and table_created, shown with CharactersHost.
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# The host class { #host-class }

`TABLE_HOST` names one class as a dotted path, and `get_host()` creates one instance of it for the
process. Everything the core asks of a host goes through that instance. Your class subclasses
`DefaultHost` from `taflor_server.host`, which answers every question with a default, so a new host
works before it overrides anything and you add one seam at a time.

## Which class to subclass { #base }

`CharactersHost` subclasses `StandaloneHost`, the standalone server's own host. That class takes
roles from the standalone game memberships, names members by their game accounts and gives the
way back to the game's page. The characters app only adds to it:

```python
--8<-- "host.py:seams"
```

Each of these methods returns a module-level instance, a provider or the dice system, which the
following pages show. A table asks them often, so they build nothing per call. The roll log is
`StandaloneHost`'s, the core's own. So is the second token provider: for a game whose system
declares document types, `StandaloneHost` adds the core's `docs` provider, and the characters stay
in the picker next to the system's actors ([The `docs` provider](../extending/reference/host.md#docs-provider)).

A platform such as PhaseSix has its own users, campaigns and memberships, and subclasses
`DefaultHost` instead. It then writes the people part itself:

- `role_for(table, user)` returns `"gm"`, `"player"`, `"viewer"` or `"denied"` from your own
  membership. It is asked when a page or a socket opens. `DefaultHost` makes superusers game
  masters and denies everyone else.
- `recheck_role` is asked again at most every 10 seconds while someone acts at the table, and
  defaults to `role_for`.
- `gm_user_ids(table)` and `members(table)` give the game masters and the people at the table, for
  presence, pings and the "controlled by" list.
- `denied_links(request, table)` is the way back for someone who may not open the table.

The [host interface](../extending/reference/host.md#tablehost) gives the contract of each, and
[Checklist](checklist.md) lists what the example leaves to `StandaloneHost` and the defaults.

## The table page's config { #page-config }

The table page carries a JSON config, and `page_config(request, table)` fills the host's part of
it. The core checks the fragment against [page config v1](../extending/reference/host.md#page-config):
another key raises `ImproperlyConfigured`, and so does a link that is no path or http(s) URL.

```python
--8<-- "host.py:page_config"
```

`super().page_config()` keeps `StandaloneHost`'s way back (`identity.backUrl` and `backLabel`).
Then the app adds three things for the game master and the players:

- `identity.myActors` are the user's own characters. The table offers them in the HUD, so a player
  opens their character's sheet with one click.
- `identity.links` puts a link to the game's character list beside the way back.
- `host.sheets` gives the URL of a character's sheet with `{id}` in it. The table opens it in its
  side panel for tokens of the kind `character`. [Sheets and rolls](sheets-and-rolls.md) shows the
  page.

The core drops `myActors` and `sheets` for viewers anyway. The app returns early for them all the
same, so a viewer's page costs no queries for characters.

`StandaloneHost` also fills `empty_hints` (since 1.1.0): an empty token picker or character
library sends the game master to the game's character list, and players get a text without
links. A host of your own answers `empty_hints(request, table, role)` the same way,
see [Hints in empty pickers](../extending/reference/host.md#empty-hints).

Notes and GM info can carry the host's own notation, wiki links like `[[slug|Label]]` for
instance. `note_text(table, obj, text, for_gm)` (since 1.1.0) returns the Markdown the table shows
for such a text, and the stored text stays as it is, see
[Note texts](../extending/reference/host.md#note-text). `StandaloneHost` leaves it to
`DefaultHost`, which returns the text unchanged.

Where your accounts have an internal username, answer `display_name(user, table=None)` (since
1.1.0) with the name people know. The table's presence list, pings and cursors ask it with the
table, and the audit log asks it without one and keeps the answer. `StandaloneHost` gives a game
account its own name at its game's tables and the name with the game's name everywhere else,
`anna (Nordlicht)`, so its synthesized `ga+` name never shows. `DefaultHost` returns the
username.

## A new table { #table-created }

`table_created(table, user)` runs when the core creates a table, inside the transaction that
creates it. It is the place for a starting layout:

```python
--8<-- "host.py:table_created"
```

`api.place_free` finds the free spot nearest the middle for the whole row, one box for all
tokens. `api.create_objects` creates them all or none. `super().table_created` then lets
`StandaloneHost` add its welcome notes beside the row (the game master's one hidden from the
players), again through `api.place_free` and
`api.create_objects`. A host that wants an empty table leaves out the call. The tokens link their characters with
`source` only. Their name, picture and health come from the [token source](token-sources.md) when
the core creates them.
