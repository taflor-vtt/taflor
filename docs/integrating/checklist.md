---
id: integrating-checklist
summary: The checklist of the walkthrough. What an integrator replaces, what the characters app leaves to StandaloneHost and to DefaultHost's defaults and why, how to test a host, and what a platform such as PhaseSix does differently.
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# Checklist { #checklist }

## What you replace { #replace }

The characters app leans on the standalone server for everything that isn't a seam. A host of your
own brings these parts itself:

- The people. `StandaloneHost` reads roles from the standalone game memberships. Your host answers
  `role_for`, `gm_user_ids`, `members` and `denied_links` from your own users and memberships
  ([The host class](host-class.md#base)).
- The records. `Character` and its migration are the app's. Your provider resolves your own
  models, and your `SourceRef`s carry your own provider id and kinds.
- The pages. The character list, the forms and the sheet are Django views of the app, mounted under
  the standalone game pages. Your sheets are pages of your site, and `host.sheets` points to them.
- The settings. `TABLE_HOST` names your class, and `TABLE_HOST_PLUGIN_DIRS` the directory of your
  client plugins.
- The tables' life. The standalone pages create tables through `api.create_table`, which calls
  `table_created`. A host with its own table pages calls the same function, and the
  [Server API](../extending/reference/server-api.md) lists the rest.

## What the example leaves to the defaults { #defaults }

Every seam of `TableHost` has a place in this walkthrough or in the table below. These are the
ones the characters app doesn't override:

| member | the example's answer | why |
|---|---|---|
| `role_for`, `gm_user_ids`, `members`, `denied_links` | `StandaloneHost`'s, from the game memberships | the app adds characters, not people |
| `recheck_role` | `role_for`, asked again | a role changes only through the membership |
| `controls` | `None`, the core's rule | owners of a character control its tokens through `owner_user_ids` already |
| `roll_log` | `StandaloneHost`'s, the core's log (`api.rolls.record_log()`) | the app needs no store of its own for rolls |
| `table_capabilities` | the default set, with `rolls` because `roll_log` gives a log | the app adds no capability, and drops none |
| `manual_rolls` | the game's setting, `Game.settings["manual_rolls"]` | the app has no rule of its own about real dice |
| `page_head` | none | the table uses the core's look and fonts |
| `table_page_redirect` | `None` | the table lives at the core's address |
| `table_props` | every active prop | the app has no rules for props |
| `sheet_provider` | `None` | not stable, the core doesn't call it. `host.sheets` is the sheet contract |
| `led_game_ids`, `health_checks` | `StandaloneHost`'s and the core's | they feed the management screens, not the table |

Each member's contract and default is in the
[host interface](../extending/reference/host.md#tablehost).

## Testing a host { #testing }

The app's tests run against the real host class. They switch `TABLE_HOST` with Django's
`override_settings`, and the core forgets its host instance when the setting changes:

```python
--8<-- "tests/world.py:host"
```

`taflor_server.testing.fixtures` makes users, games, tables and objects (`make_user`,
`make_game`, `make_object`). The app's tests in `standalone/characters/tests/` cover each seam
against a real database: the provider's answers and their query counts, the overlays' data and
`meta` on a socket, the sync after a commit, the sheet's views.

`taflor_server.testing.fakehost.FakeHost` is a host without game models. It suits code that needs
a host but not yours, such as the core's own tests and a server extension's. The
[conformance suite](../extending/testing.md#conformance) checks that a host still answers the
protocol as specified, and a host that replaces Taflor's runs it with its own class.

## What a platform does differently { #platform }

The characters app is the smallest host that uses every seam. A game platform such as PhaseSix
uses the same seams with more behind each. The repository's stand-in host,
`server/taflor_server/testing/standin/host.py`, does on models of its own what such a platform
does, for the core's tests, and is the next thing to read:

- It subclasses `DefaultHost` and takes roles from campaigns: the campaign's game master is the
  table's, the players of its player characters are players, anyone may watch a public campaign.
- Its token picker has several kinds (`character`, `npc`, `pet`, `vehicle`, two kinds of foes),
  with filters for a foe's role and tier, vehicles that cover several cells, and private
  portraits.
- Its tables differ by kind: a master plot's tables drop `players`, `combat` and `view-pull` and
  keep no roll log.
- Its libraries are the plots' handouts, locations and foes, and the world's wiki pages, and a
  picture can be kept as a handout or a location.

PhaseSix also rolls with a dice system of its own ([Dice beyond the spec](../extending/dice.md)
shows the parts such a system has), and its panel opens sheets of its own for characters and foes.
