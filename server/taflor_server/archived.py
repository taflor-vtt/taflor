"""Archived games (``Game.archived_at``, ``api.archive_game``) at their tables.

One rule for every way into a table: ``role_at`` is the host's role (``role_for``), and
``ROLE_DENIED`` for a table of an archived game. The table's HTTP endpoints and the socket's
connect go by it. The table page asks the host first and shows the archived page only to
someone the host lets in, so nobody else learns that the game is archived. ``close_tables``
ends the sockets that are open when the game is archived.

The documents of the host's MCP (``docs``) and the plugin files (``installs.serve``) still
answer: they read what the game keeps, and change nothing at its tables.
"""

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from taflor_server.host import ROLE_DENIED, get_host
from taflor_server.models import Table

#: The channel event that closes a socket of an archived game (``TableConsumer.table_archived``).
ARCHIVED_EVENT = "table.archived"
#: The channel event that closes a socket of a deleted table (``TableConsumer.table_deleted``).
DELETED_EVENT = "table.deleted"


def is_archived(table):
    """Whether ``table``'s game is archived."""
    return table.game.archived_at is not None


def role_at(table, user, host=None):
    """``user``'s role at ``table``: the host's, or ``ROLE_DENIED`` while its game is
    archived."""
    if is_archived(table):
        return ROLE_DENIED
    return (host or get_host()).role_for(table, user)


def close_tables(game):
    """Close every open socket of ``game``'s tables, as access ended (4403)."""
    layer = get_channel_layer()
    if layer is None:
        return
    send = async_to_sync(layer.group_send)
    for table in Table.objects.filter(game=game).only("pk"):
        for group in (table.gm_group, table.players_group):
            send(group, {"type": ARCHIVED_EVENT})


def close_deleted(groups):
    """Close every open socket in ``groups`` (a deleted table's ``gm_group`` and
    ``players_group``, taken before the delete), as access ended (4403)."""
    layer = get_channel_layer()
    if layer is None:
        return
    send = async_to_sync(layer.group_send)
    for group in groups:
        send(group, {"type": DELETED_EVENT})
