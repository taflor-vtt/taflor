"""The host's part of the table documents (``DocHost``).

A host sets its own once, when its app is ready (``api.docs.set_host``). It is
not part of ``TableHost``: a host without one serves the documents with the
defaults below, which add nothing.
"""

from typing import Protocol


class DocHost(Protocol):
    def table_frontmatter(self, table, ctx) -> dict:
        """More frontmatter keys of the table document (links to the host's
        records, ``master``); a key the core writes too is replaced, a None
        value leaves it out."""
        ...

    def table_owner(self, table) -> str:
        """Whose table it is, for "Virtual table of the <owner>, N objects."."""
        ...

    def object_frontmatter(self, obj, ctx) -> dict:
        """More frontmatter keys of an object document (what the host keeps of it)."""
        ...

    def absolute_url(self, url: str) -> str:
        """A URL of the site as documents show it (``resource``, ``url``)."""
        ...

    def upload_hint(self, kind: str) -> str:
        """What a writer of the object list does instead to add a ``kind`` made
        from a file (map, image, audio, video): the host's upload."""
        ...


class DefaultDocHost:
    """What a Taflor without a host's documents serves."""

    def table_frontmatter(self, table, ctx):
        return {}

    def table_owner(self, table):
        return f"game {table.game.name}"

    def object_frontmatter(self, obj, ctx):
        return {}

    def absolute_url(self, url):
        return url

    def upload_hint(self, kind):
        return "Writing this list doesn't create one: it is made from an uploaded file."


_host = DefaultDocHost()


def set_host(host):
    """Use ``host`` (a ``DocHost``) for the table documents; None restores the default."""
    global _host
    _host = host if host is not None else DefaultDocHost()


def get_doc_host():
    return _host
