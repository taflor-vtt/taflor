"""A note's text is Markdown; the server renders it, so clients never send HTML."""

import html
import re
from functools import lru_cache

from taflor_server.markup import MARKUP_TAGS, markup_html

# No images: a note must not make everyone at the table load an outside picture.
NOTE_TAGS = MARKUP_TAGS - {"img"}
# What a browser ignores in a URL: leading C0 controls and spaces, tabs and newlines anywhere.
# Dropping every one of them anywhere is stricter, and never lets a link through that the
# browser would read as another host or scheme.
_URL_IGNORED = re.compile(r"[\x00-\x20]")
# "//host" and "/\host" (a browser reads "\" as "/"): another site, without a scheme.
_OTHER_HOST = re.compile(r"[/\\]{2}")
_SCHEME = re.compile(r"([a-z][a-z0-9+.-]*):", re.IGNORECASE)
LINK_SCHEMES = frozenset({"http", "https", "mailto"})


def _link_attribute(tag, name, value):
    """A link keeps its ``title``, and its ``href`` when that is an http, https or mailto
    URL or has no scheme and names no other host: a path like "/worlds/x/wiki/y/" stays, on
    the page's own site. ``value`` is the attribute as written, so its character references
    (``&#47;``, ``&sol;``) are read first, as the browser reads them."""
    if name == "title":
        return True
    if name != "href":
        return False
    url = _URL_IGNORED.sub("", html.unescape(value))
    if _OTHER_HOST.match(url):
        return False
    scheme = _SCHEME.match(url)
    return scheme is None or scheme[1].lower() in LINK_SCHEMES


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
