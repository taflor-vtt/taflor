"""Following an invite link (SPEC §4.5). Mounted at ``i/``: ``i/<token>/``.

A GM's invites (create, revoke) are on the game page, ``games:invite_create``
and ``games:invite_revoke``.
"""

from django.urls import path

from taflor_server.standalone.invites import views

app_name = "invites"

urlpatterns = [
    path("<str:token>/", views.follow, name="follow"),
]
