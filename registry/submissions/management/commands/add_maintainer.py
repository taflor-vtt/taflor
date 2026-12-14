"""Create or update a maintainer: the only users who can log in to the review. The audit names
them by their user name. Name and address are for the record and optional.

    manage.py add_maintainer USERNAME [--name "Full Name"] [--email ADDRESS]

It asks for the password, or reads it from REGISTRY_MAINTAINER_PASSWORD.
"""

import getpass
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create or update a maintainer of the review queue."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--name", default="", help="the maintainer's full name")
        parser.add_argument("--email", default="", help="the maintainer's address")

    def handle(self, *args, username, name, email, **options):
        password = os.environ.get("REGISTRY_MAINTAINER_PASSWORD") or getpass.getpass("Password: ")
        user, created = get_user_model().objects.get_or_create(username=username)
        try:
            validate_password(password, user)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from None
        first, _space, last = name.partition(" ")
        user.first_name, user.last_name, user.email = first, last, email
        user.is_staff = True
        user.is_active = True
        user.set_password(password)
        user.save()
        self.stdout.write(f"{'created' if created else 'updated'} maintainer {username}")
