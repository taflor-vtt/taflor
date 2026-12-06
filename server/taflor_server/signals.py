"""The signals the core sends to hosts and server extensions (``api`` exports them)."""

from django.dispatch import Signal

#: An ``object.duplicate`` copied objects of a table. Sent inside its
#: transaction once the copies are saved, with ``table``, ``copies``
#: (``[(original, copy), ...]`` in the order the client asked for) and
#: ``user`` (who copied). A host copies its own links to the originals here.
#: A receiver that raises rolls the whole duplicate back. To refuse a copy, raise
#: ``ProtocolError`` with a text for the user: anything else reaches the client
#: as an invalid message.
objects_duplicated = Signal()
