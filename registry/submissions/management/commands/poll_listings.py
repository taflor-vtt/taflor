"""Ask every listing's manifest URL for a new version (submissions.polling). Cron runs it
every hour (README.md)."""

from django.core.management.base import BaseCommand

from submissions import mails, polling


class Command(BaseCommand):
    help = "Poll the listed manifests for new versions."

    def handle(self, *args, **options):
        made, accepted = polling.poll()
        waiting = [submission for submission in made if submission not in accepted]
        mails.queued(waiting)
        for submission in made:
            state = "accepted" if submission in accepted else "waits for review"
            self.stdout.write(f"{submission.plugin_id} {submission.version}: {state}")
        self.stdout.write(f"new versions {len(made)}, accepted automatically {len(accepted)}")
