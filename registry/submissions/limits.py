"""The service's rate limits.

On taflor.org traefik publishes its ports through swarm's ingress mesh, so every client reaches
nginx and the service from an ingress address (10.0.0.x). A limit per client address would be one
limit for everyone, so nothing here keys on the address:

- The maintainers' login counts failed attempts per user name, and a generous cap on all of
  them stops a flood. A browser that has logged in to a name before carries a signed cookie
  (``DEVICE_COOKIE``). Its attempts at that name count for that browser alone, so neither a
  flood nor someone who knows a maintainer's name can lock that maintainer out.
- The form counts confirmation mails per mailbox (``sender_of``) and all submissions an hour.

Names and addresses are kept only as keyed hashes (``keyed``).
"""

import hashlib
import hmac
import secrets
import unicodedata
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core import signing

from submissions.models import LoginFailure, Submission

DEVICE_COOKIE = "registry_device"
DEVICE_SALT = "submissions.limits.device"


def keyed(kind, value):
    """A keyed hash of ``value``: the same for the same value, and the value itself is never
    stored."""
    return hmac.new(settings.SECRET_KEY.encode(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()


def normal_name(name):
    return unicodedata.normalize("NFKC", name or "").strip().casefold()


def normal_email(address):
    """The mailbox of ``address``: lower case, without a ``+tag``, which lands in the same
    mailbox at most providers."""
    address = unicodedata.normalize("NFKC", address or "").strip().casefold()
    local, at, domain = address.rpartition("@")
    if not at:
        return address
    return f"{local.split('+', 1)[0]}@{domain}"


def sender_of(email):
    return keyed("email", normal_email(email))


# -- the form ------------------------------------------------------------------


def form_flooded():
    """Whether the form took ``SUBMISSIONS_PER_HOUR`` submissions in the last hour, from
    everyone together."""
    since = datetime.now(UTC) - timedelta(hours=1)
    count = Submission.objects.filter(origin=Submission.Origin.FORM, created__gte=since).count()
    return count >= settings.SUBMISSIONS_PER_HOUR


def mailed_often(sender):
    """Whether the mailbox ``sender`` got ``MAILS_PER_ADDRESS`` confirmation mails today."""
    since = datetime.now(UTC) - timedelta(days=1)
    count = Submission.objects.filter(sender=sender, created__gte=since).count()
    return count >= settings.MAILS_PER_ADDRESS


# -- the login -----------------------------------------------------------------


def _device_nonce(request, name):
    """The nonce of the request's device cookie when it was given at a login to ``name``, or
    ""."""
    raw = request.COOKIES.get(DEVICE_COOKIE)
    if not raw:
        return ""
    try:
        data = signing.loads(raw, salt=DEVICE_SALT, max_age=timedelta(days=settings.DEVICE_DAYS))
    except signing.BadSignature:
        return ""
    if not isinstance(data, dict) or data.get("u") != normal_name(name) or not isinstance(data.get("n"), str):
        return ""
    return data["n"]


def login_bucket(request, name):
    """``(scope, key)`` that a login attempt at ``name`` counts against: the browser's own
    with a device cookie for that name, else the name's."""
    nonce = _device_nonce(request, name)
    if nonce:
        return LoginFailure.Scope.DEVICE, keyed("device", nonce)
    return LoginFailure.Scope.NAME, keyed("name", normal_name(name))


def login_blocked(scope, key):
    """Whether an attempt in this bucket gets 429: its own failures reached ``LOGIN_FAILURES``,
    or, without a device cookie, all such failures reached ``LOGIN_GLOBAL_FAILURES``."""
    since = datetime.now(UTC) - timedelta(minutes=settings.LOGIN_WINDOW_MINUTES)
    recent = LoginFailure.objects.filter(at__gte=since)
    if recent.filter(scope=scope, key=key).count() >= settings.LOGIN_FAILURES:
        return True
    if scope == LoginFailure.Scope.NAME:
        return recent.filter(scope=scope).count() >= settings.LOGIN_GLOBAL_FAILURES
    return False


def remember_device(request, response, name):
    """After a login: the device cookie for ``name``, keeping the nonce of one the browser
    already has for it."""
    nonce = _device_nonce(request, name) or secrets.token_urlsafe(18)
    value = signing.dumps({"u": normal_name(name), "n": nonce}, salt=DEVICE_SALT)
    response.set_cookie(
        DEVICE_COOKIE,
        value,
        max_age=int(timedelta(days=settings.DEVICE_DAYS).total_seconds()),
        path="/registry/review/",
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )
