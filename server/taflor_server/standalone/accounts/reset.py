"""The password reset of instance accounts by mail (SPEC §4.2, M2 user decision 5).

Django's reset views, with three changes:

- They exist only while the instance sends mail (``EMAIL_URL``) and knows its public address
  (``instance.public_url``, which the setup wizard stores). Without both every reset page
  answers 404 and the login page offers no link.
- The link in the mail points to ``instance.public_url``, never to the host a request named.
- Game accounts never get a reset mail and can't use a reset link. Their game master sets a new
  password (§4.1).

The page after the form is the same whether the address belongs to an account or not, so it
never tells whether an address exists. The mail goes out in a thread of its own, so the answer
doesn't wait for the mail server and takes no longer for an existing address. Requests are
limited per address and client, per address and per client, so the form can't flood a mailbox
and a stranger can't use up the requests of an address from one client.
"""

import hashlib
import logging
import threading
from urllib.parse import urlsplit

from django.contrib.auth import views as auth_views
from django.contrib.auth.forms import PasswordResetForm
from django.core.cache import cache
from django.core.mail import EmailMultiAlternatives
from django.forms import ValidationError
from django.http import Http404
from django.template import loader
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

from taflor_server.client_ip import client_ip
from taflor_server.standalone.accounts.backends import is_game_account
from taflor_server.standalone.accounts.limits import address_tells_client_apart
from taflor_server.standalone.mail import mail_on
from taflor_server.standalone.models import instance_setting

logger = logging.getLogger(__name__)

#: Reset requests within one window: per address from one client, per address from every
#: client (an address's mails), and per client.
PER_EMAIL = 3
PER_ADDRESS = 10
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
        address = email.strip().lower()
        if self.request is not None and address_tells_client_apart(self.request):
            client = client_ip(self.request)
            over = _over_limit("email", f"{address} {client}", PER_EMAIL)
            over = _over_limit("address", address, PER_ADDRESS) or over
            over = _over_limit("client", client, PER_CLIENT) or over
        else:
            # Behind a proxy Taflor doesn't trust, every client looks the same.
            over = _over_limit("email", address, PER_EMAIL)
        if over:
            raise ValidationError(
                _("Too many reset requests. Try again in an hour."), code="rate.limited"
            )
        return email

    def get_users(self, email):
        return (user for user in super().get_users(email) if not is_game_account(user))

    def save(self, **kwargs):
        # The link goes to the address the instance was set up with, so a forged Host header
        # can't point it elsewhere.
        public = public_url()
        kwargs["domain_override"] = public.netloc
        kwargs["use_https"] = public.scheme == "https"
        return super().save(**kwargs)

    def send_mail(
        self,
        subject_template_name,
        email_template_name,
        context,
        from_email,
        to_email,
        html_email_template_name=None,
    ):
        """Django's mail, made in the request (its language) and sent by ``deliver``."""
        subject = "".join(
            loader.render_to_string(subject_template_name, context).splitlines()
        )
        body = loader.render_to_string(email_template_name, context)
        deliver(
            EmailMultiAlternatives(subject, body, from_email, [to_email]),
            context["user"].pk,
        )


def _send(message, user_id):
    try:
        message.send()
    except Exception:
        logger.exception("Failed to send the password reset mail to user %s", user_id)


def deliver(message, user_id):
    """Send ``message`` in a thread of its own and return the thread. A mail server that is
    slow or down then holds up no answer, and a failure only goes to the log."""
    thread = threading.Thread(
        target=_send, args=(message, user_id), name="taflor-reset-mail", daemon=True
    )
    thread.start()
    return thread


def public_url():
    """``instance.public_url`` split, or None without an http(s) address."""
    public = urlsplit(instance_setting("instance.public_url") or "")
    if public.scheme in {"http", "https"} and public.netloc:
        return public
    return None


def reset_on():
    """Whether the instance offers the reset: it sends mail and knows its public address."""
    return mail_on() and public_url() is not None


class MailRequired:
    """Answers 404 unless the instance offers the reset (``reset_on``)."""

    def dispatch(self, request, *args, **kwargs):
        if not reset_on():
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
    """Django's login, which links the reset while the instance offers it, and the logins of
    the OIDC providers that are on (``methods``)."""

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["username"].label = _("Name")
        return form

    def get_context_data(self, **kwargs):
        from taflor_server.standalone.accounts import methods

        target = self.get_redirect_url()
        return {
            **super().get_context_data(**kwargs),
            "password_reset_on": reset_on(),
            "other_logins": methods.other_logins(self.request, target),
        }
