"""The login of instance accounts and their password pages, under ``accounts/``.

Django's ``django.contrib.auth.urls`` with the same names, except that the login links the
password reset and the reset pages are the instance's own (``reset``): offered only with
``EMAIL_URL``, and never for game accounts. The password change indexes the session's new
key (``sessions.index``). ``logins/`` is the account page with the linked logins at OIDC
providers (``logins``).
"""

from django.contrib.auth import views as auth_views
from django.urls import path

from taflor_server.standalone.accounts import logins, reset, sessions


class PasswordChangeView(auth_views.PasswordChangeView):
    """Django's password change, which gives the session a new key: indexed, so "end all
    sessions" finds it with every session backend. The pages are the instance's own, not the
    Django admin's."""

    template_name = "taflor_standalone/accounts/password_change_form.html"

    def form_valid(self, form):
        response = super().form_valid(form)
        sessions.index(self.request, form.user)
        return response


urlpatterns = [
    path("login/", reset.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("logins/", logins.logins, name=logins.LOGINS),
    path("logins/<int:pk>/disconnect/", logins.disconnect, name="account_disconnect"),
    path(
        "password_change/",
        PasswordChangeView.as_view(),
        name="password_change",
    ),
    path(
        "password_change/done/",
        auth_views.PasswordChangeDoneView.as_view(
            template_name="taflor_standalone/accounts/password_change_done.html"
        ),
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
