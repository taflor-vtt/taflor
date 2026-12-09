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
import tempfile
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

#: The suffix of the variable that names a file with the value.
FILE_SUFFIX = "_FILE"
#: The generated secret key's file in the data directory.
SECRET_KEY_FILE_NAME = "secret-key"
#: 50 random bytes as URL-safe base64, longer than Django's own 50 characters.
SECRET_KEY_BYTES = 50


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
    processes that start at once agree on one key: the file is created exclusively, and the
    loser reads the winner's. ``ImproperlyConfigured`` when the directory can't take the file."""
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
        # Written in full to a file of its own, then linked into place: the link fails when
        # another process was first, and nobody ever reads a half-written key.
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".secret-key-")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(key + "\n")
            os.link(temporary, path)
        finally:
            os.unlink(temporary)
    except FileExistsError:
        try:
            return _read_key(path)
        except OSError as error:
            raise _unusable(path, error) from None
    except OSError as error:
        raise _unusable(path, error) from None
    return key


def _read_key(path):
    key = path.read_text(encoding="utf-8").strip()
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
