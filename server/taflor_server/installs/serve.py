"""Serving installed plugins and their frame pages (SPEC §10.8).

Three routes of ``taflor_server.urls``, each with the keyword arguments
``plugin_id``, ``version`` and ``path`` (empty for the folder's URL, which
serves nothing but reverses to the folder with its final ``/``):

- ``table:plugin_file``, ``/plugins/<id>/<version>/<path>``: an instance
  plugin's modules, CSS and assets, ``immutable``, for anyone.
- ``table:plugin_game_file``, ``/plugins/g/<game>/<id>/<version>/<path>``
  (``game`` is the game's key): a game-scoped plugin (§10.5), for whoever
  may open a table of that game, cached privately.
- ``table:plugin_frame``, ``/plugin-frames/<id>/<version>/<path>``: the
  files of an instance plugin's ``frames`` directory (§7.3), each with the
  frame sandbox of §10.8. A sandboxed frame has an opaque origin, so it
  reaches neither the table's cookies nor its storage.

The ``frames`` files are served only on the frames route, and the frames
route serves nothing else. Every SVG and HTML answer carries a sandbox
policy, so a file opened on its own runs no script (§10.4 T0).

A file is served only for a ``PluginRecord`` of that ``id@version`` and
namespace, from its install folder (``installs.staging.target_of``). A
missing record, a removed folder, a path that leaves the folder, a hidden
file (``.install.json``), a folder or an unknown file type answer 404. A
dev link (``source.dev``, §10.1) is served from its folder on the server,
with ``no-cache`` so a change shows on reload, and only with DEBUG on.

A text file of up to 5 MB goes out with gzip to whoever accepts it
(``taflor_server.compression``). Its copy is made at the first request and kept in the plugin storage's ``.compressed/``
(``staging.compressed_of``), outside the install folder, whose files are verified. A dev
link's files are sent as they are.

Under ASGI (``taflor serve``) a file streams in chunks
(``responses.StreamingFileResponse``).
"""

import os
import re
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponseNotModified
from django.utils.cache import patch_vary_headers
from django.utils.http import http_date
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_safe
from django.views.static import was_modified_since

from taflor_server.compression import accepts, gzip_copy, may_shrink
from taflor_server.host import ROLE_DENIED, get_host
from taflor_server.installs.policy import is_instance_admin
from taflor_server.installs.staging import compressed_of, target_of
from taflor_server.installs.storage import plugins_root
from taflor_server.installs.validate import frames_prefix
from taflor_server.models import PluginRecord, Table
from taflor_server.responses import StreamingFileResponse

#: The URL patterns' parts: a plugin id (§7.3), a version (semver, with its
#: pre-release and build parts), a game key, and the path inside the folder.
PLUGIN_ID = r"(?P<plugin_id>[a-z0-9][a-z0-9-]{1,31})"
VERSION = r"(?P<version>[0-9A-Za-z][0-9A-Za-z.+-]{0,99})"
GAME = r"(?P<game>[a-z0-9][a-z0-9-]{0,63})"
PATH = r"(?P<path>.*)"

#: The content type of each file type the tiers allow (§10.2). Anything else
#: answers 404.
CONTENT_TYPES = {
    "js": "text/javascript; charset=utf-8",
    "mjs": "text/javascript; charset=utf-8",
    "map": "application/json; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "html": "text/html; charset=utf-8",
    "json": "application/json; charset=utf-8",
    "svg": "image/svg+xml",
    "png": "image/png",
    "webp": "image/webp",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "avif": "image/avif",
    "woff2": "font/woff2",
    "glb": "model/gltf-binary",
    "gltf": "model/gltf+json",
    "bin": "application/octet-stream",
    "ogg": "audio/ogg",
    "mp3": "audio/mpeg",
    "webm": "video/webm",
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
}
#: The text among them, which gzip makes smaller.
TEXT_TYPES = frozenset(
    {"js", "mjs", "map", "css", "html", "json", "svg", "gltf", "md", "txt"}
)
#: The types a browser opens as a document, which then could run script.
DOCUMENT_TYPES = frozenset({"html", "svg"})
#: For an SVG or HTML file opened on its own: no script, nothing loaded, a
#: unique origin (as the uploads, ``standalone.media``).
DOCUMENT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"
#: The frame pages' sandbox (§10.8), the same flags as the iframe's (§7.14).
FRAME_SANDBOX = "sandbox allow-scripts allow-forms allow-popups"

IMMUTABLE = "max-age=31536000, immutable"
#: An origin for ``frame-ancestors``, with an optional ``*.`` subdomain wildcard.
ORIGIN = re.compile(r"https?://(\*\.)?[A-Za-z0-9.-]+(:\d+)?")


def _record(plugin_id, version, game_key=None):
    records = PluginRecord.objects.filter(
        plugin_id=plugin_id, version=version, bundled=False
    )
    if game_key is None:
        records = records.filter(game__isnull=True)
    else:
        records = records.filter(game__key=game_key)
    record = records.select_related("game").first()
    if record is None:
        raise Http404("No such plugin version.")
    return record


def _folder(record):
    """The record's folder, and whether it is a dev link."""
    source = record.source if isinstance(record.source, dict) else {}
    if source.get("dev"):
        path = source.get("path")
        if (
            not settings.DEBUG
            or not isinstance(path, str)
            or not Path(path).is_absolute()
        ):
            raise Http404("Dev links are served with DEBUG only.")
        return Path(path), True
    game_key = record.game.key if record.game_id else None
    return target_of(plugins_root(), record.plugin_id, record.version, game_key), False


