"""A note's text is Markdown; the server renders it, so clients never send HTML."""

import re
from functools import lru_cache

from taflor_server.markup import MARKUP_TAGS, markup_html

# No images: a note must not make everyone at the table load an outside picture.
NOTE_TAGS = MARKUP_TAGS - {"img"}
# What a browser ignores in a URL: leading C0 controls and spaces, tabs and newlines anywhere.
_URL_IGNORED = re.compile(r"[\x00-\x20]")
# "//host" and "/\host" (a browser reads "\" as "/"): another site, without a scheme.
_OTHER_HOST = re.compile(r"[/\\]{2}")


def _link_attribute(tag, name, value):
    """A link keeps its ``title`` and its ``href``, unless the href names another host
    without a scheme. Bleach then allows only http, https and mailto, or a URL without a
    scheme: a path like "/worlds/x/wiki/y/" stays, on the page's own site."""
    if name == "title":
        return True
    return name == "href" and not _OTHER_HOST.match(_URL_IGNORED.sub("", value))


NOTE_ATTRIBUTES = {"a": _link_attribute}
# Every serialization renders a note's text. Texts up to this length come from
# a cache of CACHED_NOTES entries, so it holds at most a few MB per process.
CACHED_CHARACTERS = 4000
CACHED_NOTES = 256


def note_html(text):
    """``text`` (a note's ``data.text``) as cleaned HTML; "" for none.

    Line breaks stay line breaks, as typed in the note. Links (http, https,
    mailto, or a path on this site) open in a new tab without the page as
    their opener or referrer. Players write notes too, so everything else
    is stripped.
    """
    if not isinstance(text, str) or not text.strip():
        return ""
    if len(text) > CACHED_CHARACTERS:
        return _render(text)
    return _cached_render(text)


def _render(text):
    html = markup_html(
        text,
        tags=NOTE_TAGS,
        attributes=NOTE_ATTRIBUTES,
        strip=True,
        extensions=("tables", "nl2br"),
    )
    # bleach writes every link it keeps as "<a href=..."; text can't hold a raw "<".
    return html.replace("<a ", '<a target="_blank" rel="noopener noreferrer" ')


_cached_render = lru_cache(maxsize=CACHED_NOTES)(_render)
