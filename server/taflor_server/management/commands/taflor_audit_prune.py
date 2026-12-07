"""``taflor_audit_prune``: delete audit rows older than a number of days (SPEC §11.1, M2 user
decision 6).

The audit log keeps every row 365 days by default. The standalone ``taflor serve`` runs this
command at each start, so a standalone instance needs no scheduler. A preconfigured host
(PhaseSix) runs it from its own scheduler.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from taflor_server.models import AuditEntry

#: How long the audit log keeps a row by default.
KEEP_DAYS = 365


class Command(BaseCommand):
    help = f"Delete audit rows older than --days (default {KEEP_DAYS})."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=KEEP_DAYS,
            help=f"Keep the rows of this many days (default {KEEP_DAYS}).",
        )

    def handle(self, *args, days, **options):
        if days < 1:
            raise CommandError("--days must be 1 or more.")
        try:
            cutoff = timezone.now() - timedelta(days=days)
        except OverflowError:
            # More days than lie between now and the year 1: no row is that old.
            deleted = 0
        else:
            deleted, _ = AuditEntry.objects.filter(at__lt=cutoff).delete()
        if deleted or options["verbosity"] > 1:
            self.stdout.write(f"Deleted {deleted} audit rows older than {days} days.")
