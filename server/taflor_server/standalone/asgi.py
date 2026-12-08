"""ASGI entry point of the standalone Taflor project, served by hypercorn (SPEC §2.2):

    hypercorn taflor_server.standalone.asgi:application

One worker unless ``REDIS_URL`` is set: the in-memory channel layer and the local cache only
hold within one process. The ASGI lifespan protocol is answered here, with nothing to start or
stop: without it hypercorn logs "ASGI Framework Lifespan error" at every start.
"""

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
from taflor_server.standalone.accounts.middleware import GameAccountSocketMiddleware

# Each worker reads its installed plugins' files at start, off the first table page.
locks.warm_in_background()

if settings.DEBUG:
    # Development without a web server in front: hypercorn serves the static files too.
    from django.contrib.staticfiles.handlers import ASGIStaticFilesHandler

    http_application = ASGIStaticFilesHandler(http_application)

router = ProtocolTypeRouter(
    {
        "http": http_application,
        # Game accounts reach only their game's tables (SPEC §4.1).
        "websocket": AuthMiddlewareStack(
            GameAccountSocketMiddleware(URLRouter(websocket_urlpatterns))
        ),
    }
)


async def lifespan(receive, send):
    """Answer the server's lifespan messages: Taflor has nothing to start or stop with the
    worker (``locks.warm_in_background`` runs at import)."""
    while True:
        message = await receive()
        if message["type"] == "lifespan.startup":
            await send({"type": "lifespan.startup.complete"})
        elif message["type"] == "lifespan.shutdown":
            await send({"type": "lifespan.shutdown.complete"})
            return


async def application(scope, receive, send):
    if scope["type"] == "lifespan":
        await lifespan(receive, send)
        return
    await router(scope, receive, send)
