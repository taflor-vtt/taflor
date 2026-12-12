"""Keeping the tables in step with the characters.

The core caches what it resolved of a source (``TABLE_SOURCE_CACHE_SECONDS``),
and these calls tell it of a change sooner:

- ``values_changed``: health or condition changed, so every token of the
  character gets them (``api.sync_source``). ``values_changed_on_commit``
  does it after the change's transaction, for a change made under the
  character's lock, and reads the values under the tables' locks.
- ``renamed``: the name changed, so every token takes it
  (``api.rename_source``): "Goblin 3" becomes "Orc 3", any other name the
  new one, a name the GM gave a token by hand included.
- ``shown_changed``: the name, the picture or the owner changed, so every
  token is sent again (``api.object_changed``), and the GM's NPC marks follow.
- ``removed``: the character is gone, its tokens keep their last data
  (``api.source_removed``).

The GM's ``meta`` of an NPC token comes from ``npc_ids``, one query per table
that the cache keeps, so a cold table costs no query per token (§4.1).
"""

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Subquery

from taflor_server import api
from taflor_server.models import Table
from taflor_server.standalone.characters.models import Character


# --8<-- [start:mirrored]
def mirrored(character):
    """The token data the character keeps equal on every token: health,
    and the condition (None removes it, so a token without one has no key)."""
    return {
        "health": {"value": character.health, "max": character.health_max},
        "condition": character.condition or None,
    }


def values_changed(character):
    """Health or condition changed: every token of the character follows."""
    return api.sync_source(character.ref, mirrored(character))


# --8<-- [end:mirrored]


# --8<-- [start:after_commit]
def values_changed_on_commit(character_id):
    """Health or condition of the character ``character_id`` changed in this
    transaction: its tokens follow once it commits (``sync_stored``).

    After the commit, because a change from the table holds the tables'
    locks and then locks the character: syncing under the character's lock
    would take them the other way round and could deadlock with it."""
    after_commit(lambda: sync_stored(character_id))


def sync_stored(character_id):
    """Every token of the character ``character_id`` gets the values stored
    now. The row is read under the locks of the tables ``api.sync_source``
    writes, taken first and in its order, so of two changes that commit
    close together the sync that writes last has read the later values. A
    plain read, no row lock, so a change from the table (table locks, then
    the character's row) never waits for it the other way round."""
    ref = Character(pk=character_id).ref
    with transaction.atomic():
        tables = Table.objects.filter(
            pk__in=api.objects_with_source(ref).values("table_id")
        ).order_by("pk")
        for table in tables:
            api.table_lock(table)
        character = Character.objects.filter(pk=character_id).first()
        if character is not None:
            values_changed(character)


def after_commit(send):
    """Run ``send`` once the transaction commits. The change is saved by
    then, so a failing sync is logged (``robust``) and the request answers
    as usual: the row is the truth, and the tokens catch up with the next
    change of the character."""
    transaction.on_commit(send, robust=True)


# --8<-- [end:after_commit]


# --8<-- [start:shown_changed]
def renamed(character, old_name):
    """The character was called ``old_name`` and is ``character.name`` now:
    its tokens take the new name and are sent again. A token numbered after
    the old name keeps its number."""
    return api.rename_source(character.ref, character.name, old=old_name)


def shown_changed(character):
    """The name, picture or owner changed: the tokens are sent again, and the
    tables' NPC sets are read afresh."""
    forget_npcs(character.game_id)
    for token in api.objects_with_source(character.ref):
        api.object_changed(token)


def removed(ref, game_id):
    """The character ``ref`` of the game ``game_id`` was deleted: its tokens
    lose the link. Called by the pages and the admin, never from a
    ``post_delete`` receiver, so deleting a game doesn't call it once per
    character against tables that go anyway. Take ``ref`` before the delete,
    which empties the instance's pk."""
    forget_npcs(game_id)
    api.source_removed(ref)


# --8<-- [end:shown_changed]


def owner_deleted(sender, instance, **kwargs):
    """A user who plays characters is deleted (``pre_delete``): the owner
    becomes None without a page, so the tokens are sent again once it has."""
    characters = list(Character.objects.filter(owner=instance))
    if not characters:
        return

    def send():
        for character in characters:
            character.owner = None
            shown_changed(character)

    after_commit(send)


# -- the GM's NPC marks -----------------------------------------


# --8<-- [start:npc_ids]
def npc_key(table_id):
    return f"taflor_characters:npcs:{table_id}"


def npc_ids(table_id):
    """The ids (text, as in ``SourceRef.id``) of the NPCs of the game of the
    table ``table_id``: one query, then the cache's."""
    key = npc_key(table_id)
    ids = cache.get(key)
    if ids is None:
        game = Table.objects.filter(pk=table_id).values("game_id")[:1]
        ids = frozenset(
            str(pk)
            for pk in Character.objects.filter(
                game_id=Subquery(game), owner__isnull=True
            ).values_list("pk", flat=True)
        )
        cache.set(key, ids, getattr(settings, "TABLE_SOURCE_CACHE_SECONDS", 300))
    return ids


# --8<-- [end:npc_ids]


def forget_npcs(game_id):
    """Forget the NPC sets of the game's tables, now and after the commit (a
    table that reads in between would cache the old set again)."""
    keys = [npc_key(pk) for pk in api.tables([game_id]).values_list("pk", flat=True)]
    if keys:
        cache.delete_many(keys)
        after_commit(lambda: cache.delete_many(keys))
