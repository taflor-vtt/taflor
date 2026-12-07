"""The management UI's URLs (SPEC §11). A host mounts them under a path of its choice:
``path("manage/", include("taflor_server.manage.urls"))``."""

from django.urls import path

from taflor_server.manage import views
from taflor_server.manage.security import views as security

app_name = "manage"

urlpatterns = [
    path("", views.index, name="index"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("dashboard/health/", views.health_part, name="health"),
    path("audit/", views.audit, name="audit"),
    path("security/", security.security, name="security"),
]
