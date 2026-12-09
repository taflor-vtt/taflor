"""The OIDC providers of an instance (SPEC §4.2, decided 2026-12-08).

A provider comes from one of two places:

- ``[auth.oidc.<name>]`` in ``taflor.toml`` (or its preset), which locks it: the management UI
  shows it and changes nothing::

      [auth.oidc.phasesix]
      label = "PhaseSix"
      issuer = "https://phasesix.org"
      client_id = "taflor-nordlicht"
      scopes = ["openid", "profile"]
      create_accounts = false

- the instance setting ``auth.oidc`` in the database, which the Users and auth screen writes:
  ``{<name>: {label, issuer, client_id, scopes, create_accounts}}``. A name the file sets wins.

A ``client_secret`` comes only from the file or from the variable
``TAFLOR_AUTH_OIDC_<NAME>_CLIENT_SECRET`` (the name in capitals, ``_`` for ``-``) or the file
that variable with ``_FILE`` names (``environment.env_value``), never from the database. A public client with PKCE, such as a host's "Log in with …" (§12.4), has none.

A provider is a login method ``oidc:<name>`` (``methods``) once ``auth.methods`` lists it.
``create_accounts`` lets a first login make an account (default off). Following an invite always
may make one, since the invite admits the person.

This module imports no models at import time: the operator file's parser checks providers with
``check``.
"""

import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from taflor_server.standalone.environment import env_value

logger = logging.getLogger(__name__)

#: The setting and the method prefix.
SETTING = "auth.oidc"
METHOD_PREFIX = "oidc:"
#: A provider's name: lower-case letters, digits and inner hyphens, at most 40 characters.
NAME_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?")
#: A scope token (RFC 6749 §3.3), without spaces or quotes.
SCOPE_RE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]{1,64}")
DEFAULT_SCOPES = ("openid", "profile", "email")
FIELDS = ("label", "issuer", "client_id", "client_secret", "scopes", "create_accounts")
MAX_TEXT = 255
MAX_LABEL = 80


@dataclass(frozen=True)
class Provider:
    """A provider as the login uses it. ``locked`` names who set it in the operator file
    (``"taflor.toml"`` or ``"preset <name>"``), None for one from the database. The secret is
    left out of the ``repr``, so no error page or log shows it."""

    name: str
    label: str
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    scopes: tuple
    create_accounts: bool
    locked: str | None = None

    @property
    def method_id(self):
        return METHOD_PREFIX + self.name

    @property
    def discovery_url(self):
        return self.issuer.rstrip("/") + "/.well-known/openid-configuration"


def secret_env(name):
    """The variable that holds the client secret of provider ``name``."""
    return f"TAFLOR_AUTH_OIDC_{name.upper().replace('-', '_')}_CLIENT_SECRET"


def _text(data, field, *, required, limit=MAX_TEXT):
    value = data.get(field)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be text")
    if len(value) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    return value.strip()


def check_issuer(value):
    """``value`` when it is an https URL without user, query or fragment, else ``ValueError``."""
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise ValueError(
            "issuer must be an https URL without user, query or fragment, "
            'e.g. "https://id.example.org"'
        )
    return value


def clean(name, data, *, secret_allowed):
    """The fields of provider ``name`` from ``data``, checked and filled with their defaults.
    ``ValueError`` names what is wrong. ``client_secret`` only where ``secret_allowed`` (the
    operator file), so a secret never comes from the database."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError(
            f"{name!r} is no provider name: lower-case letters, digits and inner hyphens, "
            "at most 40 characters"
        )
    if not isinstance(data, dict):
        raise ValueError(f"provider {name} must be a table of settings")
    unknown = sorted(set(data) - set(FIELDS))
    if unknown:
        raise ValueError(
            f"provider {name}: {', '.join(unknown)} is no setting. "
            f"The settings are {', '.join(FIELDS)}"
        )
    if "client_secret" in data and not secret_allowed:
        raise ValueError(
            f"provider {name}: a client secret comes only from taflor.toml or {secret_env(name)}"
        )
    try:
        cleaned = {
            "label": _text(data, "label", required=False, limit=MAX_LABEL) or name,
            "issuer": check_issuer(_text(data, "issuer", required=True)),
            "client_id": _text(data, "client_id", required=True),
            "client_secret": _text(data, "client_secret", required=False),
        }
        scopes = data.get("scopes", list(DEFAULT_SCOPES))
        if not isinstance(scopes, list) or not all(
            isinstance(scope, str) and SCOPE_RE.fullmatch(scope) for scope in scopes
        ):
            raise ValueError(
                'scopes must be a list of scopes, e.g. ["openid", "profile"]'
            )
        if "openid" not in scopes:
            raise ValueError('scopes must name "openid"')
        cleaned["scopes"] = tuple(dict.fromkeys(scopes))
        create = data.get("create_accounts", False)
        if not isinstance(create, bool):
            raise ValueError("create_accounts must be true or false")
        cleaned["create_accounts"] = create
    except ValueError as error:
        raise ValueError(f"provider {name}: {error}") from None
    return cleaned


def check(value):
    """The operator file's ``[auth.oidc.*]`` tables: ``ValueError`` for the first wrong one."""
    if not isinstance(value, dict):
        raise ValueError("must be tables [auth.oidc.<name>]")
    for name, data in value.items():
        clean(name, data, secret_allowed=True)


def providers():
    """Every provider of the instance by name: the operator file's (locked), then the
    database's under other names. A provider in the database that doesn't pass ``clean`` is
    left out with a warning. The secret comes from env first, then from the file."""
    from taflor_server.standalone import operator
    from taflor_server.standalone.models import InstanceSetting

    found = {}
    from_file = operator.from_file(SETTING)
    if from_file is not None:
        tables, origin = from_file
        for name, data in tables.items():
            found[name] = (clean(name, data, secret_allowed=True), origin)
    row = (
        InstanceSetting.objects.filter(key=SETTING)
        .values_list("value", flat=True)
        .first()
    )
    if isinstance(row, dict):
        for name, data in row.items():
            if name in found:
                continue
            try:
                found[name] = (clean(name, data, secret_allowed=False), None)
            except ValueError as error:
                logger.warning("The stored OIDC provider is left out: %s", error)
    return {
        name: Provider(
            name=name,
            label=fields["label"],
            issuer=fields["issuer"],
            client_id=fields["client_id"],
            client_secret=env_value(secret_env(name)) or fields["client_secret"],
            scopes=fields["scopes"],
            create_accounts=fields["create_accounts"],
            locked=origin,
        )
        for name, (fields, origin) in sorted(found.items())
    }
