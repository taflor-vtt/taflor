"""The registry's data: submissions on their way through the confirmation, the checks and the
review, the listings and versions they become, and the audit of every decision. The index
(``submissions.index``) is written from the listings and versions."""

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

    class State(models.TextChoices):
        # Waits for the submitter's click on the link in the mail.
        UNCONFIRMED = "unconfirmed", _("Waiting for the confirmation")
        # Confirmed, waits for the checks (check_submissions).
        QUEUED = "queued", _("Waiting for the checks")
        # Checked, waits for a maintainer.
        REVIEW = "review", _("Waiting for review")
        ACCEPTED = "accepted", _("Accepted")
        REJECTED = "rejected", _("Rejected")

    class Origin(models.TextChoices):
        FORM = "form", _("Form")
        # Submissions of the update polling of taflor/registry, kept as the record.
        POLL = "poll", _("Update polling")

    #: Follows the archive's manifest: a system, or any other plugin.
    kind = models.CharField(max_length=16, choices=Kind, default=Kind.PLUGIN)
    origin = models.CharField(max_length=8, choices=Origin, default=Origin.FORM)
    state = models.CharField(max_length=16, choices=State, default=State.UNCONFIRMED)
    #: The URL of the release zip.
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

    #: What the checks found (checks.py): the plugin's id, version, tier, licence, its listing
    #: fields from the manifest, files, errors and warnings.
    result = models.JSONField(default=dict, blank=True)
    #: The difference to the newest listed version (checks.compare).
    diff = models.JSONField(default=dict, blank=True)
    plugin_id = models.CharField(max_length=100, blank=True, db_index=True)
    version = models.CharField(max_length=100, blank=True)

    decided_by = models.CharField(max_length=150, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    reason = models.TextField(blank=True)
    #: The taflor/registry commit of an acceptance before the registry had a database.
    commit = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ("-created",)

    def __str__(self):
        name = f"{self.plugin_id}@{self.version}" if self.plugin_id else self.url
        return f"{self.get_kind_display()} {name}"

    @property
    def errors(self):
        return self.result.get("errors", [])

    @property
    def acceptable(self):
        return self.state == self.State.REVIEW and not self.errors and bool(self.plugin_id)

    def status_url(self):
        return f"{settings.BASE_URL}/registry/submit/status/{self.token}/"

    def confirm_url(self):
        return f"{settings.BASE_URL}/registry/submit/confirm/{self.token}/"


class Listing(models.Model):
    """A plugin or system in the registry. The texts and tags come from the manifest of its
    newest accepted version, owner and source from the maintainer's first Accept."""

    plugin_id = models.CharField(max_length=100, unique=True)
    #: The manifest's kind: content, skin, client or system.
    kind = models.CharField(max_length=16, blank=True)
    #: Who owns the listing: a registry account or a contact name, as the maintainer records it.
    owner = models.CharField(max_length=100)
    #: The public source repository, an https URL.
    source = models.URLField(max_length=500)
    #: Texts by language, as in the manifest.
    title = models.JSONField(default=dict, blank=True)
    description = models.JSONField(default=dict, blank=True)
    category = models.CharField(max_length=32, blank=True)
    tags = models.JSONField(default=list, blank=True)
    systems = models.JSONField(default=list, blank=True)
    #: An SPDX expression.
    license = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("plugin_id",)

    def __str__(self):
        return self.plugin_id

    @property
    def english_title(self):
        return self.title.get("en") or next(iter(self.title.values()), "")


class Version(models.Model):
    class Status(models.TextChoices):
        STABLE = "stable", _("Stable")
        YANKED = "yanked", _("Yanked")
        BLOCKED = "blocked", _("Blocked")

    class ReasonType(models.TextChoices):
        MALWARE = "malware", _("Malware")
        LICENSE = "license", _("Licence or rights")
        BROKEN = "broken", _("Broken")
        OTHER = "other", _("Other")

    listing = models.ForeignKey(Listing, on_delete=models.PROTECT, related_name="versions")
    version = models.CharField(max_length=100)
    #: The author's URL of the release zip: the registry keeps no copy.
    download = models.URLField(max_length=500)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    #: The manifest's plugin API range, empty where it has none.
    api = models.CharField(max_length=100, blank=True)
    tier = models.CharField(max_length=16)
    status = models.CharField(max_length=16, choices=Status, default=Status.STABLE)
    #: Why it is yanked or blocked.
    reason = models.TextField(blank=True)
    #: What kind of block it is.
    reason_type = models.CharField(max_length=16, choices=ReasonType, blank=True)
    #: When it was accepted, the index's ``published``.
    published = models.DateTimeField()
    #: The maintainer who accepted it (``ci`` for an automatic acceptance before the database).
    accepted_by = models.CharField(max_length=150)
    submission = models.ForeignKey(
        Submission, null=True, blank=True, on_delete=models.SET_NULL, related_name="listed_versions"
    )

    class Meta:
        constraints = (models.UniqueConstraint(fields=["listing", "version"], name="one_version_per_listing"),)

    def __str__(self):
        return f"{self.listing.plugin_id} {self.version}"


class AuditEntry(models.Model):
    """One decision: an acceptance, a rejection, a yank, a block or a lift, by whom and why.
    It names the listing and version as text, so it outlives any change to them."""

    class Action(models.TextChoices):
        ACCEPT = "accept", _("Accepted")
        REJECT = "reject", _("Rejected")
        YANK = "yank", _("Yanked")
        BLOCK = "block", _("Blocked")
        LIFT = "lift", _("Made stable again")
        RECHECK = "recheck", _("Sent back to the checks")
        IMPORT = "import", _("Imported")

    at = models.DateTimeField(auto_now_add=True, db_index=True)
    by = models.CharField(max_length=150)
    action = models.CharField(max_length=16, choices=Action)
    plugin_id = models.CharField(max_length=100, blank=True, db_index=True)
    version = models.CharField(max_length=100, blank=True)
    reason = models.TextField(blank=True)
    submission = models.ForeignKey(
        Submission, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_entries"
    )

    class Meta:
        ordering = ("-at", "-pk")

    def __str__(self):
        return f"{self.at:%Y-%m-%d %H:%M} {self.by} {self.action} {self.plugin_id} {self.version}"


class LoginFailure(models.Model):
    """A failed maintainer login, for the login's throttle (``limits``): ``key`` is the keyed
    hash of the user name tried, or of the browser's device cookie."""

    class Scope(models.TextChoices):
        NAME = "name", "name"
        DEVICE = "device", "device"

    scope = models.CharField(max_length=8, choices=Scope, default=Scope.NAME)
    key = models.CharField(max_length=64, db_index=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
