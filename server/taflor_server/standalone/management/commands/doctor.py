"""``taflor doctor``: the instance's checks, each with its fix (SPEC §2.4, §2.6)."""

import smtplib

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import DatabaseError

from taflor_server.standalone import checks, mail, operator
from taflor_server.standalone.setup import state


class Command(BaseCommand):
    help = (
        "Check the database, the migrations, the data directory, the free disk and Redis, and "
        "print each result with how to fix it, with the operator file and the mail server. "
        "Exits with 1 if a check fails."
    )
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument(
            "--send-test-mail",
            metavar="ADDRESS",
            help="send a test mail to ADDRESS through EMAIL_URL and say whether it went out",
        )

    def handle(self, *args, send_test_mail=None, **options):
        # As ``taflor serve`` does, so a check before the first start finds the directory.
        checks.make_data_dir()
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
        self.stdout.write(f"operator file: {self.operator_state()}")
        self.stdout.write(f"mail: {mail.describe(settings.EMAIL_URL)}")
        failed = not checks.healthy(results)
        if send_test_mail is not None:
            failed = not self.send_test_mail(send_test_mail) or failed
        if failed:
            raise CommandError("Some checks failed.")

    def operator_state(self):
        current = operator.operator()
        if not current.values:
            return f"none ({current.path} doesn't exist or sets nothing)"
        return f"{current.path} sets {', '.join(sorted(current.values))}"

    def send_test_mail(self, address):
        """Send one mail to ``address`` and print whether the server took it."""
        if not mail.mail_on():
            self.stdout.write(
                "fail  test mail: EMAIL_URL isn't set, so the instance sends no mail"
            )
            return False
        try:
            validate_email(address)
        except ValidationError:
            raise CommandError(f"{address!r} is no e-mail address.") from None
        try:
            send_mail(
                "Taflor: test mail",
                "taflor doctor sent this mail to check EMAIL_URL. The instance can send the "
                "password reset.",
                None,
                [address],
            )
        except (OSError, smtplib.SMTPException) as error:
            self.stdout.write(f"fail  test mail: {type(error).__name__}: {error}")
            self.stdout.write(
                "      fix: check host, port, user, password and from in EMAIL_URL"
            )
            return False
        self.stdout.write(f"ok    test mail: sent to {address}")
        return True

    def setup_state(self):
        try:
            done = state.completed_at()
        except DatabaseError:
            return "unknown (no database)"
        if done:
            return f"completed at {done}"
        return f"open: the setup token is in {state.token_path()} once `taflor serve` started"
