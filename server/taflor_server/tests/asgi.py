"""A request through Django's ASGI handler as hypercorn sends it, for the tests of responses
that stream under ASGI (``taflor_server.responses``)."""

import asyncio
import warnings
from dataclasses import dataclass

from django.conf import settings
from django.core.handlers.asgi import ASGIHandler
from django.core.signals import request_finished, request_started
from django.db import close_old_connections
from django.utils.crypto import get_random_string


@dataclass
class AsgiAnswer:
    status: int
    #: The headers by name as the response set them.
    headers: dict
    body: bytes
    #: Django's warnings about the response's iterator, such as "StreamingHttpResponse must
    #: consume synchronous iterators".
    iterator_warnings: list


async def asgi_request(path, *, method="GET", session=None, csrf=False, extra=()):
    """``method`` ``path`` through a new ``ASGIHandler``: the answer and the iterator warnings
    raised meanwhile. ``session`` is a session key to send as the session cookie. ``csrf``
    sends a CSRF cookie and the same token in ``X-CSRFToken``, for a POST. ``extra`` are more
    request headers, as pairs of strings."""
    headers = [(b"host", b"testserver")]
    headers += [(name.lower().encode(), value.encode()) for name, value in extra]
    cookies = {}
    if session:
        cookies[settings.SESSION_COOKIE_NAME] = session
    if csrf:
        token = get_random_string(32)
        cookies[settings.CSRF_COOKIE_NAME] = token
        headers.append((b"x-csrftoken", token.encode()))
    if cookies:
        cookie = "; ".join(f"{name}={value}" for name, value in cookies.items())
        headers.append((b"cookie", cookie.encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 40000),
        "server": ("testserver", 80),
    }
    requested, sent = False, []

    async def receive():
        nonlocal requested
        if not requested:
            requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()  # the client never disconnects

    async def send(message):
        sent.append(message)

    # As the test client does: the handler's signals would close the test's connection.
    request_started.disconnect(close_old_connections)
    request_finished.disconnect(close_old_connections)
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            await ASGIHandler()(scope, receive, send)
    finally:
        request_started.connect(close_old_connections)
        request_finished.connect(close_old_connections)
    start = sent[0]
    return AsgiAnswer(
        status=start["status"],
        headers={
            name.decode(): value.decode()
            for name, value in start["headers"]
            if name.lower() != b"set-cookie"
        },
        body=b"".join(message.get("body", b"") for message in sent[1:]),
        # Loading the middleware warns about other things too, such as whitenoise about a
        # checkout without static files.
        iterator_warnings=[
            str(w.message) for w in caught if "iterator" in str(w.message)
        ],
    )
