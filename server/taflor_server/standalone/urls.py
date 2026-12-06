"""URLs of the standalone Taflor project."""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("django.contrib.auth.urls")),
    path("", include("taflor_server.standalone.health")),
    path("", include("taflor_server.standalone.media")),
    path("", include("taflor_server.urls")),
]
