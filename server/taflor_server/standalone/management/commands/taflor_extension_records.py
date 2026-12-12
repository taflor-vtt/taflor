"""``taflor manage taflor_extension_records``: write the server extensions' rows as this
process loaded them (SPEC §9.5, ``ext_install.records.sync``).

Both starts of the server run it: ``taflor serve`` in its own process before it starts
hypercorn, and the supervisor's restart in a new process after the migrations
(``supervisor.Supervisor.prepare``). That process loads the extensions the restarted
hypercorn loads, so ``taflor extension list`` reads what the server runs."""

from django.core.management.base import BaseCommand

from taflor_server.standalone.ext_install import records


class Command(BaseCommand):
    help = (
        "Write the server extensions' rows as this start loads them (the start and the "
        "restart of `taflor serve` run it)."
    )

    def handle(self, *args, **options):
        rows = records.sync()
        if options["verbosity"] > 1:
            for app, row in rows.items():
                self.stdout.write(f"{app}: {row['status']}")
