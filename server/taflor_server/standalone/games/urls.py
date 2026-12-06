"""The games' pages: the home page with the user's games, the game page, a new
game and a new table. Mounted at the root: the home page, ``games/new/`` and
``g/<game>/...``, where ``<game>`` is the game's key (``Game.key``), which
stays when the game is renamed.
"""

from django.urls import path

from taflor_server.standalone.games import views

app_name = "games"

urlpatterns = [
    path("", views.home, name="home"),
    path("games/new/", views.new_game, name="new_game"),
    path("g/<slug:game>/", views.game, name="game"),
    path("g/<slug:game>/tables/new/", views.new_table, name="new_table"),
    path(
        "g/<slug:game>/members/<int:user_id>/remove/",
        views.remove_member,
        name="remove_member",
    ),
]
