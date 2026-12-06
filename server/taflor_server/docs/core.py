"""The document contract and its Markdown (SPEC §12.3, OD-3).

A document is a class built as ``Cls(ctx, **route_kwargs)`` with ``read()``,
``write(fields)`` and ``delete()``. ``ctx`` needs ``.user`` only. A document
signals failure only with Django's ``Http404``, ``PermissionDenied`` or
``ValidationError``; the host's MCP turns them into its errors. This is the
contract of PhaseSix's knowledge documents, so a host that serves those mounts
these unchanged.

A *concept* has JSON-valued frontmatter between ``---`` fences and a body
under a ``# title`` heading; an *index* is a heading, an intro and bullet lists
of links, without frontmatter.
"""

import json
import unicodedata
from collections import namedtuple
from contextlib import contextmanager

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from taflor_server.host import ROLE_DENIED, ROLE_GM, get_host
from taflor_server.models import Table
from taflor_server.protocol import ProtocolError
from taflor_server.uploads import UploadError

from .host import get_doc_host

Entry = namedtuple("Entry", "path title description")


class Doc:
    """A document at a path; ``kwargs`` are the route's path converters.

    They are available as ``self.kwargs`` and as attributes.
    """

    path = None

    def __init__(self, ctx, **kwargs):
        self.ctx = ctx
        self.kwargs = kwargs
        for name, value in kwargs.items():
            setattr(self, name, value)

    @property
    def user(self):
        return self.ctx.user

    def read(self):
        """The concept or index Markdown."""
        raise NotImplementedError

    def write(self, fields):
        """Change the document (create inside it, for an index); returns the path."""
        raise PermissionDenied("This document is read-only.")

    def delete(self):
        raise PermissionDenied("This document cannot be deleted.")


# Line breaks to ``str.splitlines`` and others that JSON leaves unescaped.
LINE_BREAKS = {"\x85": "\\u0085", "\u2028": "\\u2028", "\u2029": "\\u2029"}


def _json(value):
    text = json.dumps(value, ensure_ascii=False, default=str)
    for char, escape in LINE_BREAKS.items():
        text = text.replace(char, escape)
    return text


def frontmatter(**values):
    """``key: <json>`` lines between ``---`` fences; ``None`` values are left out.

    Values JSON cannot encode (lazy strings, dates, decimals) are written as
    ``str``. Every value stays on its line, whatever line breaks it holds.
    """
    lines = [
        f"{key}: {_json(value)}" for key, value in values.items() if value is not None
    ]
    return "---\n" + "".join(f"{line}\n" for line in lines) + "---\n"


def read_frontmatter(text):
    """The values :func:`frontmatter` wrote at the start of ``text``; ``{}`` without."""
    if not text.startswith("---\n"):
        return {}
    head, fence, _rest = text[4:].partition("---\n")
    if not fence:
        return {}
    values = {}
    for line in head.split("\n")[:-1]:
        key, _sep, value = line.partition(": ")
        values[key] = json.loads(value)
    return values


def absolute_url(url):
    """``url`` as the host writes it into documents (``DocHost.absolute_url``)."""
    return get_doc_host().absolute_url(url) if url else url


def inline(text):
    """``text`` on one line: control characters and line breaks become spaces,
    runs of whitespace one space.

    Names come from players too (they rename what they control), so a name
    must not start a heading or a list entry in the game master's documents.
    """
    text = "".join(
        " " if unicodedata.category(char) in ("Cc", "Zl", "Zp") else char
        for char in str(text)
    )
    return " ".join(text.split())


def link_label(text):
    """``text`` as the label of a Markdown link: one line, backslashes and
    brackets escaped."""
    return _label(inline(text))


def document(type, title, body="", *, description=None, resource=None, **extra):
    """A concept: frontmatter, a ``# title`` heading and the body."""
    head = frontmatter(
        type=type,
        title=title,
        description=description,
        resource=absolute_url(resource),
        **extra,
    )
    body = body.strip()
    return f"{head}\n# {inline(title)}\n" + (f"\n{body}\n" if body else "")


def _label(text):
    """Backslashes and brackets escaped, so a name ending in ``\\`` doesn't
    escape the label's closing bracket."""
    return str(text).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def bullet(entry):
    """``* [title](/path) - description``; just the title without a path."""
    line = (
        f"* [{link_label(entry.title)}]({entry.path})"
        if entry.path
        else f"* {inline(entry.title)}"
    )
    if entry.description:
        line += f" - {inline(entry.description)}"
    return line


def index(title, sections, intro=""):
    """An index: a heading, an optional intro and one bullet list per section."""
    parts = [f"# {inline(title)}"]
    if intro:
        parts.append(intro.strip())
    for heading, entries in sections.items():
        lines = [bullet(entry) for entry in entries] or ["Nothing here yet."]
        parts.append(f"## {inline(heading)}\n\n" + "\n".join(lines))
    return "\n\n".join(parts) + "\n"


def choices(values):
    return ", ".join(values)


def refuse_unknown(fields, writable):
    """Refuse a field ``writable`` doesn't name, listing those it does."""
    unknown = sorted(set(fields) - set(writable))
    if unknown:
        raise ValidationError(
            f"unknown field '{unknown[0]}'; writable: {', '.join(writable)}"
        )


def flag(name, value):
    """``value`` if it is true or false."""
    if not isinstance(value, bool):
        raise ValidationError(f"{name}: expected true or false")
    return value


@contextmanager
def operation_errors():
    """Turn the operations' ``ProtocolError`` and ``UploadError`` into a
    ``ValidationError`` with the same text."""
    try:
        yield
    except (ProtocolError, UploadError) as error:
        raise ValidationError(str(error)) from error


def gm_table(user, pk):
    """The table ``pk`` if ``user`` is its game master (``TableHost.role_for``).

    Players and viewers get ``PermissionDenied``, everyone else (and unknown
    tables) ``Http404``, so the documents never show what a table hides.
    """
    table = Table.objects.select_related("game").filter(pk=pk).first()
    if table is not None:
        role = get_host().role_for(table, user)
        if role == ROLE_GM:
            return table
        if role != ROLE_DENIED:
            raise PermissionDenied("Only the game master may read or change a table.")
    raise Http404("No such table.")


def table_path(table):
    return f"/tables/{table.pk}.md"


def objects_path(table):
    return f"/tables/{table.pk}/objects/index.md"


def object_path(obj):
    return f"/tables/{obj.table_id}/objects/{obj.pk}.md"
