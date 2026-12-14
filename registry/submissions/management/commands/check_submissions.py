"""Check the confirmed submissions, forget the unconfirmed ones after REGISTRY_CONFIRM_HOURS,
tell the maintainers what waits for them, and follow the acceptances in the branch pending until
they are in main. Cron runs it every minute (README.md)."""

import logging
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand

from submissions import checks, listings, mails
from submissions.models import LoginFailure, Submission

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Check confirmed submissions and drop expired unconfirmed ones."

    def handle(self, *args, **options):
        now = datetime.now(UTC)
        dropped, _counts = Submission.objects.filter(
            state=Submission.State.UNCONFIRMED,
            created__lt=now - timedelta(hours=settings.CONFIRM_HOURS),
        ).delete()
        # Storage limitation: the submitter's data goes some days after the decision mail.
        forgotten = (
            Submission.objects.filter(decided_at__lt=now - timedelta(days=settings.KEEP_DAYS))
            .exclude(email="", note="", sender="")
            .update(email="", note="", sender="")
        )
        LoginFailure.objects.filter(at__lt=now - timedelta(days=1)).delete()
        queued = list(Submission.objects.filter(state=Submission.State.QUEUED).order_by("created"))
        if queued:
            # The listings as they are now, for "listed already" and the diff.
            with listings.repo_lock():
                listings.sync()
        checked = [
            checks.run(submission)
            for submission in queued
            # Another run may have checked it meanwhile.
            if Submission.objects.filter(pk=submission.pk, state=Submission.State.QUEUED).exists()
        ]
        mails.queued(checked)
        try:
            pending = listings.refresh_pending()
        except listings.AcceptError as error:
            log.warning("pending: %s", error)
            pending = 0
        self.stdout.write(
            f"checked {len(checked)}, dropped {dropped} unconfirmed, forgot {forgotten} submitters, "
            f"followed {pending} pending"
        )
