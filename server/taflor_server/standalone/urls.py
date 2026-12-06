"""URLs of the standalone Taflor project.

One section per part of the standalone host, each an ``include`` of its own
package's ``urls`` (``taflor_server.standalone.<part>.urls``), so a part adds
its pages there and never here. The core's table URLs come last.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    # Django: the admin and the password login of instance accounts.
    path("admin/", admin.site.urls),
    path("accounts/", include("django.contrib.auth.urls")),
    # The standalone host (SPEC §2.4, §4).
    # - Setup wizard: setup/
    path("setup/", include("taflor_server.standalone.setup.urls")),
    # - Invites: i/<token>/
    path("i/", include("taflor_server.standalone.invites.urls")),
    # - Game accounts: g/<game>/login/ and the password change
    path("", include("taflor_server.standalone.accounts.urls")),
    # - Games: the home page and g/<game>/...
    path("", include("taflor_server.standalone.games.urls")),
    # The core: the table page and its APIs.
    path("", include("taflor_server.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
