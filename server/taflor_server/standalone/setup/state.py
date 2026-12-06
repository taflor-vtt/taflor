"""The setup state of a standalone instance (SPEC §2.4): whether the first-run wizard has
finished, and its one-time setup token.

- ``setup.completed_at`` (an ``InstanceSetting``): when the wizard finished, as an ISO 8601
  timestamp. Unset or null, setup is open and the wizard (M1-7) takes every request.
- ``setup.token_digest`` (an ``InstanceSetting``): the SHA-256 hex digest of the setup token.
  The token itself is never stored in the database.
- ``<TABLE_DATA_DIR>/setup-token``: the token in plain text, mode 0600, for the operator to read
  (``docker compose exec taflor cat /data/setup-token``). The data directory is never served:
  ``MEDIA_ROOT`` is a folder below it, and ``checks.data_dir`` fails and ``standalone.media``
  serves nothing while it isn't.

``taflor serve`` calls ``ensure_token`` on every start while setup is open and prints the token
to the log. ``taflor setup reset`` reopens setup with a new token (``reset``). The wizard checks a
submitted token with ``check_token`` and locks itself with ``complete``, which also drops the
digest and the file.
"""

import hashlib
import hmac
import os
import secrets
import tempfile
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from taflor_server.standalone.models import InstanceSetting

COMPLETED_AT = "setup.completed_at"
TOKEN_DIGEST = "setup.token_digest"
TOKEN_FILE_NAME = "setup-token"
# 32 random bytes, as URL-safe base64 (43 characters), like an invite's.
TOKEN_BYTES = 32
# Serializes ensure_token and reset across processes and containers (pg_advisory_xact_lock).
# Any constant works as long as nothing else takes the same one: "taflorSU" in ASCII.
LOCK_KEY = 0x7461666C6F725355


def token_path():
    """Where the setup token is written: ``setup-token`` in the data directory."""
    return Path(settings.TABLE_DATA_DIR) / TOKEN_FILE_NAME


def digest(token):
    """The SHA-256 hex digest stored in place of ``token``."""
    return hashlib.sha256(token.encode()).hexdigest()


def _get(key):
    return (
        InstanceSetting.objects.filter(key=key).values_list("value", flat=True).first()
    )


def _set(key, value):
    InstanceSetting.objects.update_or_create(key=key, defaults={"value": value})


def completed_at():
    """When setup finished (an ISO 8601 string), or None while it is open."""
    return _get(COMPLETED_AT) or None


def is_complete():
    return completed_at() is not None


def check_token(token):
    """Whether ``token`` is the current setup token. False once setup is complete."""
    stored = _get(TOKEN_DIGEST)
    if not isinstance(token, str) or not token or not isinstance(stored, str):
        return False
    return hmac.compare_digest(digest(token), stored)


def _write_token_file(token):
    """Write ``token`` to ``token_path()`` with mode 0600, replacing the old file at once."""
    path = token_path()
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".setup-token-")
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(token + "\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _remove_token_file():
    token_path().unlink(missing_ok=True)


def _read_token_file():
    try:
        return token_path().read_text().strip()
    except OSError:
        return None


def _lock():
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK_KEY])


def _issue():
    """A new token: its digest in the database, the token in the file. Under ``_lock``."""
    token = secrets.token_urlsafe(TOKEN_BYTES)
    _set(TOKEN_DIGEST, digest(token))
    _write_token_file(token)
    return token


def ensure_token():
    """The setup token while setup is open, or None once it is complete.

    The token in the file is kept while it matches the stored digest, so a restart prints the
    same token. Without a file, or with one that doesn't match, a new token replaces the old.
    Once setup is complete, a leftover file is removed."""
    with transaction.atomic():
        _lock()
        if is_complete():
            _remove_token_file()
            return None
        token = _read_token_file()
        if token and check_token(token):
            return token
        return _issue()


def reset():
    """Reopen setup (``taflor setup reset``): clear ``setup.completed_at`` and issue a new token,
    which replaces any earlier one. Returns the token."""
    with transaction.atomic():
        _lock()
        _set(COMPLETED_AT, None)
        return _issue()


def complete():
    """Lock setup (the wizard's last step): set ``setup.completed_at``, drop the token's digest
    and remove the token file. Returns the timestamp."""
    with transaction.atomic():
        _lock()
        now = timezone.now().isoformat()
        _set(COMPLETED_AT, now)
        InstanceSetting.objects.filter(key=TOKEN_DIGEST).delete()
        _remove_token_file()
        return now
