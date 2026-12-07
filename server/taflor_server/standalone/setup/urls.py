"""The setup wizard (SPEC §2.4). Mounted at ``setup/``."""

from django.urls import path

from taflor_server.standalone.setup import views

app_name = "setup"

urlpatterns = [
    path("", views.start, name="start"),
    path("token/", views.token, name="token"),
    path("checks/", views.checks_step, name="checks"),
    path("admin/", views.admin, name="admin"),
    path("instance/", views.instance, name="instance"),
    path("auth/", views.auth, name="auth"),
    path("plugins/", views.plugins, name="plugins"),
    path("game/", views.game, name="game"),
    path("invite/", views.invite, name="invite"),
    path("finish/", views.finish, name="finish"),
]
