"""Semantic versions and npm-style ranges (SPEC §3.7, §7.3, §7.4): whether a
plugin's ``api`` range takes this server's plugin API, and whether an
installed version meets a ``requires`` entry.

Versions are strict semver 2.0.0 (``1.2.3``, ``1.2.3-beta.1``,
``1.2.3+build``). A build part is ignored when comparing.

Ranges follow npm (node-semver), with these forms:

- comparators ``<``, ``<=``, ``>``, ``>=`` and ``=`` (or none) before a
  version, with or without a space between, a leading ``v`` allowed
- partial versions and X-ranges: ``1``, ``1.2``, ``1.x``, ``1.2.*``, ``*``,
  ``x`` and the empty range (any version)
- ``~1.2.3`` (patch updates), ``^1.2.3`` (no change of the first part that
  isn't 0), with partial versions too (``^1.2``, ``~1``, ``^0.0``)
- hyphen ranges ``1.2 - 2.3.4``
- comparators joined by spaces (all must hold) and sets joined by ``||``
  (one must hold)

A pre-release version (``2.0.0-beta.1``) meets a range only when one of the
set's comparators names a pre-release of the same ``major.minor.patch``, as
in npm without ``includePrerelease``.

Refused with ``ValueError``: anything else, such as npm's loose versions
(``1.2.3beta``), ``~>``, X-ranges with a pre-release (``1.x-beta``), a
comparator or ``~``/``^`` on a hyphen range's side, and leading zeros.
"""

import re
from dataclasses import dataclass
from functools import total_ordering

_NUMBER = r"0|[1-9]\d*"
_IDENTIFIER = r"0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*"
_PRERELEASE = rf"(?:{_IDENTIFIER})(?:\.(?:{_IDENTIFIER}))*"
_BUILD = r"[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*"
_VERSION_RE = re.compile(
    rf"^({_NUMBER})\.({_NUMBER})\.({_NUMBER})(?:-({_PRERELEASE}))?(?:\+({_BUILD}))?$"
)
_X = r"x|X|\*"
_PART = rf"{_NUMBER}|{_X}"
#: A partial version: ``1``, ``1.2``, ``1.x``, ``1.2.3-beta+build``.
_PARTIAL_RE = re.compile(
    rf"^v?({_PART})(?:\.({_PART})(?:\.({_PART})(?:-({_PRERELEASE}))?(?:\+({_BUILD}))?)?)?$"
)
_COMPARATOR_RE = re.compile(r"^(<=|>=|<|>|=|~|\^)?\s*(\S+)$")
_HYPHEN_RE = re.compile(r"^(\S+)\s+-\s+(\S+)$")


@total_ordering
@dataclass(frozen=True)
class Version:
    """A strict semver version; ordered by semver precedence."""

    major: int
    minor: int
    patch: int
    prerelease: tuple = ()

    @classmethod
    def parse(cls, text):
        """The version ``text``; ValueError unless it is strict semver."""
        match = _VERSION_RE.match(text) if isinstance(text, str) else None
        if match is None:
            raise ValueError(f"{text!r} is not a semantic version (like 1.2.3)")
        major, minor, patch, prerelease, _build = match.groups()
        return cls(int(major), int(minor), int(patch), _identifiers(prerelease))

    @property
    def release(self):
        return (self.major, self.minor, self.patch)

    def _key(self):
        # A release sorts after its pre-releases; numeric identifiers sort
        # before alphanumeric ones and by value.
        pre = tuple(
            (0, part, "") if isinstance(part, int) else (1, 0, part)
            for part in self.prerelease
        )
        return (self.release, not self.prerelease, pre)

    def __lt__(self, other):
        return self._key() < other._key()

    def __str__(self):
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(str(part) for part in self.prerelease)
        return text


def _identifiers(prerelease):
    if not prerelease:
        return ()
    return tuple(
        int(part) if part.isdigit() else part for part in prerelease.split(".")
    )


def parse_version(text):
    """``Version.parse``."""
    return Version.parse(text)


def is_version(text):
    """Whether ``text`` is a strict semver version."""
    return isinstance(text, str) and _VERSION_RE.match(text) is not None


@dataclass(frozen=True)
class Range:
    """An npm-style range: sets of comparators, one set must hold."""

    text: str
    sets: tuple

    @classmethod
    def parse(cls, text):
        """The range ``text``; ValueError for a form this module refuses."""
        if not isinstance(text, str):
            raise ValueError(f"{text!r} is not a version range")
        sets = tuple(_comparator_set(part.strip(), text) for part in text.split("||"))
        return cls(text, sets)

    def satisfied_by(self, version):
        """Whether ``version`` (a ``Version`` or its text) is in the range."""
        if isinstance(version, str):
            version = Version.parse(version)
        return any(_set_holds(comparators, version) for comparators in self.sets)


def parse_range(text):
    """``Range.parse``."""
    return Range.parse(text)


def is_range(text):
    """Whether ``text`` is a range this module takes."""
    try:
        Range.parse(text)
    except ValueError:
        return False
    return True


