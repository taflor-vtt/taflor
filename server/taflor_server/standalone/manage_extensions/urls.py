"""The Server extensions screen's URLs, mounted at ``manage/extensions/``."""

from django.urls import path

from taflor_server.standalone.manage_extensions import views

app_name = "standalone_extensions"

urlpatterns = [
    path("", views.extensions, name="list"),
    path("install/", views.install, name="install"),
    path("jobs/<slug:job_id>/", views.job, name="job"),
    path("jobs/<slug:job_id>/status/", views.job_status, name="job_status"),
    path("remove/<str:app>/", views.remove, name="remove"),
]
