"""The games' pages: the home page with the user's games, the game page, a new
game and a new table. Mounted at the root: the home page (the cockpit), ``games/new/``,
``games/<game>/cover/`` and
``g/<game>/...``, where ``<game>`` is the game's key (``Game.key``), which
stays when the game is renamed.
"""

from django.urls import path

from taflor_server.standalone.games import cockpit_views, views
from taflor_server.standalone.invites import views as invites

app_name = "games"

urlpatterns = [
    path("", cockpit_views.home, name="home"),
    path("games/new/", views.new_game, name="new_game"),
    path("games/<slug:game>/cover/", cockpit_views.change_cover, name="cover"),
    path("g/<slug:game>/", views.game, name="game"),
    path("g/<slug:game>/tables/new/", views.new_table, name="new_table"),
    path(
        "g/<slug:game>/tables/<int:table_id>/delete/",
        views.delete_table,
        name="delete_table",
    ),
    path("g/<slug:game>/invites/", invites.create, name="invite_create"),
    path(
        "g/<slug:game>/invites/<int:invite_id>/revoke/",
        invites.revoke,
        name="invite_revoke",
    ),
    path(
        "g/<slug:game>/members/<int:user_id>/remove/",
        views.remove_member,
        name="remove_member",
    ),
    path(
        "g/<slug:game>/members/<int:user_id>/role/",
        views.change_role,
        name="change_role",
    ),
    path(
        "g/<slug:game>/members/<int:user_id>/password/",
        views.account_password,
        name="account_password",
    ),
]
