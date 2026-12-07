"""The document store (SPEC §5.5): the records of systems that exist only as JavaScript plus
data, validated against the schemas their plugins declare, with access per reader.

Hosts and the core reach it as ``api.documents``. It is a layer of its own, apart from
``taflor_server.docs`` (``api.docs``), which shows tables as Markdown for a host's MCP.

- ``create``, ``update``, ``delete``, ``get``, ``query`` and ``set_image`` (``store``);
- ``set_access``, ``level`` and ``shape`` (``access``);
- ``on_change``: a listener for every committed change (``store.Change``);
- ``provider()``: the ``docs`` token provider (``tokens``), for a host's ``token_providers``;
- ``DocumentError``: every refusal, a ``ProtocolError`` with the protocol's code.
"""

from taflor_server.documents.access import level, set_access, shape
from taflor_server.documents.errors import DocumentError
from taflor_server.documents.store import (
    ACCESS,
    DELETED,
    UPSERTED,
    Change,
    create,
    delete,
    get,
    on_change,
    query,
    remove_listener,
    set_image,
    update,
)

# The socket fan-out and the tokens of actors listen to every committed change
# (``store.on_change``).
from taflor_server.documents import fanout  # noqa: E402, F401  isort: skip
from taflor_server.documents.tokens import provider  # noqa: E402  isort: skip

__all__ = [
    "ACCESS",
    "DELETED",
    "UPSERTED",
    "Change",
    "DocumentError",
    "create",
    "delete",
    "get",
    "level",
    "on_change",
    "provider",
    "query",
    "remove_listener",
    "set_access",
    "set_image",
    "shape",
    "update",
]
