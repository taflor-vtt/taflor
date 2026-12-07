"""The login of instance accounts and their password pages, under ``accounts/``.

Django's ``django.contrib.auth.urls`` with the same names, except that the login links the
password reset and the reset pages are the instance's own (``reset``): offered only with
``EMAIL_URL``, and never for game accounts.
"""

from django.contrib.auth import views as auth_views
from django.urls import path

from taflor_server.standalone.accounts import reset

urlpatterns = [
    path("login/", reset.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "password_change/",
        auth_views.PasswordChangeView.as_view(),
        name="password_change",
    ),
    path(
        "password_change/done/",
        auth_views.PasswordChangeDoneView.as_view(),
        name="password_change_done",
    ),
    path("password_reset/", reset.ResetView.as_view(), name="password_reset"),
    path(
        "password_reset/done/",
        reset.ResetDoneView.as_view(),
        name="password_reset_done",
    ),
    path(
        "reset/<uidb64>/<token>/",
        reset.ResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path(
        "reset/done/", reset.ResetCompleteView.as_view(), name="password_reset_complete"
    ),
]
