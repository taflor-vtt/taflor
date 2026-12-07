---
id: integrating-overlays
summary: The host plugin of the walkthrough, with two token overlays. One draws a data key that a GM switch hides from players (hiddenBy and its policy), the other draws what extend_object adds to the GM's copy of a token (meta).
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# Token overlays { #overlays }

The server decides what a token's `data` holds and who gets it. Drawing it is the client's part,
and a host brings its own client code as a plugin. The characters app ships one,
`standalone-characters`, with two overlays: the character's condition on the token's right edge,
and for the game master a small "NPC" above each NPC's token. They read their content in the two
ways a token can carry the host's information.

## The plugin { #plugin }

The plugin is a directory with a manifest, in a directory that `TABLE_HOST_PLUGIN_DIRS` lists. The
server serves it like Taflor's own plugins and turns it on for every table.
[A host's own plugins](host-plugins.md) explains the setting, the bundles and the errors
that stop the server.

```json
--8<-- "table_plugins/standalone-characters/table-plugin.json"
```

`contributes.tokenOverlays` names the overlays the plugin registers. `labels` points to its texts
in English and German, which the overlays read through `ctx.plugin.t`. The code:

```js
--8<-- "table_plugins/standalone-characters/main.js"
```

The [registry entry](../extending/reference/registries.md#token-overlays) lists every field of an overlay.
Players write `condition` on their own tokens, so the overlays set `textContent` and never build
HTML from it.

## A key the game master can hide { #hidden-by }

`condition` draws the data key `condition`. Its `hiddenBy` names the switch `hide_condition`, and
the provider's [policies](table-data.md#policies) say the same on the server:

- `condition` is `hidden_by` `hide_condition`, so while the switch is on, players' copies of the
  token have no condition
- `hide_condition` is written by the game master and visible to the game master only.

The game master gets a checkbox "Players see condition", with the overlay's `label` in it, in
the inspector and the context menu of a token with a condition. While the condition is hidden, the
game master still sees it, dimmed. The overlay and the policy name the same switch, because the
client only draws the checkbox and the dimming. Without the policy's `hidden_by`, players would
still get the condition and see it.

## What only the game master gets { #meta }

The NPC mark isn't data. The host adds it to the token's shape with `extend_object(obj, for_gm)`,
and the core sends it as `meta.<host id>`. `CharactersHost` inherits the id `standalone`, so the
overlay reads `token.meta.standalone.npc`:

```python
--8<-- "host.py:extend_object"
```

The core asks once per role being shaped and caches each answer until `api.object_changed(obj)`.
Players get `{}` before any query. For the game master the app needs the game's NPCs, and asking
the database once per token would cost a query for each token of a cold table. The NPC ids come
from one query per table instead, which the cache keeps:

```python
--8<-- "sync.py:npc_ids"
```

When an NPC is created or deleted, or a character's owner changes, the app forgets the set
(`sync.forget_npcs`). After an owner change it also sends the character's tokens again
(`shown_changed` on [Token data](table-data.md#object-changed)), so the mark appears or goes.

[Testing a plugin](../extending/testing.md#overlays) shows how to test overlays with `@taflor/testkit`.
