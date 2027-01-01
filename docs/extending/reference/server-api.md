---
id: server-api
summary: The server's public API, taflor_server.api, with the operations a host calls to change tables, the helpers that link its records to games, tables and objects, and which model fields it may read.
kind: reference
since: 0.6.0
applies_to: pre-release
---

# Server API (`taflor_server.api`) { #server-api }

`taflor_server.api` is the only module a host or a server extension imports (SPEC §9.4). Every name
in its `__all__` is public and follows semver. Everything else in `taflor_server` is private and may
change in any release. The host interface itself (`TableHost`, the providers, `DiceSystem`,
`RollLog`) is in `taflor_server.host`.

## Its version { #version }

`api.API_VERSION` is the server API's version, `"1.4.0"` since 1.10 (`"1.3.0"` from 1.7 to
1.9, `"1.2.0"` from 1.4 to 1.6, `"1.1.0"` from 1.1 to 1.3, `"1.0.0"` in 1.0). MINOR adds names, MAJOR breaks them, as for the
plugin API, and CI refuses a break of a name or signature without a new MAJOR of both
`API_VERSION` and the product. An announced break in a MINOR release of Taflor
([The product version](../../integrating/versioning.md#product-version)) therefore changes
behaviour, settings or screens, never a name or signature of `taflor_server.api`.

`API_VERSION` is a version of its own: the plugin API's `API_VERSION` in `@taflor/protocol` is the
client's. A server extension names the versions it works with as a PEP 440 range in its
descriptor's `api`, such as `">=1.0,<2"`, and the server checks it at startup
([Server extensions](../server-extensions.md)).

## Operations { #operations }

The operations are the game master's changes to a table. They run the same validation as the
protocol's messages (protocol v3), save, and send the change to every open table after the
transaction commits, so a table updates live whoever made the change. Run them inside your own
`transaction.atomic()` when they belong to a larger change. Wrap that transaction in
`remove_files_on_error()` when it stores files, so they go again on a rollback.

They act as the game master and check no role. When a person asks for the change, call
`require_gm(table, user)` first. It raises Django's `PermissionDenied` unless the host's
`role_for` makes them the game master.

`create_object` and `update_object` also act as the server for the data-key policies (§5.3): their
`data` may write the keys a policy reserves for the server (`writable_by="server"`), such as a
foe's spent protection. A client never writes those keys, its game master included, since the
socket's patches go through the same functions without that authority. Keys without a policy are
still refused, and a token's mirrored keys still come from its source when it is created.

`create_objects` (since 0.7.0) seeds a table in one go, for example a campaign table with the
players' tokens and the hidden NPCs and foes:

```python
api.create_objects(table, [
    {"kind": api.KIND_TOKEN, "source": pc.as_dict(), "x": 100, "y": 100},
    {"kind": api.KIND_TOKEN, "source": wolf.as_dict(), "x": 400, "y": 100, "hidden": True},
])
```

- Each spec is checked as `create_object` checks it: the table's capabilities, the kind, the
  source, the fields and the data-key policies, acting as the server. A `ProtocolError` for one
  spec leaves nothing behind, and its `index` is that spec's place in `specs`.
- The number of queries doesn't grow with the number of specs: one insert for the objects, one
  for their controllers, and the host's members, the battlemaps and each source read once. A
  player's token that reveals fog still does that on its own after the commit.
- Clients get one `object.upserted` per object, sent together once the transaction commits.
- Maps among the specs don't size or snap the tokens among them. Create the maps first.

| function | what it does | returns |
|---|---|---|
| `require_gm(table, user)` | `PermissionDenied` unless `user` is the table's game master | `None` |
| `create_table(game, name, user=None)` | a new table. `TableHost.table_created(table, user)` lays out its starting content in the same transaction | the table |
| `update_table(table, patch)` | a `table.update` patch: name, cloth, battlemap defaults, start view and the other table settings | the table |
| `get_object(table, object_id)` | the object with that UUID (or its text), hidden ones included | the object |
| `create_object(table, user, kind, values)` | an object from the fields of an `object.create` message without `type`, `kind` and `request`. Tokens, props, GM info and dice are centred on `x`/`y`. A new object goes on top unless `z` is given. A kind the table's capabilities leave out (dice, paths, GM info) is refused, as at the socket. A marker gets no colour of its own, so the clients take its creator's | the object |
| `create_objects(table, specs, *, user=None)` | many objects at once, all or nothing: each spec is `create_object`'s values with its `kind` and is checked the same way. See below | the objects, in the order of `specs` |
| `create_file_object(table, user, content, content_type, x, y, *, name="", kind=None, hidden=False, fields=None)` | an image, map, audio or video object from a file or bytes, checked like an upload. `kind=KIND_MAP` makes an image a battlemap with the table's default grid. `fields` may set `width`, `height`, `rotation`, `layer`, `locked` and `data` | the object |
| `replace_file(table, object_id, content, content_type)` | a new version of the file of an image or map, a file or bytes checked like an upload. The object keeps everything else. When the new image has a different aspect ratio than the old one, the height changes by that ratio, and the width, the top left corner and the explored fog keep their places. Objects that would come out of the fog through this are hidden from players. The old file is deleted after the commit, unless another object or a table's cloth uses it (a host's own references to it don't count), and a showcase of the image closes. `UploadError` for an unusable file, `ProtocolError` for another kind, and for as long as the game is being exported (code `rate.limited`). Since API 1.4.0 | the object |
| `update_object(table, object_id, patch, *, by=None)` | an `object.update` patch. Tokens on a moved battlemap move with it. A linked token's mirrored keys go to its provider (`apply_token_patch`). `by` is the user id the clients show as the author | `(obj, carried)`, carried being the tokens the map took along |
| `change_die(table, object_id, value=None, *, roll=False, by=None)` | sets a placed die, or rolls it (1 to its sides). No `Roll` is recorded | the die |
| `delete_object(table, obj)` | deletes the object with its file and its place in combat | `None` |
| `reset_fog(table, obj)` | clears a battlemap's explored fog. The players' tokens on it reveal around them again | the map |
| `remove_battlemap(table, obj)` | makes a battlemap a plain image on the objects layer, without grid or fog | the image |
| `keep_from_table(table, user, provider, obj, kind, name)` | keeps the object as library content (`LibraryProvider.keep_as`) and sends it again. An object of another table is refused | what the provider kept |
| `max_upload_bytes()` | the largest file `create_file_object` takes (`TABLE_MAX_UPLOAD_MB`, see [Settings](host.md#settings)), for a host's upload form | bytes |

`MAX_IMAGE_SIDE` is the longest side, in px, that a new image object's box gets, and
`DEFAULT_SIZES` maps `KIND_AUDIO` and `KIND_VIDEO` to the `(width, height)` their players start
with. A host's upload form can show both.

`user` is the person the object is created for: its `created_by`, and for a new die the dice skin
it gets. Pass `None` for content the host lays out itself.

Errors:

- `ProtocolError`: invalid input, an unknown kind, a kind the table doesn't offer (code
  `capability.missing`) or an object the table doesn't have. Its message is translated and meant
  for the user.
- `UploadError`: an unusable file (too large, the wrong type, an image that doesn't decode).
- `KeepRefused(message, code="payload.invalid", status=400)`: raised by a library's
  `LibraryProvider.keep_as` to refuse with a reason (not a picture, no place for it, a file it
  can't read). The GM gets its message, and the answer its code and status. It is a
  `ProtocolError`, so `keep_from_table` raises it to its caller too.
- `AlreadyKept(kept)`: raised by `keep_as` for an object it kept before, with `kept`, what it
  kept then. It MAY carry `name` and `url`, and the table names it and links to it. The answer
  is 409 with the code `keep.already`. A `KeepRefused` too.
- Django's `ValidationError`: an invalid table name in `create_table`, an invalid game in
  `create_game`.

Who controls an object (moves it as a player) is its `controlled_by`, a list of user ids. A host
hands a token over or relinks it with `update_object(table, obj.pk, {"controlled_by": [user ids]})`.
Every id must be a member of the table (`TableHost.members`), the fog follows, and the clients get
the change after the commit. `[]` takes the control away again.

```python
from django.db import transaction

from taflor_server import api


def lay_out_harbour(table, user, harbour_png):
    api.require_gm(table, user)
    with api.remove_files_on_error(), transaction.atomic():
        api.create_file_object(
            table, user, harbour_png, "image/png", 0, 0, name="Harbour", kind=api.KIND_MAP
        )
        api.create_object(
            table, user, api.KIND_NOTE, {"x": 0, "y": -300, "data": {"text": "Low tide at dusk."}}
        )
```

### Combat { #combat }

Since 0.7.0 a host can put a token into the table's combat tracker, as the game master does at the
table: a sheet that sends a pet into combat, say. These functions act as the game master and
check no role, like the operations above. They change the same combat the table's `combat.add`,
`combat.set_initiative` and `combat.remove` messages change. Every change reaches the table as one
`combat` message per group, and players never learn of hidden tokens.

| function | what it does | returns |
|---|---|---|
| `add_combatant(table, object_id, initiative=None)` | puts the token into the combat, which starts when none runs. A token that is in it already stays one combatant. `initiative`, a whole number from -99 to 999, is stored as if rolled or entered, for a new combatant and an existing one, and the combat begins once every combatant has one. A hidden token is added as a GM adds it: players see neither it nor its turn | `True` when the token joined, `False` when it was in the combat |
| `set_initiative(table, object_id, value, *, keep_existing=False)` | sets a combatant's initiative, as an entered roll. The combat begins once every combatant has one. With `keep_existing` (since 0.7.1) a combatant that has an initiative keeps it and nothing is sent, as the table's own rolls keep the first one, so a player can't re-roll for a better value. `combat.inactive` without a combat, `payload.invalid` for a token outside it | `True` when `value` was set, `False` when the stored one stayed |
| `initiative_of(table, object_id)` | reads a token's initiative in the table's combat. Since 0.7.1 | the whole number, or `None` when it has none yet, isn't a combatant or no combat runs |
| `remove_combatant(table, object_id)` | takes the token out of the combat. An active combatant hands the turn to the next | `False`, with nothing sent, when the token wasn't in a combat |

- Add every token first and set the initiatives after. The combat begins as soon as every
  combatant has an initiative, so the first token added with one would begin it on its own, and
  the others would join a combat that has begun. Here `tokens` are your tokens and `initiatives`
  pairs of a token and its total:

  ```python
  with transaction.atomic():
      for token in tokens:
          api.add_combatant(table, token.pk)
      for token, total in initiatives:
          api.set_initiative(table, token.pk, total)
  ```

- `object_id` is the token's UUID or its text. Anything that is no token of `table` (an object of
  another table, a note, an unknown id) is a `ProtocolError` with `object.unknown`, and a value
  out of range one with `payload.invalid`. Nothing changes then.
- Each takes the table's fog lock (`table_lock`) first, then the combat's row, then the
  combatants, the order every change of a table keeps.
- `broadcast_roll(..., initiative=True)` only marks a roll in the dice tray. To put its total into
  the tracker, call `add_combatant` or `set_initiative` with it:

```python
with transaction.atomic():
    api.broadcast_roll(table, result, user, token=pet_token, initiative=True)
    api.add_combatant(table, pet_token.pk, initiative=result.total)
```

## Links to games, tables and objects { #links }

A host keeps its own records (campaigns, characters, handouts) and links them to the table's
models with foreign keys. It never imports `taflor_server.models`: the foreign keys name the
models by their label, and the helpers below replace the queries it would otherwise write.

```python
class CampaignGame(models.Model):
    campaign = models.OneToOneField("campaigns.Campaign", on_delete=models.CASCADE)
    game = models.OneToOneField("table.Game", on_delete=models.CASCADE)


class HandoutLink(models.Model):
    table_object = models.OneToOneField("table.TableObject", on_delete=models.CASCADE)
    handout = models.ForeignKey("plots.Handout", on_delete=models.CASCADE)
```

| name | what it gives |
|---|---|
| `create_game(key, name, *, system="")` | a new game: `key` a unique slug, `name` at most `GAME_NAME_MAX_LENGTH` (128) characters, `system` the plugin id of its game system or blank |
| `update_game(game, *, name=None, public_view=None)` | renames a game or lets everyone watch its tables as viewers. `None` leaves a field as it is, an invalid name raises `ValidationError` and leaves the game as it was. Open pages show the new name in their title on the next load. Viewers already at a table that is no longer public lose it at their next heartbeat, within about a minute |
| `archive_game(game)` | archives a game (`Game.archived_at`): its table pages say only that it is archived, to whoever the host lets in, its tables' requests and new sockets are refused, and its open sockets close once the transaction commits. Its tables, lock and documents stay. Archiving it again changes nothing. Since 0.9.0 |
| `restore_game(game)` | brings an archived game back, so its tables open again. Since 0.9.0 |
| `tables(games)` | the tables of a game or of several (games, their pks or a queryset of either), a `Table` queryset ordered by name |
| `source_of(obj)` | the `SourceRef` a token links, or `None` |
| `objects_with_source(ref, table=None)` | the objects that link the source `ref`, of `table` only if given, a `TableObject` queryset |
| `objects_with_sources(provider, kind=None, ids=None, *, games=None, tables=None)` | the objects that link a source of `provider`, of `kind` and with an id in `ids` only if given, of `games` or `tables` only if given, a `TableObject` queryset. Empty `ids` find nothing |
| `KIND_IMAGE`, `KIND_MAP`, `KIND_TOKEN`, `KIND_NOTE`, `KIND_PROP` | the core's kinds, bare |
| `KIND_AUDIO`, `KIND_VIDEO`, `KIND_MEASURE`, `KIND_PATH`, `KIND_MARKER`, `KIND_GMINFO`, `KIND_DIE` | the bundled plugins' kinds, `<plugin>:<name>` (`media:audio`, `dice:die`, ...) |

```python
tables = api.tables(CampaignGame.objects.filter(campaign=campaign).values("game"))
tokens = api.objects_with_source(SourceRef("campaigns", "character", str(character.pk)))
foes = api.objects_with_sources("lore", "foe", games=game)
picked = api.objects_with_sources("lore", "foe", [str(pk) for pk in foe_pks])
```

How a source is stored stays the core's, so query tokens by source only through these two
functions. `objects_with_sources` with `kind` and `ids` finds the tokens through the database's
index of sources. Without `ids`, give `games` or `tables`, so it reads only their objects. `ids`
without `kind` reads every linked object of the tables in question, so pass `kind` where you know
it.

### What a host may read { #stable-fields }

The objects these helpers and the host interface hand over are model instances. These fields are
stable for reading. Everything else on the models is private, and a host changes tables only
through the operations above.

| model (label) | stable fields |
|---|---|
| `Game` (`table.Game`) | `pk`, `key`, `name`, `system`, `created_at`, `modified_at`, `archived_at` (since 0.9.0: set while the game is archived) |
| `Table` (`table.Table`) | `pk`, `game` (`game_id`), `name`, `created_at`, `modified_at` |
| `TableObject` (`table.TableObject`) | `pk` (a UUID), `table` (`table_id`), `kind`, `name`, `x`, `y`, `width`, `height`, `hidden`, `data`, `file`, `created_by` (`created_by_id`, None for the host's own content), `created_at`, `modified_at`, `controller_ids()` |

`TableObject.controller_ids()` returns the ids of the users who control the object, sorted. It is
for reading only and costs a query per object. A host changes it with
`update_object(table, obj.pk, {"controlled_by": [user ids]})`, see [Operations](#operations).
The many-to-many field `controlled_by` behind it stays private.

`modified_at` changes when the core saves the row with `save()`. Some writes go through
`QuerySet.update()` (the `fogged` flag, for example) and leave it as it was, so it is no change log.

The deletion signals of `Table` and `TableObject` (`pre_delete`, `post_delete`) are stable, so a
host can connect to them with the label as sender (`sender="table.TableObject"`). Save signals are
not: the core writes some fields with `QuerySet.update()`, which sends none. A link row with
`on_delete=CASCADE` usually needs no signal at all.

A deleted table takes its cloth image along and a deleted object its file, however the row goes
(`delete_object`, a cascade from its game, the admin, or a host's own `QuerySet.delete()`, such as
`api.tables(game).delete()`), once the transaction commits. Copies made by `clone_table` or by a
client's duplicate own their files.

## Keeping tables in step with the host { #sync }

| function | what it does |
|---|---|
| `sync_source(ref, values, *, keys=None, for_table=None, dry_run=False)` | writes `values` into the data of every token that links `ref`. A `None` value removes the key. See below |
| `rename_source(ref, name, *, old=None)` | the source is called `name` now: every token that links `ref` takes the name (since API 1.2.0). See below |
| `source_removed(ref)` | the source is gone: its tokens lose the link and keep their last data. A plugin's data policy with `when` [no longer covers them](../../integrating/host-plugins.md#secrets). Tokens no player owns any more go into the fog where it is unexplored |
| `repoint_sources(mapping, tables=None)` | points the tokens of each old `SourceRef` in `mapping` to its new one (`None` unlinks), on `tables` only if given. The tokens keep their data, so call `sync_source` when the new source mirrors other values. A token whose owners change goes into or out of the fog |
| `object_changed(obj)` | sends the object again after something the host shows of it changed: a name, a picture, the owners or a note's text from `TableHost.note_text`. After an owner change the token goes into or out of the fog, so call it for every token of a record whose owners changed |
| `members_changed(table)` | tells the table's clients that its members changed |
| `clone_table(table, to_game, remap=None, keep=None, *, name=None, created_by=None, object_map=None)` | copies a table with its objects into another game |
| `table_lock(table)` | holds the table's lock until the transaction ends (SPEC §5.7) |
| `snapshot(table, as_role)` and `shape_objects(table, objects, for_gm)` | the table as a role would receive it, for pages that only show it |
| `broadcast_roll(table, result, user=None, *, name=None, header="", description="", token=None, actor=None, record=False, batch=None, initiative=False)`, `roll_log_entry(message, token=None)` | a roll made outside the table, and its log entry. `batch` (a short text) groups the rolls of one request in the dice tray, `initiative=True` marks an initiative roll |
| `broadcast_game_roll(game, result, user=None, *, name=None, header="", description="", actor=None, record=False, batch=None, initiative=False, tables=None, tokens=None)` | one roll at every table of a game, or at `tables` of it: one message with one `roll_id`, so each table's dice log shows it once. Returns the roll's log entry. See below |
| `show(game, showcase)` | a showcase on every table of a game |
| `people(table)`, `tables_with_people(game)`, `user_at_any_table(user, tables)` | who sits at which table now, and whether a user (or user id) has one of the tables (tables, pks or a queryset) open |
| `place_free(table, x, y, width, height, layers=None)` | room for a new object |
| `save_file(...)`, `remove_files_on_error()` | storing files with the core's rollback rules |

Their docstrings in `taflor_server/api.py` give the details.

A host may call several of these functions in one transaction. Each takes the table's lock
(`table_lock`) before it locks a row, as the socket does, so a player's change that comes in
between waits for the host's commit. A transaction that touches several tables takes their locks
in pk order: call `table_lock` for each of them first, lowest pk first. Otherwise two such
transactions can deadlock each other.

`object_changed` reads the token where it stands now, so the host's instance may be older than a
move. For a linked token it works out the fog around it, which costs one query per call.

A host whose game has several tables (a campaign's tables, say) shows a roll from a character
sheet with `broadcast_game_roll`, not with one `broadcast_roll` per table. Per-table calls give
each table its own `roll_id`, so a dice log can show the same roll twice until the page loads
again. The game form sends one message to every table of the game, whether anyone is there or
not, since all of them read the same history:

- On each table the dice land on a token that links `actor`. `tokens` (`{table id: object id}`)
  names the one for a table, so a roll from a foe's panel lands on "Wolf 4", not "Wolf 1". A named
  object that isn't a token of `actor` on that table is ignored. Without a name the core takes a
  visible token if there is one. Once
  that token is hidden from the players at any of the tables, the players of every table without
  a visible token of `actor` get the roll without token, roller, actor, colour and `ext`, as
  `broadcast_roll` does for a hidden token. That includes tables where `actor` has no token at
  all. The game masters get all of it.
- It returns the roll's log entry. The entry is `hidden` when the token is hidden on any of the
  tables, so the history keeps the roller from every table's players.
- With `record=True` the core calls `RollLog.record` once, with the first table by name as
  `table`. Without, a host that logs rolls itself stores the returned entry as given.
- A game without tables shows and records nothing.

The core keeps what it resolved of a source for `TABLE_SOURCE_CACHE_SECONDS` (see
[Settings](host.md#settings)), and these functions are how it learns of a change sooner. A token's
starting `data` is read only when the token is created or copied: from the provider's optional
`initial_data(table, ref)` (since 0.7.1, see [Token sources](host.md#token-sources)), else from
`SourceRecord.data`. A later change of the source reaches existing tokens through `sync_source`.

`sync_source` takes three optional arguments for hosts whose tables show a source differently:

- `keys` limits the write to those keys. A key of `values` that a token's data lacks is filled in
  all the same, since a missing key is no value someone set by hand.
- `for_table(table, values)` returns the values that one table's tokens get. It is called once per
  table and may drop a key (the table keeps its own value) or set it to `None` (the table shows
  none).
- `dry_run=True` returns the tokens that would change and changes nothing: no lock, no write, no
  broadcast.

A sync writes all the tokens it changes with one `UPDATE`, however many tables link the source.

```python
def for_table(table, values):
    if is_master_table(table):
        return {key: values[key] for key in ("conditions",) if key in values}
    return values


api.sync_source(ref, {"health": 3, "conditions": ["prone"]}, for_table=for_table)
```

A token's name is its own, copied from the record when the token is placed, so a source's new
name doesn't reach it through the record. `rename_source(ref, name, old=old_name)` writes it, with
one `UPDATE` for all tokens of `ref`, and sends them again:

- A token numbered after the old name keeps its number: "Ghoul 3" becomes "Ghast 3". Without
  `old` only a token numbered after `name` already keeps its name.
- Every other token gets `name`, a name the GM gave it by hand included. The source's name wins,
  and a token renamed by hand keeps its own name until the source is renamed again.

It forgets the cached record of `ref` too, so a host calls it instead of `object_changed` for a new
name. The `docs` provider and the standalone characters call it when an actor or a character is
renamed.

## Declarative dice { #spec-dice }

A system plugin's `dice` field is a declarative dice spec (SPEC §8.5), and `DefaultHost.dice_system`
rolls it with a `SpecSystem`. A host that wants a spec's dice with a rule of its own subclasses
`SpecSystem` and returns its instance from `dice_system`. A subclass keeps what a spec system
gives the table: the roll field checks a roll in the browser before it is sent, which it can't do
for a dice system of its own. Since 1.1.0.

| name | what |
|---|---|
| `SpecSystem(system_id, spec)` | a `DiceSystem` ([Host interface](host.md#dice)) with `id` `system_id` that rolls by `spec`, a dict as in a manifest's `dice` (`{}` for the plain rolls with the spec's grammar) |
| `SpecSystem.parse(expression)` | the `SpecPlan` of `expression`: one dice term with `!`, `khK`/`klK` and `>=T`, then whole-number modifiers, or `@<name>` for one of the spec's named rolls. `ValueError` for anything else |
| `SpecSystem.evaluate(plan, context, rng)` | rolls `plan` with `rng`. The `RollResult` has the spec's `classes` and `summary` for the total, and `detail["dropped"]` lists the faces that `kh`/`kl` left out. It reads nothing of `context` |
| `SpecSystem.classes(total)`, `SpecSystem.summary(total)` | the names of the spec's classes whose range holds `total`, and the label of the first that has one |
| `SpecSystem.initiative(record, token)` | the source record's `initiative`, else the spec's `initiative` expression, else `None` |
| `SpecPlan` | a parsed roll, frozen: `expression`, `count`, `sides`, `explode`, `keep` (`"h"`, `"l"` or `None`), `keep_count`, `target` (`None` without a success count), `modifier` |

A subclass overrides `evaluate` or `initiative` and calls `super()`. The standalone server's
characters do that to mark a single d20 ([A dice system](../../integrating/dice.md#standalone)).

## Signals { #signals }

`objects_duplicated` is sent when a client duplicates objects (`object.duplicate`). It arrives
inside the transaction, once the copies are saved, with `table`, `copies` (a list of
`(original, copy)` pairs in the order the client asked for) and `user`. A host copies its own
links to the originals there. A receiver that raises rolls the whole duplicate back. To refuse a
copy, raise `ProtocolError` with a text for the user: any other exception reaches the client as
an invalid message.

```python
@receiver(api.objects_duplicated)
def copy_handout_links(sender, table, copies, **kwargs):
    links = {link.table_object_id: link for link in HandoutLink.objects.filter(
        table_object__in=[original for original, _copy in copies])}
    HandoutLink.objects.bulk_create(
        HandoutLink(table_object=copy, handout=links[original.pk].handout)
        for original, copy in copies if original.pk in links
    )
```

`clone_table` needs no signal: its `object_map` gives the copies.

## Registries (`api.registry`) { #registry }

A server extension registers what it adds in its `AppConfig.ready`, and names itself in every
call with `extension="<id>"` (since 1.0.0). The rules on conflicts, inactive extensions and the
games an extension counts in are on [Server extensions](../server-extensions.md#registries).
`api.registry` also exports `DataKeyPolicy` and `Capability`, and `token_providers_for(table,
host=None)` and `library_providers_for(table, host=None)`: a table's providers, the host's
followed by those of the extensions enabled for its game (`host` defaults to the configured host).
`api.extension_enabled(table, extension_id)` says whether an extension counts in a table's game:
it is active, and the game has the plugin its descriptor names, if it names one (since 1.0.0).

| registry | call | what it takes |
|---|---|---|
| `object_kinds` | `register(kind, spec=None, *, schema, clean=None, extension)` | the server half of the kind `<id>:<name>`. `spec` has the fields of a manifest's `contributes.objectKinds` entry but `dataSchema`: `layer`, `unit`, `minSize`, `maxSize`, `fixedSize`, `carriedByMaps`, `defaults` and `playerFields` ([Manifest](manifest.md)). `schema` is the JSON Schema of `data`, with the bounds of a plugin's `dataSchema`. `clean(patch, obj)` runs after the schema check on a new object (`obj` None) and on every change, so it reads the types the schema promises. It returns the patch and refuses with `ProtocolError`. Data it changes is checked again. For the kind of the extension's plugin, it replaces the manifest's entry on the server |
| `object_shape` | `register(function, *, extension)` | `function(obj, for_gm)` returns what goes under `meta.<id>` of the object's shape for the game master or for players, or None. One per extension. The answer is cached with the host's `meta` and forgotten by `object_changed` and `sync_source`. A function that raises leaves its part out and is logged |
| `data_policies` | `register(*policies, extension)` | `DataKeyPolicy` objects for the extension's kinds or for keys it adds to other kinds. A key the core has a policy for is refused, and so is `ext` |
| `capabilities` | `register(capability, *, extension)` | a `Capability` named `<id>.<name>`, with the message types it gates and the kinds a table without it doesn't create. Whether a table offers it is the host's `table_capabilities` |
| `doc_kinds` | `register(entry, *, creator=None, extension)` | an `api.docs.KindDoc` for one of the extension's kinds, and an `api.docs.Creator` subclass of the same kind when the documents may create its objects |
| `token_providers` | `register(provider, *, extension)` | a `TokenSourceProvider` ([Host interface](host.md)). A table lists the host's providers first, then those of the extensions enabled for its game. A provider whose id the host's list has is left out of that table's list and logged once. The core finds a provider through `DefaultHost.token_provider` and `resolve`, so a host that overrides them looks the provider up in `token_providers_for(table, self)` (since 1.0.0), the merged list |
| `library_providers` | `register(provider, *, extension)` | a `LibraryProvider`, merged after the host's in the same way: `library_providers_for(table, self)` |
| `dice_systems` | `register(system, *, extension)` | a `DiceSystem`, the Python form of a system plugin's dice: only from an extension whose descriptor names a plugin of kind `system`, one per plugin. `DefaultHost.dice_system` gives it in place of the plugin's declarative `dice` for a game whose `Game.system` is that plugin. A host that overrides `dice_system` keeps its own, one that falls back to `super()` gets it |
| `messages` | `register(message_type, handler=None, *, mode="command", roles, schema, to=None, rate=None, extension)` | a namespaced message `x.<id>.<name>` (SPEC §6.6). A `command` takes `handler(message)`, which gets an `api.registry.Message` (`type`, `payload`, `table`, `user`, `role`), runs in one transaction, returns a JSON reply of at most 64 KiB or None, and refuses with `ProtocolError`. A refusal or an exception rolls back what the handler changed. `get_object` gives hidden objects too, so a handler checks what the sender may see: for a `role` other than `gm`, an object with `hidden_from_players` (hidden, in unexplored fog or GM info) is refused with `object.unknown`, as the socket does. A `relay` takes `to` (`all`, `gm` or `others`) and no handler. `query` is planned for a later 1.x release. `roles` lists `gm`, `player` and `viewer`, `schema` is a JSON Schema or the path of one in the extension's app folder, `rate` is `"<n>/s"` or `"<n>/m"` (default 10 a second) |
| `auth_methods` | `register(method, *, extension)` | a login method with `id` (`<id>:<name>`) and `label`, and the rest of the `AuthMethod` interface. The slot holds it. The prefixes `oidc`, `password`, `game-account` and `host-session` belong to the host and are refused. On a standalone instance the method is off until `auth.methods` lists it (the *Users* screen switches it). Its `urls()` are mounted at `/auth/<id>/` at the start, and they answer 404 while the method is off. Once it is on, the login and invite pages offer it, and `login_url(request, next)` gets the page to return to |

Each call returns what it registered, or None when it left it out.

## Listener hooks (`api.hooks`) { #hooks }

The listener hooks are Django signals. Connect a receiver in an app's `ready`. Each is sent once
the transaction that made the change commits, never before, and a receiver can't change or stop
anything. A receiver that raises is logged, and the others still run. They come from every game:
an extension with a `plugin` checks `api.extension_enabled(table, "<id>")` first. The catalogue with every
argument is `server-hooks.json` in `@taflor/protocol`.

```python
from django.dispatch import receiver

from taflor_server import api


@receiver(api.hooks.object_changed)
def count_moves(sender, obj, table_id, fields, **kwargs):
    ...
```

| hook | when | arguments |
|---|---|---|
| `table_created` | a table was created, also by a clone or an import | `table` |
| `table_deleted` | a table was deleted | `table_id`, `game_id` |
| `object_created` | an object was created, one signal per object when many come at once | `obj`, `table_id` |
| `object_changed` | an object was saved. Not for a preview, and not for a change only of `fogged` or `unfit`, which the server derives | `obj`, `table_id`, `fields` (the saved fields, or None for all) |
| `object_deleted` | an object was deleted, also with its table | `object_id`, `table_id`, `kind` |
| `combat_changed` | the combat tracker of a table changed | `table` |
| `roll_recorded` | a roll was kept in the game's roll log | `table`, `user`, `actor`, `result`, `entry`, `visibility` |
| `doc_changed` | a document of the store was created, changed, deleted or given other access | `document`, `action`, `deleted` |
| `member_joined` | a logged-in user opened their first socket at a table | `table`, `user` |

The receivers run in the request or the socket that made the change, after the commit, so a slow
one slows that request. Keep them short and hand longer work to a queue.

`objects_duplicated` ([Signals](#signals)) is a signal of its own: it runs inside the transaction
and can refuse the copy.

## Table documents (`api.docs`) { #docs }

`api.docs` serves a table, its object list and each object as Markdown documents, for a host's MCP
server or another agent tool. The document store of system plugins is another layer,
`api.documents`, in [The document API](documents.md). Only the table's game master reads and
writes the table documents: a player or a viewer gets `PermissionDenied`, anyone else `Http404`.
Writes go through the operations above.

### Mounting { #docs-mounting }

A document is a class built as `DocClass(ctx, **route_kwargs)`, where `ctx` needs a `user`. It has
`read()`, which returns the Markdown, `write(fields)`, which returns the path the answer names,
and `delete()`. It raises only Django's `Http404`, `PermissionDenied` and `ValidationError`, and
the host's MCP turns those into its own errors. `api.docs.urlpatterns` holds the routes:

| route | name | document |
|---|---|---|
| `tables/<int:table>.md` | `table` | `TableDoc`: the settings, the grid and an overview of the objects. Writing it changes the settings |
| `tables/<int:table>/objects/index.md` | `table-objects` | `ObjectsIndex`: every object by kind, and in its intro how to create each kind. Writing it creates an object |
| `tables/<int:table>/objects/<uuid:id>.md` | `table-object` | `ObjectDoc`: one object with its data. Writing it changes the object, deleting it removes the object |

```python
# myhost/documents.py, the host's document router
from types import SimpleNamespace

from django.urls import path, resolve

from taflor_server import api

urlpatterns = [path("campaigns/<slug:slug>.md", CampaignDoc, name="campaign"), *api.docs.urlpatterns]


def read(user, doc_path):
    match = resolve(f"/{doc_path}", urlconf="myhost.documents")
    return match.func(SimpleNamespace(user=user), **match.kwargs).read()
```

Register what the host adds in an app's `ready()`, before its urlconf copies `urlpatterns`.

### What a host adds { #docs-hooks }

| name | what it does |
|---|---|
| `set_host(doc_host)` | sets the host's `DocHost`. `None` restores the default |
| `register_kind(KindDoc(kind, title, data_keys, ...))` | what the documents know about a kind: its section in the object list, the `data` keys an object write may change, its summary line, extra checks and `Action` fields such as `roll`. A kind registered twice raises |
| `register_creator(CreatorClass, *, replace=False)` | a kind the object list creates. `replace=True` takes the place of a core creator, for example an image creator with more fields |
| `register_document(route, DocClass, name)` | one more document below `tables/`. The table and its object list link a document named `table-sources` as `sources` |

A `DocHost` has these methods. A host without one gets `DefaultDocHost`, which adds nothing:

| method | what it gives | default |
|---|---|---|
| `table_frontmatter(table, ctx)` | more frontmatter keys of the table document, after `editable` and `fields`, such as links to the host's records. A key the core writes too is replaced, a `None` value is left out | `{}` |
| `table_owner(table)` | whose table it is, for "Virtual table of the <owner>, N objects." | `game <name>` |
| `object_frontmatter(obj, ctx)` | more frontmatter keys of an object document | `{}` |
| `absolute_url(url)` | a URL of the site as the documents show it | the URL unchanged |
| `upload_hint(kind)` | what to do instead of writing a map, image, audio or video to the object list: the host's upload | a sentence saying the kind comes from an uploaded file |

### Helpers for a host's creators and documents { #docs-helpers }

A creator that `register_creator` adds parses its `position` with `parse_position(value)`. Two
functions then say what lies under that position, as the table's drop sees it, for example
to size a token or a prop to the grid of the map it lands on:

| function | what it gives |
|---|---|
| `grid_under(table, position)` | the cell size in px of the battlemap the position lands on: the map named by `on`, else the topmost gridded map under the corner. `None` without such a map, and for `auto` and `near`, which find their spot only when the object is placed |
| `spot(table, position)` | the table point the position lands on as `(x, y)`: the centre of the map cell for `on`, else the corner. `None` for `auto` and `near` |

`table_props(table)` lists the props a table offers, as the prop creator accepts them: a list of
`{"identifier", "name"}` in library order, each name in the active language and on one line, as
the documents write names (imported props carry their source's titles). These are the
active props the host lets the table have (`TableHost.table_props`, for example the props of the
game's world), so a host's sources document can list the values a writer may give as `prop`. It
checks no role, so the host calls it after `gm_table(user, table_pk)`, as its documents do.

```python
table = api.docs.gm_table(ctx.user, table_pk)
lines = [f"* `{prop['identifier']}`: {prop['name']}" for prop in api.docs.table_props(table)]
```

### Uploads { #docs-uploads }

Maps, images, audio and video come from a file, so writing the object list refuses them with the
host's `upload_hint`. The host serves the upload itself:

1. Its view checks the game master with `api.docs.gm_table(user, table_pk)` and the fields with
   `api.docs.check_upload(table, fields)`, then signs the fields.
2. When the file arrives, it calls `api.docs.upload(table, user, fields, file, filename)` inside
   `api.remove_files_on_error()` and `transaction.atomic()`. That checks the fields again, places
   the object and returns it.

`api.max_upload_bytes()`, `api.MAX_IMAGE_SIDE` and `api.DEFAULT_SIZES` size its form.

A secret file needs `hidden: true` in its fields, or `hidden=True` in `api.create_file_object`, so
that players never get the object or its file's URL. Hiding the object later doesn't take back a URL
the players already have, because the file is served to whoever knows its address.

On the table, a game master can choose *Hide from players* in the upload dialog. The dialog only
opens where a library of the table can keep content (`LibraryProvider.keep_kinds`). Without one,
chosen, dropped and pasted files go up at once and are visible, so such a host offers hidden files
through its own code with `api.create_file_object(..., hidden=True)`.

#### A host's own file creator { #docs-file-creators }

A host that keeps more of an upload, such as a handout of its plot, subclasses a file creator and
registers it in the core's place: `register_creator(MyImageCreator, replace=True)`. The creators
are `api.docs.ImageCreator`, `MapCreator` (an image on the map layer, with `columns`, `grid` and
`fog`), `AudioCreator` and `VideoCreator`, on `FileCreator` and `MediaCreator`. `upload` runs a
creator's methods in this order, and a subclass overrides them and calls `super()` for the
core's checks:

| member | what it is |
|---|---|
| `kind`, `description`, `layer` | the kind it creates, its text in the object list, the layer of the new object. Keep the core's `kind` to replace its creator |
| `fields` | the creator's own fields, `{name: hint}`, besides the common ones (`name`, `position`, `hidden`, `locked`, `layer`). The object list shows the hints, and a field that isn't named here is refused. Each file creator's `fields` is a property, so a subclass extends it as `{**super().fields, ...}` |
| `required` | the names of the own fields a writer must give, refused as "required" when missing. The core's file creators require none |
| `clean(own)` | the own fields the writer gave, checked and converted. Returns them, raises a `ValidationError`. It runs in `check_upload` before the host signs and again in `upload` |
| `prepare(file)` | the uploaded file (a Django `File`) as `(content, content_type, width, height)`: a file or bytes for `api.create_file_object`, its MIME type and the object's natural size in px. `ImageCreator.prepare` checks the image, turns it upright and scales it to at most `api.MAX_IMAGE_SIDE` on its longest side. It raises a `ValidationError` or `UploadError` for a wrong file, and `upload` answers both as a `ValidationError` |
| `box_size(table, own, width, height)` | the object's size from the natural size and the cleaned fields, such as `width` or `columns` |
| `data(table, own)` | the object's `data` besides what the kind always gets, such as a map's grid and fog |

`intro`, `size` and `create` answer the object list with the host's `upload_hint` and stay as
they are. Anything the host keeps besides the object, it builds itself from the object `upload`
returns and the fields it signed.

```python
class HandoutImageCreator(api.docs.ImageCreator):
    @property
    def fields(self):
        return {**super().fields, "handout": "true also keeps the picture as a handout of the plot."}

    def clean(self, own):
        own = super().clean(own)
        if not isinstance(own.get("handout", False), bool):
            raise ValidationError("handout: expected true or false")
        return own


api.docs.register_creator(HandoutImageCreator, replace=True)
```

### Texts for the host's documents { #docs-texts }

`tables_index(title, tables, intro)` builds a host's list of tables, and
`create_table(game, fields, user, default_name)` creates a table when that list is written. It
checks no role, so the host first checks that the user may add a table to the game.
`tables_line`, `TABLE_HOLDS`, `DICE_HELP` and `PROMPT_NOTES` are the sentences a host's campaign
documents and prompts share with the table documents.

Players name the objects they control. The documents write every name on one line: control
characters and line breaks become spaces, so a name can't add a heading or an entry to the game
master's documents.

## Pages without a socket { #offline-pages }

A preview (a table shown to someone who only looks) and a sandbox (a table that lives in the
browser) are host pages whose config the core can't build from a connection. Two functions build
it, so the host imports nothing private. Each config is what `readPage()` reads from the page's
`#table-config` element.

`offline_config(user=None, *, skin="", labels=None)` gives the core's part:

| key | what |
|---|---|
| `labels` | the table's texts, with `labels` over them (the offline status text, for example) |
| `plugins` | the plugin lock, as the table page has it |
| `props` | every active prop |
| `prefs`, `dice_prefs` | `user`'s preferences, the defaults for an anonymous visitor |
| `max_upload_mb`, `host_id`, `debug` | as on the table page |
| `theme` | `{"skin": skin}`: a `skins` entry (`<plugin>:<name>`), `""` for the core's look |

A sandbox adds its scene (`table`, `me`, `objects`, `views`, `sources`, `players`, `looks`, `roll`
and the rest that `static/table/js/sandbox/main.js` reads) and passes its skin. The templates
around these configs, with the elements the scripts look for, are in
[Preview and sandbox pages](../../integrating/preview-pages.md).

`note_html(text)` (since API 1.3.0) turns a note's or GM info's text, the table's Markdown, into
the cleaned HTML the table shows, `""` for none. It is the `html` that `snapshot` and the table's
messages send with these objects. The objects of a sandbox's scene reach the page without the
server, so the host fills their `html` with it:

```python
html = api.note_html(text)
note = {"id": "tide", "kind": api.KIND_NOTE, "data": {"text": text}, "html": html, ...}
```

`preview_config(request, table, *, portrait_url=None, skin=None, labels=None)` gives the whole
config of `static/table/js/preview/main.js`: `offline_config` with the table as its game master
would receive it (`table`, `capabilities`, every object, hidden ones and GM info included), the
table's `props`, `looks` and `gm_user_ids`, the visitor's own `saved_views`, `portrait_url` (a host
endpoint with `{id}`) and `me` as nobody at the table (role `preview`). `looks` leaves out the
table's other game masters.

The config holds everything the game master sees: hidden objects, what lies in fog, GM info and
the host's GM-only `meta`. Call it only for visitors who may see all of that, such as a plot's
staff or someone who accepted its spoilers. The page's spoiler switch hides it only on screen.

The skin is the table page's (`TableHost.page_config`'s `host.theme.skin`, checked as for the
table page) unless `skin` is given. Pass `skin` when the host knows it, so its `page_config`
doesn't run for a visitor who isn't at the table.

```python
config = api.preview_config(
    request,
    table,
    portrait_url=reverse("plots:preview_portrait", kwargs={"pk": table.pk, "object_id": "0"}).replace("/0/", "/{id}/"),
    labels={"status.offline": pgettext("table", "Preview")},
)
```
