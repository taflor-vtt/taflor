"""The uploads (``MEDIA_ROOT``) of the standalone instance, served by the process like its static
files: the image has no web server of its own. A ``MEDIA_URL`` on another origin (a CDN, a web
server in front) is served there, and nothing here.

Uploads are checked images, audio, video and 3D props, but each answer also carries a policy that
runs no script and loads nothing, should a file ever be opened as a page. Under ASGI a file
streams in chunks (``responses.StreamingFileResponse``).

A browser can load a part of a file with a ``Range`` (206), as a player for video or a plugin that
reads one chunk of a large map does. ``ETag`` and ``Last-Modified`` name the state of the file,
for ``If-Range`` and the conditional requests.
"""

import logging
import mimetypes
import os
import posixpath
import re
from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings
from django.http import Http404, HttpResponse
from django.urls import re_path
from django.utils._os import safe_join
from django.utils.cache import get_conditional_response
from django.utils.http import http_date, parse_http_date_safe

from taflor_server.responses import (
    FilePart,
    RangeNotSatisfiable,
    StreamingFileResponse,
    byte_range,
)
from taflor_server.standalone import checks

logger = logging.getLogger(__name__)

#: For a file opened on its own: no script, no plugins, no subresources, a unique origin.
MEDIA_CSP = "default-src 'none'; sandbox"


def media(request, path):
    """The file ``path`` below ``MEDIA_ROOT``, or the part of it a ``Range`` asks for."""
    response = _answer(request, path)
    response["Content-Security-Policy"] = MEDIA_CSP
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _answer(request, path):
    name = posixpath.normpath(path).lstrip("/")
    # A path out of MEDIA_ROOT is a SuspiciousFileOperation, answered with 400.
    full_path = Path(safe_join(settings.MEDIA_ROOT, name))
    if not full_path.is_file():
        raise Http404(f"No upload {name}")
    # The response closes it.
    file = open(full_path, "rb")  # noqa: SIM115
    try:
        response = _file_answer(request, full_path, file)
    except BaseException:
        file.close()
        raise
    if getattr(response, "file_to_stream", None) is None:
        file.close()
    return response


def _file_answer(request, full_path, file):
    stat = os.fstat(file.fileno())
    size, modified = stat.st_size, int(stat.st_mtime)
    etag = f'"{stat.st_mtime_ns:x}-{size:x}"'
    headers = {
        "Accept-Ranges": "bytes",
        "ETag": etag,
        "Last-Modified": http_date(modified),
    }
    # 304 or 412, which come before a range.
    response = get_conditional_response(request, etag=etag, last_modified=modified)
    if response is not None:
        for header, value in headers.items():
            response[header] = value
        return response

    content_type, encoding = mimetypes.guess_type(full_path)
    content_type = content_type or "application/octet-stream"
    if encoding:
        headers["Content-Encoding"] = encoding
    status, content, length = 200, file, size
    # Only GET has ranges (RFC 9110, 14.2).
    if request.method == "GET" and _range_holds(request, etag, modified):
        try:
            part = byte_range(request.headers.get("Range"), size)
        except RangeNotSatisfiable:
            headers["Content-Range"] = f"bytes */{size}"
            return HttpResponse(status=416, headers=headers)
        if part is not None:
            start, length = part
            status, content = 206, FilePart(file, start, length)
            headers["Content-Range"] = f"bytes {start}-{start + length - 1}/{size}"
    headers["Content-Length"] = str(length)
    response = StreamingFileResponse(
        content, status=status, content_type=content_type, filename=full_path.name
    )
    for header, value in headers.items():
        response[header] = value
    if request.method == "HEAD":
        # The same headers without reading the file.
        return HttpResponse(headers=response.headers)
    return response


def _range_holds(request, etag, modified):
    """Whether ``If-Range`` lets the ``Range`` count: it is missing, or it names the file as it
    is now, by its ETag or its exact Last-Modified. Otherwise the part the browser has is of
    another file, and it gets the whole one."""
    condition = request.headers.get("If-Range", "").strip()
    if not condition:
        return True
    if condition.startswith(('"', "W/")):
        return condition == etag
    return parse_http_date_safe(condition) == modified


def urlpatterns_for(media_url):
    """The URL pattern of the uploads under ``media_url``, none for one on another origin, and
    none while ``MEDIA_ROOT`` holds the data directory: that would serve the setup token and the
    backups. The ``data_dir`` check then fails, so ``/healthz`` and ``taflor doctor`` say why."""
    parsed = urlparse(media_url)
    if parsed.netloc or not parsed.path.strip("/"):
        return []
    if checks.media_exposes_data():
        logger.error(
            "MEDIA_ROOT holds the data directory (TABLE_DATA_DIR): the uploads are not served."
        )
        return []
    prefix = re.escape(parsed.path.strip("/"))
    return [re_path(rf"^{prefix}/(?P<path>.+)$", media, name="media")]


urlpatterns = urlpatterns_for(settings.MEDIA_URL)
