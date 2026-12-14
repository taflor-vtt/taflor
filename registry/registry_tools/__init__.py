"""The registry's checks of an archive: Taflor's install validator and fetcher (``validate``,
``fetch``), which came from the package ``registry`` of taflor/registry.

Importing a module has no side effects. ``validate`` and ``fetch`` use taflor-server, which needs
Django: they configure it on first use, unless the caller (the service) has configured it
already.
"""

#: The largest archive the registry lists (SPEC §10.12).
MAX_SIZE = 20 * 1000 * 1000
