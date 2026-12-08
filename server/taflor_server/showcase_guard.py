"""The showcase of an image object closes when players lose sight of it.

``protocol.object_showcase`` shows an image only while players see it, and
the showcase then stays in the cache for hours and goes to everyone who
joins. So once the image is hidden, goes into unexplored fog, is deleted or
gets another file, the showcase closes for everyone
(``protocol.set_showcase(table, None)``), however that happens: a save or
delete of any of the table's objects (``post_save``, ``post_delete``) and a
fog refresh (``fog.refresh_fogged``, which writes ``fogged`` without saving)
call ``recheck``. It reads the cache once and, while the showcase shows an
object, looks at that object again once the transaction commits.
"""

import functools

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from taflor_server import protocol
from taflor_server.models import Table, TableObject


@receiver(post_save, sender=TableObject, dispatch_uid="taflor-showcase-saved")
@receiver(post_delete, sender=TableObject, dispatch_uid="taflor-showcase-deleted")
def object_changed(sender, instance, **kwargs):
    recheck(instance.table_id)


def recheck(table_id):
    """Once the current transaction commits (at once without one), close the
    showcase of table ``table_id`` if it shows an image object players no
    longer see."""
    watched = protocol.showcase_object(table_id)
    if watched is not None:
        transaction.on_commit(functools.partial(_check, table_id, watched))


def _check(table_id, watched):
    # Another showcase since, or none: nothing to close.
    if protocol.showcase_object(table_id) != watched:
        return
    obj = (
        TableObject.objects.filter(pk=watched["id"], table_id=table_id)
        .select_related("table")
        .first()
    )
    if (
        obj is not None
        and obj.kind == TableObject.KIND_IMAGE
        and obj.file
        and obj.file.name == watched["file"]
        and protocol.image_shown_to_players(obj)
    ):
        return
    table = obj.table if obj is not None else Table.objects.filter(pk=table_id).first()
    if table is not None:
        protocol.set_showcase(table, None)
