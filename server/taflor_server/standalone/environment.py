"""Values of the environment that may come from a file, and the generated secret key.

``env_value("SECRET_KEY")`` is ``SECRET_KEY``, or the content of the file ``SECRET_KEY_FILE``
names: Docker and Kubernetes mount their secrets as files (``/run/secrets/<name>``), and a
variable that names the file keeps the secret out of the container's environment. Setting both
is a mistake that stops the start, and so is a file that can't be read. One line break at the end
of the file is dropped, as an editor or ``echo`` leaves it there.

The standalone settings read the server's secrets this way (``SECRET_KEY``,
``DATABASE_PASSWORD``, ``REDIS_URL``, ``EMAIL_URL``, the 3D import keys), ``operator.from_env``
every instance setting, ``accounts.providers`` the OIDC client secrets and the unattended setup
the administrator's password (``setup.unattended``).

``stored_secret_key`` is the secret key of an instance whose operator sets none: generated once
into ``secret-key`` in the data directory, mode 0600, and read from there on every later start.
The settings use it outside ``DEBUG`` when neither ``SECRET_KEY`` nor ``SECRET_KEY_FILE`` is set.
Imported by the settings: nothing here may import Django's models or settings.
"""

import logging
import os
import re
import secrets
import time
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

#: The suffix of the variable that names a file with the value.
FILE_SUFFIX = "_FILE"
#: The generated secret key's file in the data directory.
SECRET_KEY_FILE_NAME = "secret-key"
#: 50 random bytes as URL-safe base64, longer than Django's own 50 characters.
SECRET_KEY_BYTES = 50
#: How long a reader waits for another process to finish writing a new key file.
WRITE_WAIT_SECONDS = 5
#: A key file without its final line break and shorter than this is a cut-off write.
MIN_KEY_LENGTH = 32

logger = logging.getLogger(__name__)


def env_value(name, environ=None):
    """``name`` from the environment, or the content of the file ``<name>_FILE`` names, or ""
    when neither is set. ``ImproperlyConfigured`` when both are set or the file can't be read."""
    environ = os.environ if environ is None else environ
    value = environ.get(name) or ""
    path = environ.get(name + FILE_SUFFIX) or ""
    if not path:
        return value
    if value:
        raise ImproperlyConfigured(
            f"Set {name} or {name}{FILE_SUFFIX}, not both: {name}{FILE_SUFFIX} names a file "
            f"with the value of {name}."
        )
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ImproperlyConfigured(
            f"{name}{FILE_SUFFIX} names {path}, which can't be read: {error}"
        ) from None
    return text.removesuffix("\n").removesuffix("\r")


def env_whole_number(name, default, environ=None):
    """``name`` from the environment as a whole number of 1 or more, or ``default`` when it is
    not set or empty. ``ImproperlyConfigured`` for anything else."""
    value = (os.environ if environ is None else environ).get(name) or ""
    if not value:
        return default
    # At most nine digits: more is a slip, and int() of a very long text fails by itself.
    if not re.fullmatch(r"[0-9]{1,9}", value) or int(value) < 1:
        raise ImproperlyConfigured(
            f"{name} must be a whole number of 1 or more, not {value!r}."
        )
    return int(value)


class _CrashedWrite(Exception):
    """The key file is empty and nobody writes it any more: a start crashed between creating
    it and writing the key. ``inode`` is the file's, so only that file is removed."""

    def __init__(self, inode):
        super().__init__(inode)
        self.inode = inode


def stored_secret_key(data_dir):
    """The secret key in ``<data_dir>/secret-key``, generated there on the first call. Two
    processes that start at once agree on one key: the file is created exclusively
    (``O_CREAT | O_EXCL`` on its final name, which NFS and other network volumes support, unlike
    hard links), and the loser reads the winner's. The key ends with a line break, written in one
    go: a reader that finds a fresh file without it waits for the writer (``_read_key``).

    A start that crashed after creating the file leaves it empty. An empty file is never a key,
    so once nobody writes it any more it is removed with a warning and the key generated again:
    the next start of a container that restarts on failure recovers by itself. A write that
    fails removes its file at once. ``ImproperlyConfigured`` when the directory can't take the
    file, or for a file that holds a cut-off key."""
    path = Path(data_dir) / SECRET_KEY_FILE_NAME
    # Read, else create; a file another process created meanwhile is read on the next round.
    for _round in range(3):
        try:
            return _read_key(path)
        except FileNotFoundError:
            pass
        except _CrashedWrite as crashed:
            _remove_crashed(path, crashed.inode)
        except OSError as error:
            raise _unusable(path, error) from None
        key = secrets.token_urlsafe(SECRET_KEY_BYTES)
        try:
            path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        except OSError as error:
            raise _unusable(path, error) from None
        try:
            data = (key + "\n").encode()
            while data:
                data = data[os.write(descriptor, data) :]
            os.fsync(descriptor)
        except OSError as error:
            # An empty or half-written file would stop every later start.
            path.unlink(missing_ok=True)
            raise _unusable(path, error) from None
        finally:
            os.close(descriptor)
        return key
    raise ImproperlyConfigured(
        f"{path} keeps changing while Taflor reads it. Set SECRET_KEY, or stop the other "
        "processes that start on this data directory and try again."
    )


def _read_key(path):
    """The key in ``path``. A file younger than ``WRITE_WAIT_SECONDS`` without its final line
    break is still being written by another process: read it again until it is complete or that
    time has passed. Then an empty file raises ``_CrashedWrite``, and a key without its line
    break that is shorter than ``MIN_KEY_LENGTH`` is refused as cut off. An operator's own key
    of that length or longer may lack the line break."""
    deadline = time.monotonic() + WRITE_WAIT_SECONDS
    while True:
        text = path.read_text(encoding="utf-8")
        status = path.stat()
        complete = text.endswith("\n")
        if (
            complete
            or time.time() - status.st_mtime >= WRITE_WAIT_SECONDS
            or time.monotonic() >= deadline
        ):
            break
        time.sleep(0.05)
    key = text.strip()
    if not key:
        raise _CrashedWrite(status.st_ino)
    if not complete and len(key) < MIN_KEY_LENGTH:
        raise ImproperlyConfigured(
            f"{path} holds a secret key of {len(key)} characters without a line break at the "
            "end, which looks cut off. Delete the file to have Taflor generate a new key, or "
            f"set SECRET_KEY to a key of at least {MIN_KEY_LENGTH} characters."
        )
    return key


def _remove_crashed(path, inode):
    """Remove the empty key file ``inode`` that a crashed start left, unless another process
    has replaced it with a file of its own meanwhile."""
    try:
        if path.stat().st_ino != inode:
            return
        path.unlink()
    except FileNotFoundError:
        return
    except OSError as error:
        raise _unusable(path, error) from None
    logger.warning(
        "%s was empty, left by a start that crashed while it wrote the secret key. Taflor "
        "removed it and generates a new key. Sessions from before end.",
        path,
    )


def _unusable(path, error):
    return ImproperlyConfigured(
        f"Taflor keeps its generated secret key in {path}, which can't be used: {error}. Set "
        "SECRET_KEY (or SECRET_KEY_FILE), or make the data directory writable."
    )
