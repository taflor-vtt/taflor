"""The signals of the install pipeline.

``official_index_accepted`` is sent each time the instance accepts the signed official index
(SPEC §10.12, ``installs.catalogues.load``), after its statuses are stored and the plugin
switch-offs applied. Keyword arguments: ``index``, the parsed index, and ``statuses``, its
``catalogues.Status`` list of every kind. The server extensions (RG-2) check their installed
versions against it. A receiver that raises is logged and doesn't stop the others.
"""

from django.dispatch import Signal

official_index_accepted = Signal()
