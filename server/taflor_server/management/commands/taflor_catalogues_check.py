"""``taflor_catalogues_check``: read every catalogue of ``plugins.catalogs`` again (SPEC §10.12).

Each index the instance accepts updates the yanked and blocked versions it knows. The management
dashboard runs the same check once a day in the background, when an admin opens it. An operator
who wants it on a fixed schedule runs this command from cron. A catalogue that fails is reported
and changes nothing installed.
"""

from django.core.management.base import BaseCommand

from taflor_server.installs import catalogues


class Command(BaseCommand):
    help = (
        "Fetch every catalogue of plugins.catalogs again and keep what it says of the "
        "installed versions: yanked or blocked."
    )

    def handle(self, *args, **options):
        for url, problem in catalogues.refresh():
            self.stdout.write(f"{url}: {problem or 'ok'}")
