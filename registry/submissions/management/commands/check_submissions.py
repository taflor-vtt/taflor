"""Check the confirmed submissions, forget the unconfirmed ones after REGISTRY_CONFIRM_HOURS and
the submitters' data REGISTRY_KEEP_DAYS after the decision, and tell the maintainers what waits
for them. Cron runs it every minute (README.md)."""

from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand

from submissions import checks, mails
from submissions.models import LoginFailure, Submission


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
        checked = [
            checks.run(submission)
            for submission in queued
            # Another run may have checked it meanwhile.
            if Submission.objects.filter(pk=submission.pk, state=Submission.State.QUEUED).exists()
        ]
        mails.queued(checked)
        self.stdout.write(f"checked {len(checked)}, dropped {dropped} unconfirmed, forgot {forgotten} submitters")