def satisfies(version, range_text):
    """Whether ``version`` is in ``range_text``; ValueError for a malformed
    version or range."""
    return Range.parse(range_text).satisfied_by(version)


#: The lowest version, ``0.0.0-0``.
_LOWEST = Version(0, 0, 0, (0,))


def _comparator_set(text, whole):
    if text == "":
        return ((">=", Version(0, 0, 0)),)
    hyphen = _HYPHEN_RE.match(text)
    if hyphen:
        return _hyphen(*hyphen.groups(), whole)
    # "> 1.2" is one comparator: join an operator with the version after it.
    tokens = re.sub(r"(<=|>=|<|>|=|~|\^)\s+", r"\1", text).split()
    comparators = []
    for token in tokens:
        comparators.extend(_comparator(token, whole))
    return tuple(comparators)


def _partial(text, whole):
    """``(major, minor, patch, prerelease)`` with None for each X part."""
    match = _PARTIAL_RE.match(text)
    if match is None:
        raise ValueError(f"{whole!r} is not a version range: {text!r} is no version")
    parts = []
    for part in match.groups()[:3]:
        parts.append(None if part is None or part in ("x", "X", "*") else int(part))
    # Once a part is X, every later one is too (1.x.3 means 1.x).
    for index in range(1, 3):
        if parts[index - 1] is None:
            parts[index] = None
    prerelease = _identifiers(match.group(4))
    if prerelease and None in parts:
        raise ValueError(
            f"{whole!r} is not a version range: {text!r} mixes x and a pre-release"
        )
    return (*parts, prerelease)


def _comparator(token, whole):
    match = _COMPARATOR_RE.match(token)
    if match is None:
        raise ValueError(f"{whole!r} is not a version range")
    operator, rest = match.groups()
    major, minor, patch, pre = _partial(rest, whole)
    if operator == "~":
        return _tilde(major, minor, patch, pre)
    if operator == "^":
        return _caret(major, minor, patch, pre)
    if major is None:
        # "*", or a comparator with "*": any version, or none for < and >.
        if operator in ("<", ">"):
            return (("<", _LOWEST),)
        return ((">=", Version(0, 0, 0)),)
    if minor is None or patch is None:
        low, high = _x_bounds(major, minor)
        if operator in (None, "="):
            return ((">=", low), ("<", high))
        if operator == ">":
            # As node-semver: ">1" is ">=2.0.0", without 2.0.0's pre-releases.
            return ((">=", Version(*high.release)),)
        if operator == ">=":
            return ((">=", low),)
        if operator == "<":
            # As node-semver: "<2" is "<2.0.0-0", below 2.0.0's pre-releases.
            return (("<", Version(*low.release, (0,))),)
        return (("<", high),)  # "<="
    return ((operator or "=", Version(major, minor, patch, pre)),)


def _x_bounds(major, minor):
    """The bounds of the X-range ``major[.minor].x``: ``>=low <high``."""
    if minor is None:
        return Version(major, 0, 0), Version(major + 1, 0, 0, (0,))
    return Version(major, minor, 0), Version(major, minor + 1, 0, (0,))


def _tilde(major, minor, patch, pre):
    if major is None:
        return ((">=", Version(0, 0, 0)),)
    if minor is None:
        return _x_comparators(major, None)
    low = Version(major, minor, patch or 0, pre)
    return ((">=", low), ("<", Version(major, minor + 1, 0, (0,))))


def _caret(major, minor, patch, pre):
    if major is None:
        return ((">=", Version(0, 0, 0)),)
    if minor is None:
        return _x_comparators(major, None)
    low = Version(major, minor, patch or 0, pre)
    if major > 0:
        high = Version(major + 1, 0, 0, (0,))
    elif minor > 0 or patch is None:
        high = Version(0, minor + 1, 0, (0,))
    else:
        high = Version(0, 0, patch + 1, (0,))
    return ((">=", low), ("<", high))


def _x_comparators(major, minor):
    low, high = _x_bounds(major, minor)
    return ((">=", low), ("<", high))


def _hyphen(left, right, whole):
    low_major, low_minor, low_patch, low_pre = _partial(left, whole)
    high_major, high_minor, high_patch, high_pre = _partial(right, whole)
    comparators = []
    if low_major is not None:
        comparators.append(
            (">=", Version(low_major, low_minor or 0, low_patch or 0, low_pre))
        )
    if high_major is None:
        pass
    elif high_minor is None or high_patch is None:
        comparators.append(("<", _x_bounds(high_major, high_minor)[1]))
    else:
        comparators.append(
            ("<=", Version(high_major, high_minor, high_patch, high_pre))
        )
    return tuple(comparators) or ((">=", Version(0, 0, 0)),)


_TESTS = {
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "=": lambda a, b: a == b,
}


def _set_holds(comparators, version):
    if not all(_TESTS[operator](version, bound) for operator, bound in comparators):
        return False
    if not version.prerelease:
        return True
    # A pre-release only where the range names one of the same release.
    return any(
        bound.prerelease and bound.release == version.release
        for _operator, bound in comparators
    )
