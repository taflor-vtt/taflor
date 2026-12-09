"""Stored files go with their rows (parity C9).

A deleted table takes its cloth image along, a deleted object its file, a
deleted document its picture and a deleted game its cover, however the row goes: ``operations.delete_object``, a cascade from its game
or table, the admin or a host's own delete. Every copy owns its file
(``api.clone_table`` and ``object.duplicate`` store their own), so no other
row loses its file. The file is deleted once the transaction commits: a
rollback brings the row back, and it needs its file then.
"""

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from taflor_server.models import Document, Game, Table, TableObject


@receiver(post_delete, sender=Table, dispatch_uid="taflor-table-cloth")
@receiver(post_delete, sender=TableObject, dispatch_uid="taflor-object-file")
@receiver(post_delete, sender=Document, dispatch_uid="taflor-document-image")
@receiver(post_delete, sender=Game, dispatch_uid="taflor-game-cover")
def remove_deleted_files(sender, instance, using, **kwargs):
    if sender is Game:
        field_file = instance.cover
    elif sender is Table:
        field_file = instance.cloth_image
    elif sender is Document:
        field_file = instance.image
    else:
        field_file = instance.file
    if not field_file:
        return
    storage, name = field_file.storage, field_file.name
    transaction.on_commit(lambda: storage.delete(name), using=using, robust=True)
