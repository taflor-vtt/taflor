"""``taflor setup reset|status|apply``: the first-run wizard's state (SPEC §2.4), and the
unattended setup (``setup.unattended``)."""

from django.core.management.base import BaseCommand, CommandError

from taflor_server.standalone.setup import state, unattended


class Command(BaseCommand):
    help = (
        "`setup reset` reopens the setup wizard and prints a new setup token (also written to "
        "<TABLE_DATA_DIR>/setup-token); an earlier token stops working. `setup status` says "
        "whether setup is open. `setup apply` runs the unattended setup of TAFLOR_ADMIN_USERNAME "
        "and TAFLOR_ADMIN_PASSWORD, as `taflor serve` does at every start."
    )
    requires_system_checks = []

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser("reset", help="reopen the wizard with a new setup token")
        actions.add_parser("status", help="whether setup is open or completed")
        actions.add_parser(
            "apply",
            help="on a new instance, create the administrator of TAFLOR_ADMIN_USERNAME and "
            "complete setup",
        )

    def handle(self, *args, action, **options):
        if action == "reset":
            token = state.reset()
            self.stdout.write(
                "Setup is open again. Open /setup/ on this instance and enter the setup token:\n"
                f"  {token}\n"
                f"(also in {state.token_path()})"
            )
        elif action == "apply":
            if not unattended.requested():
                raise CommandError(
                    f"Set {unattended.USERNAME} and {unattended.PASSWORD} (or "
                    f"{unattended.PASSWORD}_FILE) for the unattended setup."
                )
            try:
                done = unattended.apply()
            except unattended.UnattendedError as error:
                raise CommandError(str(error)) from None
            self.stdout.write(
                done
                or f"Nothing to do: setup was completed or reopened before ({self.state()})."
            )
        else:
            self.stdout.write(self.state())

    def state(self):
        done = state.completed_at()
        return f"completed at {done}" if done else "open"
