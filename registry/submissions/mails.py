"""The service's mails, plain text, in the language the submitter used the form in."""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.translation import gettext as _

log = logging.getLogger(__name__)


def _send(submission, subject, template, recipients):
    if not recipients:
        return
    body = render_to_string(f"submissions/mail/{template}.txt", {"submission": submission})
    _deliver(subject, body, recipients)


def _deliver(subject, body, recipients):
    """Send, and log a failure: a broken mail server mustn't undo a decision or a push."""
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, recipients)
    except Exception:
        log.exception("mail to %s failed: %s", ", ".join(recipients), subject)


def confirm(submission):
    """The link that puts a form submission into the queue."""
    with translation.override(submission.language):
        _send(
            submission,
            _("Confirm your submission to the Taflor registry"),
            "confirm",
            [submission.email],
        )


def decided(submission):
    """Accepted or rejected, to the submitter of a form submission."""
    if not submission.email:
        return
    with translation.override(submission.language):
        subject = (
            _("Your submission to the Taflor registry was accepted")
            if submission.state in (submission.State.PENDING, submission.State.ACCEPTED)
            else _("Your submission to the Taflor registry was rejected")
        )
        _send(submission, subject, "decided", [submission.email])


def queued(submissions):
    """One note to the maintainers about the submissions that wait for their review."""
    if not submissions or not settings.MAINTAINER_EMAILS:
        return
    with translation.override("en"):
        body = render_to_string(
            "submissions/mail/queued.txt",
            {"submissions": submissions, "queue_url": f"{settings.BASE_URL}/registry/review/"},
        )
        _deliver(f"Taflor registry: {len(submissions)} to review", body, settings.MAINTAINER_EMAILS)
