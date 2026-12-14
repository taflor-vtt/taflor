"""A submission: a URL from the form or from the update polling, on its way through the
confirmation, the checks and the review."""

import secrets

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


def new_token():
    return secrets.token_urlsafe(32)


class Submission(models.Model):
    class Kind(models.TextChoices):
        PLUGIN = "plugin", _("Plugin")
        SYSTEM = "system", _("Game system")
        EXTENSION = "extension", _("Server extension")

    class State(models.TextChoices):
        # Waits for the submitter's click on the link in the mail.
        UNCONFIRMED = "unconfirmed", _("Waiting for the confirmation")
        # Confirmed, waits for the checks (check_submissions).
        QUEUED = "queued", _("Waiting for the checks")
        # Checked, waits for a maintainer.
        REVIEW = "review", _("Waiting for review")
        # Accepted and pushed to the queue's branch pending, not in main yet.
        PENDING = "pending", _("Accepted, waiting for the merge into main")
        ACCEPTED = "accepted", _("Accepted")
        REJECTED = "rejected", _("Rejected")

    class Origin(models.TextChoices):
        FORM = "form", _("Form")
        POLL = "poll", _("Update polling")

    kind = models.CharField(max_length=16, choices=Kind)
    origin = models.CharField(max_length=8, choices=Origin, default=Origin.FORM)
    state = models.CharField(max_length=16, choices=State, default=State.UNCONFIRMED)
    #: The manifest URL, or the archive's (a plugin's .zip, an extension's .whl).
    url = models.URLField(max_length=500)
    email = models.EmailField(blank=True)
    note = models.TextField(blank=True)
    #: The language of the form, for the mails.
    language = models.CharField(max_length=8, default="en")
    #: A keyed hash of the submitter's mailbox (``limits.sender_of``), for the limit on
    #: confirmation mails. Blanked with the address after the decision.
    sender = models.CharField(max_length=64, blank=True, db_index=True)
    #: The secret of the confirmation link and the status page.
    token = models.CharField(max_length=64, unique=True, default=new_token)
    created = models.DateTimeField(auto_now_add=True, db_index=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)
    # Counted before each run of the checks: a crash (an out-of-memory kill) can't keep a
    # submission at the head of the queue for ever.
    attempts = models.PositiveSmallIntegerField(default=0)

    #: What the checks found (checks.py): the plugin's or wheel's id, version, tier, licence,
    #: files, errors and warnings.
    result = models.JSONField(default=dict, blank=True)
    #: The difference to the newest listed version (checks.diff).
    diff = models.JSONField(default=dict, blank=True)
    plugin_id = models.CharField(max_length=100, blank=True, db_index=True)
    version = models.CharField(max_length=100, blank=True)

    decided_by = models.CharField(max_length=150, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    reason = models.TextField(blank=True)
    #: The registry commit of an acceptance.
    commit = models.CharField(max_length=40, blank=True)
    #: While pending: why the branch pending waits for the maintainer's merge
    #: (registry_tools.promote). Empty: the promote workflow moves it into main.
    held = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ("-created",)

    def __str__(self):
        name = f"{self.plugin_id}@{self.version}" if self.plugin_id else self.url
        return f"{self.get_kind_display()} {name}"

    @property
    def section(self):
        """The registry folder of its listing."""
        return "extensions" if self.kind == self.Kind.EXTENSION else "plugins"

    @property
    def errors(self):
        return self.result.get("errors", [])

    @property
    def acceptable(self):
        return self.state == self.State.REVIEW and not self.errors and self.plugin_id

    def status_url(self):
        return f"{settings.BASE_URL}/registry/submit/status/{self.token}/"

    def confirm_url(self):
        return f"{settings.BASE_URL}/registry/submit/confirm/{self.token}/"


class LoginFailure(models.Model):
    """A failed maintainer login, for the login's throttle (``limits``): ``key`` is the keyed
    hash of the user name tried, or of the browser's device cookie."""

    class Scope(models.TextChoices):
        NAME = "name", "name"
        DEVICE = "device", "device"

    scope = models.CharField(max_length=8, choices=Scope, default=Scope.NAME)
    key = models.CharField(max_length=64, db_index=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
