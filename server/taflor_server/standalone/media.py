"""The uploads (``MEDIA_ROOT``) of the standalone instance, served by the process like its static
files: the image has no web server of its own. A ``MEDIA_URL`` on another origin (a CDN, a web
server in front) is served there, and nothing here.

Uploads are checked images, audio, video and 3D props, but each answer also carries a policy that
runs no script and loads nothing, should a file ever be opened as a page. Under ASGI a file
streams in chunks (``responses.streaming``).
"""

import logging
import re
from urllib.parse import urlparse

from django.conf import settings
from django.urls import re_path
from django.views.static import serve

from taflor_server.responses import streaming
from taflor_server.standalone import checks

logger = logging.getLogger(__name__)

#: For a file opened on its own: no script, no plugins, no subresources, a unique origin.
MEDIA_CSP = "default-src 'none'; sandbox"


def media(request, path):
    response = streaming(serve(request, path, document_root=settings.MEDIA_ROOT))
    response["Content-Security-Policy"] = MEDIA_CSP
    response["X-Content-Type-Options"] = "nosniff"
    return response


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
