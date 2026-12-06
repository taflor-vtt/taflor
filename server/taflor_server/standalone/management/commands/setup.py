"""``taflor setup reset|status``: the first-run wizard's state (SPEC §2.4)."""

from django.core.management.base import BaseCommand

from taflor_server.standalone.setup import state


class Command(BaseCommand):
    help = (
        "`setup reset` reopens the setup wizard and prints a new setup token (also written to "
        "<TABLE_DATA_DIR>/setup-token); an earlier token stops working. `setup status` says "
        "whether setup is open."
    )
    requires_system_checks = []

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser("reset", help="reopen the wizard with a new setup token")
        actions.add_parser("status", help="whether setup is open or completed")

    def handle(self, *args, action, **options):
        if action == "reset":
            token = state.reset()
            self.stdout.write(
                "Setup is open again. Open /setup/ on this instance and enter the setup token:\n"
                f"  {token}\n"
                f"(also in {state.token_path()})"
            )
        else:
            done = state.completed_at()
            self.stdout.write(f"completed at {done}" if done else "open")
