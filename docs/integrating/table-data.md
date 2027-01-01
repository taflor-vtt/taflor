---
id: integrating-table-data
summary: Token data in the walkthrough. Data-key policies, the keys a token mirrors from its source, apply_token_patch for changes from the table, and api.sync_source, object_changed and source_removed for changes from the host, shown with the characters app.
kind: tutorial
since: 0.9.0
applies_to: pre-release
---

# Token data { #table-data }

A character token shows the character's health and condition. Both live in two places: in the
token's `data`, which the table reads and draws, and in the character's row, which is the truth.
A change on either side has to reach the other. This page shows both ways and the rules that
decide who may change what.

## Who may write a key { #policies }

The provider's `policies()` returns a `DataKeyPolicy` for each `data` key it cares about:

```python
--8<-- "provider.py:policies"
```

`when` limits each policy to tokens of this provider, so a key called `health` on some other token
follows other rules. `controller` lets the game master and the token's controllers write the key,
and a character's owner controls its tokens. `hide_condition` is the game master's switch, which
players neither write nor see. The condition's `hidden_by` names it: while it is on, players don't
get the condition. [Token overlays](overlays.md) shows the switch in the table.

The core reads the policies through `policies()`, and the provider's come first:

```python
--8<-- "provider.py:policies_method"
```

The table's player permissions apply on top. Players change a token's `data` only while the game
master has switched on *Everyone may edit*. Without it, a player changes their character's health
on its sheet ([Sheets and rolls](sheets-and-rolls.md)), and the game master changes it on the
table or on the sheet.

## From the table to the character { #apply-token-patch }

`SourceRecord.mirrored_keys` names the keys the core keeps equal to the source. When a client
changes one of them on a token, the core calls `apply_token_patch(token, patch)` inside its
transaction, before it stores anything:

```python
--8<-- "provider.py:apply_token_patch"
```

The provider writes the value to the character and returns the patch the core should store. The
character clamps health between 0 and its maximum, and the token stores the clamped value, so a
token set to -2 health stores 0. A reference that no longer resolves drops the mirrored keys from
the patch, and the rest of it goes through.

The character's other tokens, on this table and on the game's other tables, follow after the
commit through `sync.values_changed_on_commit`, the same call the sheet uses.

## From the character to the tokens { #sync-source }

`api.sync_source(ref, values)` writes `values` into the `data` of every token that links `ref`, on
every table, and tells the tables. The app wraps it:

```python
--8<-- "sync.py:mirrored"
```

`None` removes a key, so a token of a character without a condition has no `condition` key, and
its overlay draws nothing.

The sheet and `apply_token_patch` both change the character under its row lock. They don't call
`values_changed` there but register it for after the commit:

```python
--8<-- "sync.py:after_commit"
```

There are two reasons. A change from the table holds the tables' locks and then locks the
character's row. Syncing under the row lock would take the same locks the other way round, and the
two could deadlock. And of two changes that commit close together, the sync that writes last has
to carry the later values. `sync_stored` therefore takes the tables' locks first, in table order
as `sync_source` takes them, and reads the row after that. `robust=True` keeps a failed sync from
turning a saved change into an error page. Django logs it, and the tokens catch up with the
character's next change.

[Keeping tables in step with the host](../extending/reference/server-api.md#sync) gives
`sync_source`'s other arguments and the lock order in full.

## When the token itself changes { #object-changed }

The name, the picture and the owner aren't `data`. The picture and the owner come from the cached
record, so the app tells the core to send the tokens again. The name is the token's own, copied
from the record when the token is placed, so the app writes a new name to the tokens first
(`api.rename_source`). A token numbered after the old name keeps its number, "Goblin 3" becomes
"Orc 3", and every other token gets the new name, one the GM gave it by hand included:

```python
--8<-- "sync.py:shown_changed"
```

`api.object_changed(token)` sends the token again with what the host shows of it now, and after
an owner change it moves the token into or out of the fog. `api.source_removed(ref)` unlinks the
tokens of a deleted character. They stay on the table with their last data, and a token no player
owns any more goes into the fog where it is unexplored. A plugin's secret whose policy depends on the
source becomes visible to the players then ([Secrets on objects](host-plugins.md#secrets)).
