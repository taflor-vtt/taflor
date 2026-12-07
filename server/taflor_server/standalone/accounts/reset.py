"""The password reset of instance accounts by mail (SPEC §4.2, M2 user decision 5).

Django's reset views, with three changes:

- They exist only while the instance sends mail (``EMAIL_URL``). Without it every reset page
  answers 404 and the login page offers no link.
- Game accounts never get a reset mail and can't use a reset link. Their game master sets a new
  password (§4.1).
- The link in the mail points to ``instance.public_url`` when the setup wizard stored one, not
  to the host the request named.

The page after the form is the same whether the address belongs to an account or not, so it
never tells whether an address exists. Requests are limited per address asked for and per
client, so the form can't flood a mailbox.
"""

import hashlib
from urllib.parse import urlsplit

from django.contrib.auth import views as auth_views
from django.contrib.auth.forms import PasswordResetForm
from django.core.cache import cache
from django.forms import ValidationError
from django.http import Http404
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

from taflor_server.client_ip import client_ip
from taflor_server.standalone.accounts.backends import is_game_account
from taflor_server.standalone.accounts.limits import address_tells_client_apart
from taflor_server.standalone.mail import mail_on
from taflor_server.standalone.models import instance_setting

#: Reset requests per address asked for, and per client, within one window.
PER_EMAIL = 3
PER_CLIENT = 10
WINDOW_SECONDS = 60 * 60

TEMPLATES = "taflor_standalone/accounts/"


def _over_limit(kind, value, limit):
    """Count one request for ``value`` and say whether it is over ``limit`` in the window."""
    key = f"taflor:reset:{kind}:{hashlib.sha256(value.encode()).hexdigest()}"
    cache.add(key, 0, WINDOW_SECONDS)
    try:
        count = cache.incr(key)
    except ValueError:
        # The entry expired between add and incr.
        cache.set(key, 1, WINDOW_SECONDS)
        count = 1
    return count > limit


class InstanceResetForm(PasswordResetForm):
    """Django's reset form for instance accounts only, limited per address and client."""

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request

    def clean_email(self):
        email = self.cleaned_data["email"]
        over = _over_limit("email", email.strip().lower(), PER_EMAIL)
        if self.request is not None and address_tells_client_apart(self.request):
            over = _over_limit("client", client_ip(self.request), PER_CLIENT) or over
        if over:
            raise ValidationError(
                _("Too many reset requests. Try again in an hour."), code="rate.limited"
            )
        return email

    def get_users(self, email):
        return (user for user in super().get_users(email) if not is_game_account(user))

    def save(self, **kwargs):
        # The link goes to the address the instance was set up with, when it has one, so a
        # forged Host header can't point it elsewhere.
        public = urlsplit(instance_setting("instance.public_url") or "")
        if public.scheme in {"http", "https"} and public.netloc:
            kwargs["domain_override"] = public.netloc
            kwargs["use_https"] = public.scheme == "https"
        return super().save(**kwargs)


class MailRequired:
    """Answers 404 unless the instance sends mail."""

    def dispatch(self, request, *args, **kwargs):
        if not mail_on():
            raise Http404
        return super().dispatch(request, *args, **kwargs)


class ResetView(MailRequired, auth_views.PasswordResetView):
    form_class = InstanceResetForm
    template_name = TEMPLATES + "password_reset_form.html"
    email_template_name = TEMPLATES + "password_reset_email.txt"
    subject_template_name = TEMPLATES + "password_reset_subject.txt"
    success_url = reverse_lazy("password_reset_done")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "request": self.request}

    @property
    def extra_email_context(self):
        return {"instance_name": instance_setting("instance.name") or "Taflor"}


class ResetDoneView(MailRequired, auth_views.PasswordResetDoneView):
    template_name = TEMPLATES + "password_reset_done.html"


class ResetConfirmView(MailRequired, auth_views.PasswordResetConfirmView):
    template_name = TEMPLATES + "password_reset_confirm.html"
    success_url = reverse_lazy("password_reset_complete")

    def get_user(self, uidb64):
        user = super().get_user(uidb64)
        return None if is_game_account(user) else user


class ResetCompleteView(MailRequired, auth_views.PasswordResetCompleteView):
    template_name = TEMPLATES + "password_reset_complete.html"


class LoginView(auth_views.LoginView):
    """Django's login, which links the reset while the instance sends mail."""

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "password_reset_on": mail_on()}
