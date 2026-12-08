"""The listener hooks of the server (SPEC §9.3), as Django signals: ``api.hooks``.

A listener observes what happened once the transaction that did it commits. It can't change or
stop it. Each signal is sent with ``send_robust``: a receiver that raises is logged and the
others still run, so a server extension's bug never breaks a table. The catalogue
``server-hooks.json`` of ``@taflor/protocol`` lists every hook with its arguments
(``taflor_protocol.server_hooks()``), and a test holds the two together.

Connect a receiver with ``@receiver(api.hooks.object_changed)`` in an app's ``ready``. Every
signal also passes ``sender``, the model class of what changed (``None`` for ``member_joined``,
``roll_recorded`` and ``combat_changed``).

What sends them:

- ``table_created``, ``table_deleted``, ``object_created``, ``object_changed`` and
  ``object_deleted`` come from saving and deleting the models, so every path counts: the
  socket, ``api``, the documents, a clone, an import. Many objects created or changed at once
  (``api.create_objects``, a battlemap that carries its tokens, ``api.sync_source``) send one
  signal per object too. ``object_changed`` names the changed fields where the save did
  (``fields``, else None). A change only of ``fogged`` or ``unfit``, which the server derives,
  sends nothing.
- ``combat_changed`` after every change of a table's combat tracker.
- ``roll_recorded`` after a roll is kept in the game's roll log.
- ``doc_changed`` after a change of a document in the document store (§5.5).
- ``member_joined`` when a user opens a socket at a table and is not there yet in another one.

A signal without receivers costs one check, so the core's hot paths don't pay for hooks nobody
uses.
"""

import logging

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import Signal, receiver

from taflor_server.models import Table, TableObject

logger = logging.getLogger(__name__)

#: A table was created: ``table``.
table_created = Signal()
#: A table was deleted: ``table_id`` and ``game_id``.
table_deleted = Signal()
#: An object was created: ``obj`` and ``table_id``.
object_created = Signal()
#: An object was changed: ``obj``, ``table_id`` and ``fields`` (the field names, or None).
object_changed = Signal()
#: An object was deleted: ``object_id``, ``table_id`` and ``kind``.
object_deleted = Signal()
#: A table's combat tracker changed: ``table``.
combat_changed = Signal()
#: A roll was kept in the game's roll log: ``table``, ``user``, ``actor`` (a ``SourceRef`` or
#: None), ``result`` (a ``RollResult``), ``entry`` (the log entry) and ``visibility``.
roll_recorded = Signal()
#: A document of the store changed: ``document``, ``action`` (``upserted``, ``deleted`` or
#: ``access``) and ``deleted`` (the ids a delete took, else empty).
doc_changed = Signal()
#: A user came to a table: ``table`` and ``user``.
member_joined = Signal()

#: Every hook by its name, as the catalogue names them.
ALL = {
    "table_created": table_created,
    "table_deleted": table_deleted,
    "object_created": object_created,
    "object_changed": object_changed,
    "object_deleted": object_deleted,
    "combat_changed": combat_changed,
    "roll_recorded": roll_recorded,
    "doc_changed": doc_changed,
    "member_joined": member_joined,
}

#: Fields whose change alone sends no ``object_changed``: the server derives them.
DERIVED_FIELDS = frozenset({"fogged", "unfit"})


def _send(signal, sender, kwargs):
    for handler, result in signal.send_robust(sender, **kwargs):
        if isinstance(result, Exception):
            logger.error(
                "The receiver %s of %s failed: %r",
                getattr(handler, "__qualname__", handler),
                _name(signal),
                result,
                exc_info=(type(result), result, result.__traceback__),
            )


def _name(signal):
    return next((name for name, each in ALL.items() if each is signal), "a hook")


def send(signal, sender=None, **kwargs):
    """Send ``signal`` once the current transaction commits (at once outside of one), if it
    has receivers."""
    if signal.has_listeners(sender):
        transaction.on_commit(lambda: _send(signal, sender, kwargs))


def objects_created(objects):
    """``object_created`` for objects saved together (``bulk_create`` sends no
    ``post_save``)."""
    if object_created.has_listeners():
        for obj in objects:
            send(object_created, type(obj), obj=obj, table_id=obj.table_id)


def objects_changed(objects, fields):
    """``object_changed`` for objects saved together (``bulk_update``)."""
    if object_changed.has_listeners() and not set(fields) <= DERIVED_FIELDS | {
        "modified_at"
    }:
        for obj in objects:
            send(
                object_changed, type(obj), obj=obj, table_id=obj.table_id, fields=fields
            )


@receiver(post_save, sender=Table, dispatch_uid="taflor-hook-table-saved")
def _table_saved(sender, instance, created, **kwargs):
    if created:
        send(table_created, sender, table=instance)


@receiver(post_delete, sender=Table, dispatch_uid="taflor-hook-table-deleted")
def _table_gone(sender, instance, **kwargs):
    send(table_deleted, sender, table_id=instance.pk, game_id=instance.game_id)


@receiver(post_save, sender=TableObject, dispatch_uid="taflor-hook-object-saved")
def _object_saved(sender, instance, created, update_fields=None, **kwargs):
    if created:
        send(object_created, sender, obj=instance, table_id=instance.table_id)
        return
    fields = sorted(update_fields) if update_fields else None
    if fields is not None and set(fields) <= DERIVED_FIELDS | {"modified_at"}:
        return
    send(
        object_changed, sender, obj=instance, table_id=instance.table_id, fields=fields
    )


@receiver(post_delete, sender=TableObject, dispatch_uid="taflor-hook-object-deleted")
def _object_gone(sender, instance, **kwargs):
    send(
        object_deleted,
        sender,
        object_id=instance.pk,
        table_id=instance.table_id,
        kind=instance.kind,
    )


def _store_changed(change):
    if doc_changed.has_listeners():
        _send(
            doc_changed,
            type(change.document),
            {
                "document": change.document,
                "action": change.action,
                "deleted": list(change.deleted or ()),
            },
        )


def connect_store():
    """Send ``doc_changed`` for the document store's committed changes (its listeners run
    after the commit already). Called once, by the core's ``ready``."""
    from taflor_server.documents import store

    store.remove_listener(_store_changed)
    store.on_change(_store_changed)
