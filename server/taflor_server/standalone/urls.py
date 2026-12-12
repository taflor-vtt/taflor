"""URLs of the standalone Taflor project.

One section per part of the standalone host, each an ``include`` of its own
package's ``urls`` (``taflor_server.standalone.<part>.urls``), so a part adds
its pages there and never here. The core's table URLs come last.
"""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    # Django: the admin, and the password login of instance accounts with their password pages
    # (the reset only with EMAIL_URL).
    path("admin/", admin.site.urls),
    path("accounts/", include("taflor_server.standalone.accounts.auth_urls")),
    # The pages of the login methods (SPEC §4.2): auth/<id>/, the OIDC providers'
    # auth/oidc:<name>/start/ and callback/.
    path("auth/", include("taflor_server.standalone.accounts.methods")),
    # Health (/healthz) and the uploads under MEDIA_URL, before every section below, so no
    # pattern of theirs can shadow them.
    path("", include("taflor_server.standalone.health")),
    path("", include("taflor_server.standalone.media")),
    # The standalone host (SPEC §2.4, §4).
    # - Setup wizard: setup/
    path("setup/", include("taflor_server.standalone.setup.urls")),
    # - The management UI (SPEC §11): manage/, with the standalone host's Users screen
    path("manage/users/", include("taflor_server.standalone.manage_users.urls")),
    # - The Server extensions screen: manage/extensions/
    path(
        "manage/extensions/",
        include("taflor_server.standalone.manage_extensions.urls"),
    ),
    # - The restart request of the "restart required" banner: manage/restart/
    path("", include("taflor_server.standalone.restart")),
    # - Where a game's management screens were before 1.3.0: manage/games/g/<game>/...,
    #   redirects to g/<game>/manage/...
    path("manage/games/g/<slug:key>/", include("taflor_server.standalone.games.moved")),
    path("manage/", include("taflor_server.manage.urls")),
    # - Invites: i/<token>/
    path("i/", include("taflor_server.standalone.invites.urls")),
    # - Game accounts: g/<game>/login/ and the password change
    path("", include("taflor_server.standalone.accounts.urls")),
    # - Characters (the characters app): g/<game>/characters/...
    path(
        "g/<slug:game>/characters/",
        include("taflor_server.standalone.characters.urls"),
    ),
    # - A game's management screens (SPEC §11.1): g/<game>/manage/
    path("g/<slug:key>/manage/", include("taflor_server.manage.games.urls")),
    # - Games: the home page and g/<game>/...
    path("", include("taflor_server.standalone.games.urls")),
    # The core: the table page and its APIs.
    path("", include("taflor_server.urls")),
]
