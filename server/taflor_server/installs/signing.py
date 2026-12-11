"""The signature of the official registry index (SPEC §10.12).

The registry's CI signs the index with ed25519 (RFC 8032) over its canonical bytes: the index
object without ``signatures``, serialised as RFC 8785 (JCS). The instance parses what it
fetched, drops ``signatures`` and canonicalises the rest again, so the signature covers exactly
the data it then uses. For the data the official index may hold, JCS equals JSON with sorted
keys, no whitespace and UTF-8 text (``canonical``). ``parse`` refuses what would break that
equality: a number with a fraction or an exponent, NaN and Infinity, an integer beyond ±2^53,
an object key that isn't ASCII and text that isn't valid Unicode.

The keys are minisign public keys, as the second line of a ``.pub`` file holds them: base64 of
``Ed``, the 8-byte key id and the 32-byte public key. ``keyId`` in a signature is the id as
minisign prints it, the 8 bytes read as a little-endian number in 16 upper-case hex digits. The
instance only reports it: it tries every trusted key on every signature, so the byte order
can't refuse a good index.

``REGISTRY_KEYS`` are the keys this release ships: the CI's key and a backup key whose private
half stays offline, for the day the CI key is lost. The setting ``TABLE_REGISTRY_KEYS``, a list
of such strings, replaces them (tests, a registry of one's own).

``check`` runs every rule on fetched bytes and returns the ``Accepted`` index, or raises
``IndexRefused``, a ``FetchError``, with the reason the management UI shows. The rules don't
depend on what is signed, so RG-2's server extensions use the same check.
"""

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import datetime, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _

from taflor_server.installs.fetch import FetchError

#: The registry CI's public key, id 10752545BCEBBCD6 (taflor-registry ``keys/10752545BCEBBCD6.pub``).
CI_KEY = "RWTWvOu8RSV1EObkNId+38B1ckOcfIfLEqc1UReJ5h77OZ0mtv6yzrA8"
#: The spare, id 74516BB28BC99427 (``keys/74516BB28BC99427.pub``): its private half stays offline
#: and unused, for the day the CI key is lost.
BACKUP_KEY = "RWQnlMmLsmtRdMxNnuTYOB5983JgxUEtBOlAXpEsCcr+DXS2iXi9xlmr"

#: The registry's public keys this release trusts: the CI's key, then the offline backup key.
#: A new key ships here in a release before the index is signed with it (SPEC §10.12).
REGISTRY_KEYS = (CI_KEY, BACKUP_KEY)

#: How far ``generated`` may lie in the future, for clocks that differ a little.
CLOCK_SKEW = timedelta(minutes=5)
#: JCS writes integers beyond this as floating-point numbers, Python writes every digit.
MAX_SAFE_INTEGER = 2**53 - 1

_MINISIGN_ALGORITHM = b"Ed"


class IndexRefused(FetchError):
    """The official index failed a rule of §10.12. The message says which."""


class NoTrustedKeys(IndexRefused):
    """This Taflor has no key to check the official index with: ``TABLE_REGISTRY_KEYS`` is set
    to an empty list (the test settings do that). Nothing is fetched then."""


@dataclass(frozen=True)
class Key:
    key_id: str
    public: Ed25519PublicKey


@dataclass(frozen=True)
class Accepted:
    """An index that passed ``check``: the parsed ``index``, its ``generated`` and
    ``expires``, and the ``key_id`` of the key that verified it."""

    index: dict
    generated: datetime
    expires: datetime
    key_id: str


def key_from_minisign(text):
    """The ``Key`` of a minisign public key (the base64 line of a ``.pub`` file). ValueError
    when it isn't one."""
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("not base64") from None
    if len(raw) != 42 or raw[:2] != _MINISIGN_ALGORITHM:
        raise ValueError("not a minisign ed25519 public key")
    key_id = int.from_bytes(raw[2:10], "little")
    return Key(f"{key_id:016X}", Ed25519PublicKey.from_public_bytes(raw[10:]))


def trusted_keys():
    """The keys the official index must be signed with: ``TABLE_REGISTRY_KEYS`` or the
    shipped ``REGISTRY_KEYS``, empty entries left out. ``IndexRefused`` for a
    setting that holds something else than minisign public keys."""
    configured = getattr(settings, "TABLE_REGISTRY_KEYS", None)
    texts = REGISTRY_KEYS if configured is None else configured
    if isinstance(texts, str) or not isinstance(texts, (list, tuple)):
        texts = [texts]
    keys = []
    for text in texts:
        if not text:
            continue
        try:
            keys.append(key_from_minisign(str(text)))
        except ValueError:
            raise IndexRefused(
                _(
                    "TABLE_REGISTRY_KEYS holds %(value)s, which is no minisign public key "
                    "(the base64 line of a .pub file)."
                )
                % {"value": repr(str(text))[:60]}
            ) from None
    return keys


