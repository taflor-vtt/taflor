"""ASGI entry point of the standalone Taflor project, served by hypercorn (SPEC §2.2):

    hypercorn taflor_server.standalone.asgi:application

One worker unless ``REDIS_URL`` is set: the in-memory channel layer and the local cache only
hold within one process. The ASGI lifespan protocol is answered here: without it hypercorn logs
"ASGI Framework Lifespan error" at every start. Under the supervisor of ``taflor serve`` its
startup begins ``drain.watch``, which closes the websockets before a restart
(``standalone.drain``).
"""

import asyncio
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "taflor_server.standalone.settings")

# Before anything imports models: this sets Django up.
http_application = get_asgi_application()

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from django.conf import settings

from taflor_server import locks
from taflor_server.routing import websocket_urlpatterns
from taflor_server.standalone import drain, restart
from taflor_server.standalone.accounts.middleware import GameAccountSocketMiddleware

# Each worker reads its installed plugins' files at start, off the first table page. The test
# settings switch it off: a test that imports this module would otherwise query the database
# from a thread of its own (TAFLOR_WARM_PLUGINS).
if getattr(settings, "TAFLOR_WARM_PLUGINS", True):
    locks.warm_in_background()

if settings.DEBUG:
    # Development without a web server in front: hypercorn serves the static files too.
    from django.contrib.staticfiles.handlers import ASGIStaticFilesHandler

    http_application = ASGIStaticFilesHandler(http_application)

# The open websockets, which a restart closes first (standalone.drain).
websockets = drain.Drain(
    AuthMiddlewareStack(GameAccountSocketMiddleware(URLRouter(websocket_urlpatterns)))
)
router = ProtocolTypeRouter(
    {
        "http": http_application,
        # Game accounts reach only their game's tables (SPEC §4.1).
        "websocket": websockets,
    }
)


async def lifespan(receive, send):
    """Answer the server's lifespan messages. Under a supervisor, the startup begins watching
    for its restart (``drain.watch``), and the shutdown ends that."""
    watcher = None
    while True:
        message = await receive()
        if message["type"] == "lifespan.startup":
            supervisor = restart.supervisor_id()
            if supervisor is not None:
                watcher = asyncio.create_task(drain.watch(websockets, supervisor))
            await send({"type": "lifespan.startup.complete"})
        elif message["type"] == "lifespan.shutdown":
            if watcher is not None:
                watcher.cancel()
            await send({"type": "lifespan.shutdown.complete"})
            return


async def application(scope, receive, send):
    if scope["type"] == "lifespan":
        await lifespan(receive, send)
        return
    await router(scope, receive, send)
