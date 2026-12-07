"""The refusals of the document store (SPEC §5.5, §6.3).

A refusal is a ``DocumentError``, a ``ProtocolError`` with its code and, where the protocol
answers with more than a text, ``fields``: the JSON Pointer of the failing place in the
document (``path``, with ``doc.invalid``) or the current revision after a stale ``base``
(``revision``, with ``doc.conflict``). They go at the top level of the ``error`` message
(§6.3) and of an HTTP refusal (§6.9), next to ``code``.

- ``object.unknown``: no such document, one of another game or one the user can't read. The
  three answer alike, so a reader can't tell them apart.
- ``doc.forbidden``: a document the user may read but not change in this way.
- ``doc.conflict``: the change was based on an older revision.
- ``doc.invalid``: the data, the patch or the type is refused, with the reason.
- ``payload.too_large``: past a size, depth or quota limit, or too costly to check.
"""

from django.utils.translation import gettext as _

from taflor_server.protocol import (
    OBJECT_UNKNOWN,
    PAYLOAD_TOO_LARGE,
    ProtocolError,
)

DOC_INVALID = "doc.invalid"
DOC_CONFLICT = "doc.conflict"
DOC_FORBIDDEN = "doc.forbidden"


class DocumentError(ProtocolError):
    """A refused document operation: ``code`` and the text for people, with ``fields`` for
    the top level of the protocol's answer (``path``, ``revision``)."""

    def __init__(self, message="", code=DOC_INVALID, **fields):
        super().__init__(message, code=code)
        self.fields = fields


def unknown():
    """The answer for a document that doesn't exist, belongs to another game or can't be
    read by the user."""
    return DocumentError(_("unknown document"), code=OBJECT_UNKNOWN)


def forbidden(message=None):
    return DocumentError(
        message or _("you may not change this document"), code=DOC_FORBIDDEN
    )


def invalid(message, path=None):
    if path is None:
        return DocumentError(message, code=DOC_INVALID)
    return DocumentError(message, code=DOC_INVALID, path=path)


def conflict(revision):
    return DocumentError(
        _("the document changed meanwhile: it is at revision %(revision)s")
        % {"revision": revision},
        code=DOC_CONFLICT,
        revision=revision,
    )


def too_large(message):
    return DocumentError(message, code=PAYLOAD_TOO_LARGE)
