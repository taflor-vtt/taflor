"""``taflor doctor``: the instance's checks, each with its fix (SPEC §2.4, §2.6)."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from taflor_server.standalone import checks
from taflor_server.standalone.setup import state


class Command(BaseCommand):
    help = (
        "Check the database, the migrations, the data directory, the free disk and Redis, and "
        "print each result with how to fix it. Exits with 1 if a check fails."
    )
    requires_system_checks = []

    def handle(self, *args, **options):
        results = checks.run(checks.ALL)
        width = max(len(result.name) for result in results)
        for result in results:
            self.stdout.write(
                f"{result.status:<4}  {result.name:<{width}}  {result.detail}"
            )
            if result.hint and result.status != checks.OK:
                self.stdout.write(f"      {'':<{width}}  fix: {result.hint}")
        model = (
            "multi process (REDIS_URL)"
            if settings.REDIS_URL
            else "single process (no REDIS_URL: one worker)"
        )
        self.stdout.write(f"process model: {model}")
        self.stdout.write(f"setup: {self.setup_state()}")
        if not checks.healthy(results):
            raise CommandError("Some checks failed.")

    def setup_state(self):
        try:
            done = state.completed_at()
        except DatabaseError:
            return "unknown (no database)"
        if done:
            return f"completed at {done}"
        return f"open: the setup token is in {state.token_path()} once `taflor serve` started"
