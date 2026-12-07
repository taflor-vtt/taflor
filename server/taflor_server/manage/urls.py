"""The management UI's URLs (SPEC §11). A host mounts them under a path of its choice:
``path("manage/", include("taflor_server.manage.urls"))``."""

from django.urls import path

from taflor_server.manage import views
from taflor_server.manage.games import views as games
from taflor_server.manage.security import views as security

app_name = "manage"

urlpatterns = [
    path("", views.index, name="index"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("dashboard/health/", views.health_part, name="health"),
    path("audit/", views.audit, name="audit"),
    path("games/", games.games, name="games"),
    path("games/new/", games.new_game, name="new_game"),
    path("games/update-all/", games.update_all, name="update_all"),
    path("games/g/<slug:key>/", games.game, name="game"),
    path("games/g/<slug:key>/plugins/", games.plugin, name="game_plugin"),
    path("games/g/<slug:key>/skin/", games.skin, name="game_skin"),
    path("games/g/<slug:key>/archive/", games.archive, name="game_archive"),
    path("security/", security.security, name="security"),
]
