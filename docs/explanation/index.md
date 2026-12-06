---
id: concepts
summary: The terms used throughout Taflor and its documentation.
kind: explanation
since: unreleased
applies_to: pre-release
---

# Concepts { #concepts }

The words below are used the same way everywhere in Taflor. The design specification (published
later) defines them in its glossary and explains each one in the section named in brackets. Explanations of the architecture, the sync model, hidden
objects and fog, trust levels and performance follow here as the code settles.

| term | meaning |
|---|---|
| instance | one running installation of Taflor: one database, one set of installed packages |
| host | the adapter that tells the core who may do what and where game content comes from: `TableHost` on the server, `ClientHost` in the browser (§3.5, §5.8, §12). The standalone host ships with Taflor |
| game | the unit a group plays in: its members, tables, documents, system and enabled plugins |
| table | one virtual tabletop surface of a game, with its objects |
| object | an item on a table, such as a token, image, map, note, path, marker or die, of an object kind (§5.2, §7.7) |
| member | a user with a role in a game: `gm`, `player` or `viewer` (§4.3) |
| game account | a user that can log in to one game only (§4.1) |
| document | a JSON record in the generic document store: an actor, item, journal entry or plugin state (§5.5) |
| actor | a document for anything a token can stand for: character, NPC, foe, vehicle, pet |
| system | the rules of a game: entity schemas, sheets, dice, initiative; a plugin of kind `system` (§8) |
| plugin | an installable package with a `table-plugin.json` manifest, of kind `content`, `skin`, `client` or `system`. Plugins are data, CSS and JavaScript, never server code (§7, §10; [How plugins fit in](plugins.md)) |
| base plugin | a plugin bundled with Taflor that the core itself is built from (§7.16) |
| server extension | a Django app that extends the server; installing one is an admin action and needs a restart (§9) |
| provider | an object implementing one host-facing interface, such as a token source, a library, a dice system or a roll log |
| capability | a named feature group a server or table supports, such as `combat`, `fog` or `docs`, announced in `state` (§6.4) |
| tier | the trust level of a plugin, T0 to T4 (§10.4) |
| core | Taflor without any plugin or extension |
