"""E-mail of a standalone instance: ``EMAIL_URL`` (SPEC §4.2, M2 user decision 5).

An instance sends mail for one thing, the password reset of instance accounts, and
``taflor doctor --send-test-mail`` checks it. Invites stay links, and game accounts get a new
password from their game master. Without ``EMAIL_URL`` an instance sends nothing and offers no
reset.

``EMAIL_URL`` takes three forms:

- ``smtp://user:password@host:port?from=taflor@example.org``: SMTP with STARTTLS, port 587 by
  default. ``starttls=false`` turns STARTTLS off, for a relay on the same machine (port 25 by
  default then).
- ``smtps://user:password@host:port?from=…``: SMTP over TLS, port 465 by default.
- ``console://``: mails go to the log, for development.

User and password are optional and percent-encoded where they hold ``@``, ``:`` or ``/``. The
sender is ``from``, or the user when that is an address. The settings import this module, so
it imports no models.
"""

from urllib.parse import parse_qs, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

#: What an instance without ``EMAIL_URL`` sends: nothing.
NO_MAIL = {"EMAIL_BACKEND": "django.core.mail.backends.dummy.EmailBackend"}
TIMEOUT_SECONDS = 15


def email_settings(url):
    """Django's ``EMAIL_*`` settings for ``url`` (``EMAIL_URL``), plus ``DEFAULT_FROM_EMAIL``
    and ``SERVER_EMAIL``. ``NO_MAIL`` for an empty ``url``. Raises ``ImproperlyConfigured``
    for a URL it can't use. The message never repeats the URL, which may hold a password."""
    if not url:
        return dict(NO_MAIL)
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ImproperlyConfigured(
            "EMAIL_URL isn't a URL such as smtps://user:password@host?from=address."
        ) from None
    scheme = parts.scheme.lower()
    if scheme == "console":
        return {
            "EMAIL_BACKEND": "django.core.mail.backends.console.EmailBackend",
            "DEFAULT_FROM_EMAIL": "taflor@localhost",
            "SERVER_EMAIL": "taflor@localhost",
        }
    if scheme not in {"smtp", "smtps"}:
        raise ImproperlyConfigured(
            "EMAIL_URL must start with smtp://, smtps:// or console://."
        )
    if not parts.hostname:
        raise ImproperlyConfigured("EMAIL_URL names no mail server.")
    query = parse_qs(parts.query, keep_blank_values=True)
    unknown = sorted(set(query) - {"from", "starttls"})
    if unknown:
        raise ImproperlyConfigured(
            f"EMAIL_URL has unknown parameters: {', '.join(unknown)}. It takes from and "
            "starttls."
        )
    user = unquote(parts.username or "")
    password = unquote(parts.password or "")
    sender = (query.get("from") or [""])[-1] or (user if "@" in user else "")
    if not sender or "@" not in sender:
        raise ImproperlyConfigured(
            "EMAIL_URL needs a sender: add ?from=<address>, e.g. "
            "smtps://user:password@host?from=taflor@example.org."
        )
    starttls = True
    if scheme == "smtp" and "starttls" in query:
        flag = query["starttls"][-1].lower()
        if flag not in {"true", "false"}:
            raise ImproperlyConfigured("EMAIL_URL: starttls must be true or false.")
        starttls = flag == "true"
    elif scheme == "smtps" and "starttls" in query:
        raise ImproperlyConfigured(
            "EMAIL_URL: smtps:// is TLS from the start, starttls is for smtp://."
        )
    if scheme == "smtps":
        default_port, tls, ssl = 465, False, True
    else:
        default_port, tls, ssl = (587 if starttls else 25), starttls, False
    return {
        "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "EMAIL_HOST": parts.hostname,
        "EMAIL_PORT": port or default_port,
        "EMAIL_HOST_USER": user,
        "EMAIL_HOST_PASSWORD": password,
        "EMAIL_USE_TLS": tls,
        "EMAIL_USE_SSL": ssl,
        "EMAIL_TIMEOUT": TIMEOUT_SECONDS,
        "DEFAULT_FROM_EMAIL": sender,
        "SERVER_EMAIL": sender,
    }


def describe(url):
    """``url`` for the operator without user and password: ``smtps://mail.example.org:465``,
    or ``off``."""
    if not url:
        return "off (no EMAIL_URL)"
    parts = urlsplit(url)
    if parts.scheme.lower() == "console":
        return "console:// (mails go to the log)"
    return (
        f"{parts.scheme.lower()}://{parts.hostname}:{email_settings(url)['EMAIL_PORT']}"
    )


def mail_on():
    """Whether the instance sends mail (``EMAIL_URL`` is set)."""
    from django.conf import settings

    return bool(getattr(settings, "EMAIL_URL", ""))
