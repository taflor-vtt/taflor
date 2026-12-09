"""The unattended setup: a first start that needs no setup wizard (SPEC §2.4).

The operator names the first administrator in the environment:

- ``TAFLOR_ADMIN_USERNAME``: the administrator's name. Setting it asks for the unattended setup.
- ``TAFLOR_ADMIN_PASSWORD``, or ``TAFLOR_ADMIN_PASSWORD_FILE`` with the path of a file that
  holds it (a Docker or Kubernetes secret, ``environment.env_value``). It has to pass the
  instance's password rules.
- ``TAFLOR_ADMIN_EMAIL``, optional.

The instance settings the wizard would ask for come from env and ``taflor.toml`` as always
(``TAFLOR_INSTANCE_NAME``, ``TAFLOR_INSTANCE_PUBLIC_URL``, ``TAFLOR_AUTH_METHODS``, ...,
``operator``), and those the operator leaves out keep their defaults.

``apply`` runs at every start of ``taflor serve`` (and as ``taflor setup apply``), after the
migrations. On an instance whose setup has never been completed it creates the administrator,
unless an administrator of that name exists already, and completes setup as the wizard's last
step does: no setup token, ``/setup/`` answers 404. Every later start finds setup completed and
changes nothing, so the variables may stay. A password changed on the instance stays changed.
After ``taflor setup reset`` setup is open on purpose: the variables don't close it again, the
wizard does.

Two containers that start at once serialize on the setup lock (``state.locked``), so one of
them creates the administrator and the other finds setup completed.
"""

import logging

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from taflor_server.standalone.environment import env_value
from taflor_server.standalone.setup import state

logger = logging.getLogger(__name__)

USERNAME = "TAFLOR_ADMIN_USERNAME"
PASSWORD = "TAFLOR_ADMIN_PASSWORD"
EMAIL = "TAFLOR_ADMIN_EMAIL"


class UnattendedError(Exception):
    """The variables ask for the unattended setup and can't be followed. The message says
    which variable to fix."""


def requested():
    """Whether the environment asks for the unattended setup (``TAFLOR_ADMIN_USERNAME``)."""
    return bool(env_value(USERNAME).strip())


def apply():
    """Follow the unattended setup's variables, if set. Returns what it did, for the log: None
    when it isn't asked for or the setup isn't new, else a line that names the administrator.
    Raises ``UnattendedError`` for a variable that can't be followed, before anything changes."""
    if not requested():
        return None
    User = get_user_model()
    username = User.normalize_username(env_value(USERNAME).strip())
    with transaction.atomic():
        state.locked()
        if state.ever_completed_or_reset():
            return None
        user = User.objects.filter(username=username).first()
        if user is None:
            user = _new_admin(User, username)
            user.save()
            done = f"created the administrator {username!r}"
        elif user.is_superuser:
            done = f"the administrator {username!r} exists already"
        else:
            raise UnattendedError(
                f"{USERNAME} names {username!r}, an account that isn't an administrator. Name "
                "another account, or make this one an administrator."
            )
        completed = state.complete()
    logger.info("unattended setup: %s, setup completed at %s", done, completed)
    return f"Unattended setup: {done}. Setup is complete."


def _new_admin(User, username):
    """The administrator the variables describe, checked but not saved."""
    password = env_value(PASSWORD)
    if not password:
        raise UnattendedError(
            f"{USERNAME} is set, so Taflor creates that administrator, and needs its password "
            f"in {PASSWORD} or in the file {PASSWORD}_FILE names."
        )
    email = env_value(EMAIL).strip()
    if email:
        try:
            validate_email(email)
        except ValidationError:
            raise UnattendedError(f"{EMAIL}: {email!r} is no e-mail address.") from None
    user = User(username=username, email=email, is_staff=True, is_superuser=True)
    try:
        user.full_clean(exclude=["password"])
    except ValidationError as error:
        raise UnattendedError(f"{USERNAME}: {' '.join(error.messages)}") from None
    try:
        validate_password(password, user)
    except ValidationError as error:
        raise UnattendedError(f"{PASSWORD}: {' '.join(error.messages)}") from None
    user.set_password(password)
    return user
