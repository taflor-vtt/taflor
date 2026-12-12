"""The addresses a game's management screens had before 1.3.0, ``manage/games/g/<game>/…``:
each redirects permanently to the same screen under the game, ``g/<game>/manage/…``
(``manage.games.urls``), with its query. GET and HEAD answer 301, any other method 308, so a
form sent from a page of the old address keeps its method and body.

The standalone URLs mount them before ``manage.urls``, whose own patterns for these addresses
stay for hosts that don't mount the screens under the game.
"""

from django.http import HttpResponsePermanentRedirect
from django.urls import path, reverse

from taflor_server.manage.games.links import NAMESPACE


class HttpResponseMethodKeepingRedirect(HttpResponsePermanentRedirect):
    status_code = 308


def moved(name):
    """A view that redirects to the screen ``name`` of ``manage.games.urls``."""

    def view(request, **kwargs):
        target = reverse(f"{NAMESPACE}:{name}", kwargs=kwargs)
        query = request.META.get("QUERY_STRING", "")
        if query:
            target = f"{target}?{query}"
        if request.method in ("GET", "HEAD"):
            return HttpResponsePermanentRedirect(target)
        return HttpResponseMethodKeepingRedirect(target)

    return view


urlpatterns = [
    path("", moved("index")),
    path("plugins/", moved("plugin")),
    path("skin/", moved("skin")),
    path("remove/", moved("remove")),
    path("archive/", moved("archive")),
    path("export/", moved("export")),
    path("system/", moved("system")),
    path("documents/", moved("documents")),
    path("documents/<uuid:document_id>/access/", moved("document_access")),
]
