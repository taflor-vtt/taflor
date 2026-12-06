"""Markdown rendered as cleaned HTML, and websocket URLs for the page's host.

``markup_html`` renders Markdown and reduces the HTML to ``MARKUP_TAGS`` and
``MARKUP_ATTRIBUTES`` (or the tags and attributes a caller passes), with
bleach. Notes use it (``note_markup``) with a smaller set.
"""

import re
import threading
from functools import lru_cache

import bleach
import markdown


def websocket_url(request, path):
    """``path`` as a websocket URL on the host and scheme the page came from.

    A site may run on several domains; a socket on another host would be
    cross-site, and the browser would not send the session cookie.
    """
    scheme = "wss" if request.is_secure() else "ws"
    return f"{scheme}://{request.get_host()}{path}"


MARKUP_TAGS = frozenset(
    {
        "a",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "abbr",
        "acronym",
        "b",
        "br",
        "blockquote",
        "code",
        "em",
        "i",
        "img",
        "li",
        "ol",
        "strong",
        "ul",
        "p",
        "pre",
        "table",
        "thead",
        "tbody",
        "th",
        "td",
        "tr",
    }
)
MARKUP_ATTRIBUTES = {"a": ["href", "title"], "img": ["src", "alt"]}


#: ``markup_html`` caches the HTML of texts up to MARKUP_CACHED_CHARACTERS in
#: a per-process LRU of MARKUP_CACHED_TEXTS entries. Worst case per entry,
#: measured: one 4-byte character (so the strings take 4 bytes per character)
#: followed by "&", which escapes to "&amp;": 32 kB text + 160 kB HTML, about
#: 47 MB for the whole cache. Ordinary prose takes 16 kB per entry, about
#: 4 MB. Anyone who writes markup can fill the cache, so keep both limits small.
MARKUP_CACHED_CHARACTERS = 8000
MARKUP_CACHED_TEXTS = 256
#: Short texts up to MARKUP_SHORT_CHARACTERS have an LRU of their own with
#: MARKUP_CACHED_SHORT_TEXTS entries, so a page that renders many of them does
#: not push the longer texts out of the LRU above. Same worst case as above,
#: scaled: 2 kB text + 10 kB HTML per entry, about 49 MB.
MARKUP_SHORT_CHARACTERS = 500
MARKUP_CACHED_SHORT_TEXTS = 4096

# Markdown and bleach parsers are not thread-safe but costly to build: one per
# thread and configuration.
_markup_tools = threading.local()


def _markdown(extensions):
    parsers = _markup_tools.__dict__.setdefault("markdown", {})
    if extensions not in parsers:
        parsers[extensions] = markdown.Markdown(extensions=list(extensions))
    return parsers[extensions].reset()


def _cleaner_key(tags, attributes, strip):
    """The configuration as a hashable value, or None for one that isn't."""
    try:
        if isinstance(attributes, dict):
            attributes = tuple(
                sorted(
                    (name, value if callable(value) else tuple(value))
                    for name, value in attributes.items()
                )
            )
        elif not callable(attributes):
            attributes = tuple(attributes)
        key = (frozenset(tags), attributes, strip)
        hash(key)
    except TypeError:
        return None
    return key


def _clean(html, tags, attributes, strip):
    key = _cleaner_key(tags, attributes, strip)
    if key is None:
        return bleach.clean(html, tags=tags, attributes=attributes, strip=strip)
    cleaners = _markup_tools.__dict__.setdefault("cleaners", {})
    if key not in cleaners:
        cleaners[key] = bleach.Cleaner(tags=tags, attributes=attributes, strip=strip)
    return cleaners[key].clean(html)


def _markup_html(value, sanitize, tags, attributes, strip, extensions):
    # A line that starts with ">" followed by one that doesn't: Markdown would
    # take the second line into the quote, so end the quote with a blank line.
    value = re.sub(r"(^>.*)(\n)([^>\n])", r"\1\n\n\3", value, flags=re.MULTILINE)

    html = _markdown(tuple(extensions)).convert(value)
    if sanitize:
        html = _clean(html, tags, attributes, strip)
    return html


@lru_cache(maxsize=MARKUP_CACHED_TEXTS)
def _cached_markup_html(value, sanitize, strip, extensions):
    return _markup_html(
        value, sanitize, MARKUP_TAGS, MARKUP_ATTRIBUTES, strip, extensions
    )


@lru_cache(maxsize=MARKUP_CACHED_SHORT_TEXTS)
def _cached_short_markup_html(value, sanitize, strip, extensions):
    return _markup_html(
        value, sanitize, MARKUP_TAGS, MARKUP_ATTRIBUTES, strip, extensions
    )


def markup_html(
    value,
    sanitize=True,
    tags=MARKUP_TAGS,
    attributes=MARKUP_ATTRIBUTES,
    strip=False,
    extensions=("tables",),
):
    """Markdown ``value`` as HTML, reduced to ``tags`` and ``attributes`` when sanitized.

    Without ``strip``, other tags stay visible as escaped text; with it, they go.
    With the default tags and attributes, the HTML of texts up to
    ``MARKUP_CACHED_CHARACTERS`` is cached: a page shows the same texts on
    every render.
    """
    if (
        tags is MARKUP_TAGS
        and attributes is MARKUP_ATTRIBUTES
        and isinstance(extensions, tuple)
    ):
        if len(value) <= MARKUP_SHORT_CHARACTERS:
            return _cached_short_markup_html(value, sanitize, strip, extensions)
        if len(value) <= MARKUP_CACHED_CHARACTERS:
            return _cached_markup_html(value, sanitize, strip, extensions)
    return _markup_html(value, sanitize, tags, attributes, strip, extensions)
