"""``taflor createadmin``: an instance administrator, a Django superuser (SPEC §2.4, §2.6)."""

import getpass
import sys

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email


class Command(BaseCommand):
    help = (
        "Create an instance administrator (a Django superuser). The password comes from a "
        "prompt, or with --password-stdin from the first line of the input, never from the "
        "command line. Refuses a name that is taken and a password the validators reject."
    )
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument(
            "--email", default="", help="the administrator's e-mail address"
        )
        parser.add_argument(
            "--password-stdin",
            action="store_true",
            help="read the password from the first line of the input (for scripts)",
        )

    def handle(self, *args, username, email, password_stdin, **options):
        User = get_user_model()
        username = User.normalize_username(username.strip())
        if not username:
            raise CommandError("The username is empty.")
        if User.objects.filter(username=username).exists():
            raise CommandError(f"The user {username!r} exists already.")
        if email:
            try:
                validate_email(email)
            except ValidationError:
                raise CommandError(f"{email!r} is no e-mail address.") from None
        password = self.read_password(password_stdin)
        user = User(username=username, email=email, is_staff=True, is_superuser=True)
        try:
            user.full_clean(exclude=["password"])
            validate_password(password, user)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from None
        user.set_password(password)
        user.save()
        self.stdout.write(f"Created the administrator {username!r}.")

    def read_password(self, from_stdin):
        if from_stdin:
            password = sys.stdin.readline().rstrip("\r\n")
        elif sys.stdin.isatty():
            password = getpass.getpass("Password: ")
            if getpass.getpass("Password (again): ") != password:
                raise CommandError("The passwords differ.")
        else:
            raise CommandError(
                "No terminal for the password prompt: use --password-stdin."
            )
        if not password:
            raise CommandError("The password is empty.")
        return password
