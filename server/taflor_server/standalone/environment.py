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

import os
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


def stored_secret_key(data_dir):
    """The secret key in ``<data_dir>/secret-key``, generated there on the first call. Two
    processes that start at once agree on one key: the file is created exclusively
    (``O_CREAT | O_EXCL`` on its final name, which NFS and other network volumes support, unlike
    hard links), and the loser reads the winner's. The key ends with a line break, written in one
    go: a reader that finds a fresh file without it waits for the writer (``_read_key``).
    ``ImproperlyConfigured`` when the directory can't take the file."""
    path = Path(data_dir) / SECRET_KEY_FILE_NAME
    try:
        return _read_key(path)
    except FileNotFoundError:
        pass
    except OSError as error:
        raise _unusable(path, error) from None
    key = secrets.token_urlsafe(SECRET_KEY_BYTES)
    try:
        path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        try:
            return _read_key(path)
        except OSError as error:
            raise _unusable(path, error) from None
    except OSError as error:
        raise _unusable(path, error) from None
    try:
        data = (key + "\n").encode()
        while data:
            data = data[os.write(descriptor, data) :]
        os.fsync(descriptor)
    except OSError as error:
        raise _unusable(path, error) from None
    finally:
        os.close(descriptor)
    return key


def _read_key(path):
    """The key in ``path``. A file younger than ``WRITE_WAIT_SECONDS`` without its final line
    break is still being written by another process: read it again until it is complete or that
    time has passed. An older file is the operator's and may lack the line break."""
    deadline = time.monotonic() + WRITE_WAIT_SECONDS
    while True:
        text = path.read_text(encoding="utf-8")
        if (
            text.endswith("\n")
            or time.time() - path.stat().st_mtime >= WRITE_WAIT_SECONDS
            or time.monotonic() >= deadline
        ):
            break
        time.sleep(0.05)
    key = text.strip()
    if not key:
        raise ImproperlyConfigured(
            f"{path} is empty. Delete it to have Taflor generate a new secret key, or set "
            "SECRET_KEY."
        )
    return key


def _unusable(path, error):
    return ImproperlyConfigured(
        f"Taflor keeps its generated secret key in {path}, which can't be used: {error}. Set "
        "SECRET_KEY (or SECRET_KEY_FILE), or make the data directory writable."
    )
