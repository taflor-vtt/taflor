"""The Users screen's URLs, mounted at ``manage/users/`` beside the management UI."""

from django.urls import path

from taflor_server.standalone.manage_users import views

app_name = "standalone_users"

urlpatterns = [
    path("", views.users, name="list"),
    path("auth/", views.auth_methods, name="auth"),
    path("accounts/new/", views.account_new, name="account_new"),
    path("users/<int:user_id>/sessions/end/", views.end_sessions, name="end_sessions"),
    path("providers/new/", views.provider, name="provider_new"),
    path("providers/<slug:name>/", views.provider, name="provider"),
    path(
        "providers/<slug:name>/delete/", views.provider_delete, name="provider_delete"
    ),
    path("identities/<int:pk>/unlink/", views.identity_unlink, name="identity_unlink"),
]
