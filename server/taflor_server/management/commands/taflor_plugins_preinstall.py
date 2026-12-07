"""``taflor_plugins_preinstall``: install the ``preinstalled`` plugins (SPEC §10.10).

The standalone ``taflor serve`` runs it at start, after the migrations. A preconfigured host
runs it after its own ``migrate``. It installs only what isn't installed yet, so it can run on
every start, and a failure is reported without stopping anything.
"""

from django.core.management.base import BaseCommand

from taflor_server.installs.services import preinstall


class Command(BaseCommand):
    help = (
        "Install every plugin of the policy's `preinstalled` list (id@range) that no installed "
        "version satisfies, from the configured catalogues. Bundled ids are skipped. A failure "
        "is logged and the next entry goes on."
    )

    def handle(self, *args, **options):
        for entry, outcome in preinstall():
            self.stdout.write(f"{entry}: {outcome}")