def usable_keys():
    """``trusted_keys()``, or ``NoTrustedKeys`` when there are none."""
    keys = trusted_keys()
    if not keys:
        raise NoTrustedKeys(
            _("This Taflor trusts no registry key yet, so it can't check the index.")
        )
    return keys


def _refuse_number(text):
    raise IndexRefused(
        _("The index holds the number %(number)s, which isn't a whole number.")
        % {"number": text}
    )


def _check_values(value):
    """Refuse integers JCS would write differently, keys that aren't ASCII and text that
    isn't valid Unicode (a lone surrogate)."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, bool) or item is None:
            continue
        if isinstance(item, int):
            if abs(item) > MAX_SAFE_INTEGER:
                raise IndexRefused(
                    _("The index holds the number %(number)s, which is too large.")
                    % {"number": item}
                )
        elif isinstance(item, str):
            try:
                item.encode("utf-8")
            except UnicodeEncodeError:
                raise IndexRefused(
                    _("The index holds text that isn't valid.")
                ) from None
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            for key in item:
                if not key.isascii():
                    raise IndexRefused(
                        _("The index holds a field name that isn't ASCII.")
                    )
            stack.extend(item.values())


def parse(data):
    """The index in ``data`` (bytes), parsed under the rules above. ``IndexRefused``
    otherwise."""
    try:
        value = json.loads(
            data, parse_float=_refuse_number, parse_constant=_refuse_number
        )
    except (ValueError, RecursionError):
        raise IndexRefused(_("The index is no valid JSON.")) from None
    if not isinstance(value, dict):
        raise IndexRefused(_("The index is no JSON object."))
    _check_values(value)
    return value


def canonical(value):
    """The JCS bytes of ``value``, data that ``parse`` accepted."""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def verify(index, keys):
    """The id of the first key in ``keys`` that verifies one of ``index``'s signatures.
    ``IndexRefused`` when none does."""
    if not keys:
        raise NoTrustedKeys(
            _("This Taflor trusts no registry key yet, so it can't check the index.")
        )
    envelopes = index.get("signatures")
    if not isinstance(envelopes, list) or not envelopes:
        raise IndexRefused(_("The index is not signed."))
    message = canonical({key: v for key, v in index.items() if key != "signatures"})
    for envelope in envelopes:
        if not isinstance(envelope, dict) or envelope.get("algorithm") != "ed25519":
            continue
        try:
            signature = base64.b64decode(str(envelope.get("value")), validate=True)
        except (binascii.Error, ValueError):
            continue
        if len(signature) != 64:
            continue
        for key in keys:
            try:
                key.public.verify(signature, message)
            except InvalidSignature:
                continue
            return key.key_id
    raise IndexRefused(
        _("No signature of the index verifies with a key this Taflor trusts.")
    )


def _timestamp(index, name):
    value = index.get(name)
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        raise IndexRefused(
            _("The index has no valid %(field)s time.") % {"field": name}
        )
    return moment


def check(data, *, newest=None, now=None, keys=None):
    """``data`` (the fetched bytes) as an ``Accepted`` index: valid under ``parse``, signed
    with a trusted key (``keys``, by default ``trusted_keys()``), not expired, ``generated``
    at most ``CLOCK_SKEW`` ahead of ``now`` and not older than ``newest``, the newest
    ``generated`` accepted before. ``IndexRefused`` with the reason otherwise."""
    now = now or timezone.now()
    index = parse(data)
    key_id = verify(index, trusted_keys() if keys is None else keys)
    generated = _timestamp(index, "generated")
    expires = _timestamp(index, "expires")
    if expires <= now:
        raise IndexRefused(
            _("The index expired at %(time)s.") % {"time": expires.isoformat()}
        )
    if generated > now + CLOCK_SKEW:
        raise IndexRefused(
            _("The index says it was made at %(time)s, which is in the future.")
            % {"time": generated.isoformat()}
        )
    if newest is not None and generated < newest:
        raise IndexRefused(
            _(
                "The index was made at %(time)s, before the one accepted last "
                "(%(newest)s). A mirror may serve an old copy."
            )
            % {"time": generated.isoformat(), "newest": newest.isoformat()}
        )
    return Accepted(index=index, generated=generated, expires=expires, key_id=key_id)
