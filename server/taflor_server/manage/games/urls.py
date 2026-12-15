"""The management screens of one game (SPEC §11.1), for a host to mount under the game's own
address. The path names the game as ``key``, as the standalone host does it:
``path("g/<slug:key>/manage/", include("taflor_server.manage.games.urls"))``.

A host that doesn't mount them finds the same screens at ``manage.urls``'s ``games/g/<key>/``.
``links.screen_url`` gives the address of a screen wherever the host has it.
"""

from django.urls import path

from taflor_server.manage.games import views
from taflor_server.manage.games.links import NAMESPACE

app_name = NAMESPACE

urlpatterns = [
    path("", views.game, name="index"),
    path("plugins/", views.plugin, name="plugin"),
    path("skin/", views.skin, name="skin"),
    path("remove/", views.remove, name="remove"),
    path("archive/", views.archive, name="archive"),
    path("export/", views.export_game, name="export"),
    path("system/", views.system, name="system"),
    path("dice/", views.real_dice, name="dice"),
    path("documents/", views.documents, name="documents"),
    path(
        "documents/<uuid:document_id>/access/",
        views.document_access,
        name="document_access",
    ),
]
