"""The Users screen's URLs, mounted at ``manage/users/`` beside the management UI."""

from django.urls import path

from taflor_server.standalone.manage_users import views

app_name = "standalone_users"

urlpatterns = [
    path("", views.users, name="list"),
    path("auth/", views.auth_methods, name="auth"),
    path("users/<int:user_id>/sessions/end/", views.end_sessions, name="end_sessions"),
]