def frames_dir(record):
    """The plugin's ``frames`` directory as a path prefix (``frames/``), or
    None for a plugin without frame pages: the same reading as validation's.
    A ``frames`` value that names no directory never passes validation, so
    such a record serves nothing (Http404) rather than guess."""
    manifest = record.manifest if isinstance(record.manifest, dict) else {}
    prefix = frames_prefix(manifest)
    if prefix is None and manifest.get("frames"):
        raise Http404("No such plugin version.")
    return prefix


def _file(folder, path):
    """The file at ``path`` inside ``folder`` and its type, or Http404."""
    parts = path.split("/")
    if (
        not path
        or "\\" in path
        or "\x00" in path
        or any(not part or part.startswith(".") for part in parts)
    ):
        raise Http404("No such file.")
    kind = parts[-1].rpartition(".")[2].lower()
    if kind not in CONTENT_TYPES or "." not in parts[-1]:
        raise Http404("No such file.")
    try:
        root = folder.resolve(strict=True)
        target = (root / path).resolve(strict=True)
    except (OSError, RuntimeError):
        raise Http404("No such file.") from None
    if not target.is_relative_to(root) or not target.is_file():
        raise Http404("No such file.")
    return target, kind


def _respond(request, target, kind, *, dev, copy=None, private=False):
    """``copy`` is where the file's gzip copy belongs, None to send it as it is."""
    stat = target.stat()
    packable = copy is not None and kind in TEXT_TYPES and may_shrink(stat.st_size)
    packed = None
    if dev and not was_modified_since(
        request.headers.get("If-Modified-Since"), int(stat.st_mtime)
    ):
        response = HttpResponseNotModified()
    else:
        if packable and accepts(request.headers.get("Accept-Encoding"), "gzip"):
            packed = gzip_copy(target, copy)
        file = (packed or target).open("rb")
        response = StreamingFileResponse(
            file, filename=target.name, content_type=CONTENT_TYPES[kind]
        )
        response["Content-Length"] = str(os.fstat(file.fileno()).st_size)
        if packed:
            response["Content-Encoding"] = "gzip"
    if packable:
        patch_vary_headers(response, ["Accept-Encoding"])
    if dev:
        response["Cache-Control"] = "no-cache"
        response["Last-Modified"] = http_date(stat.st_mtime)
    else:
        response["Cache-Control"] = ("private, " if private else "public, ") + IMMUTABLE
    response["X-Content-Type-Options"] = "nosniff"
    if kind in DOCUMENT_TYPES:
        response["Content-Security-Policy"] = DOCUMENT_CSP
    return response


def _serve(request, record, path, *, frames, private=False):
    folder, dev = _folder(record)
    inside = frames_dir(record)
    in_frames = inside is not None and path.startswith(inside)
    if frames != in_frames:
        # Frame files only on the frames route, and nothing else there.
        raise Http404("No such file.")
    target, kind = _file(folder, path)
    copy = None
    if not dev:
        game_key = record.game.key if record.game_id else None
        copies = compressed_of(
            plugins_root(), record.plugin_id, record.version, game_key
        )
        copy = copies / f"{path}.gz"
    return _respond(request, target, kind, dev=dev, copy=copy, private=private)


def may_open_game(game, user):
    """Whether ``user`` may see ``game``'s plugin files: an instance admin,
    or whoever may open one of its tables, a member or anyone the host lets
    view it (§10.5).

    Roles are the host's, per table (``role_for``), and the core knows no
    game membership without a table. A game without tables has no page that
    loads its plugins, so only the admin sees them there."""
    if is_instance_admin(user):
        return True
    host = get_host()
    for table in Table.objects.filter(game=game).select_related("game"):
        if host.role_for(table, user) != ROLE_DENIED:
            return True
    return False


@require_safe
def plugin_file(request, plugin_id, version, path):
    record = _record(plugin_id, version)
    response = _serve(request, record, path, frames=False)
    # Public files: modules load across origins (a static origin, §10.8).
    response["Access-Control-Allow-Origin"] = "*"
    return response


@require_safe
def plugin_game_file(request, game, plugin_id, version, path):
    record = _record(plugin_id, version, game_key=game)
    if not may_open_game(record.game, request.user):
        raise Http404("No such plugin version.")
    return _serve(request, record, path, frames=False, private=True)


def frame_ancestors(request):
    """Who may embed a frame page: the table's origin. That is this host,
    and with a frames origin of its own (§10.10) the trusted origins
    (``CSRF_TRUSTED_ORIGINS``), which name the table's."""
    trusted = getattr(settings, "CSRF_TRUSTED_ORIGINS", ())
    return ["'self'", *(origin for origin in trusted if ORIGIN.fullmatch(origin))]


@xframe_options_exempt
@require_safe
def plugin_frame(request, plugin_id, version, path):
    record = _record(plugin_id, version)
    response = _serve(request, record, path, frames=True)
    response["Content-Security-Policy"] = (
        f"{FRAME_SANDBOX}; frame-ancestors {' '.join(frame_ancestors(request))}"
    )
    # The sandboxed page has an opaque origin, so its module scripts load
    # across origins. No cookie goes with them.
    response["Access-Control-Allow-Origin"] = "*"
    return response
