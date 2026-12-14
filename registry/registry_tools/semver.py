"""Strict semantic versions (semver.org 2.0.0): parsing and their order."""

import re

PATTERN = re.compile(
    r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?"
)


def valid(text):
    return isinstance(text, str) and PATTERN.fullmatch(text) is not None


def key(text):
    """A sort key: a release after its pre-releases, numeric identifiers before others."""
    match = PATTERN.fullmatch(text)
    if match is None:
        raise ValueError(f"not a semantic version: {text!r}")
    major, minor, patch, pre, _build = match.groups()
    if pre is None:
        pre_key = (1,)
    else:
        parts = []
        for part in pre.split("."):
            parts.append((0, int(part), "") if part.isdigit() else (1, 0, part))
        pre_key = (0, *parts)
    return (int(major), int(minor), int(patch), pre_key)


def newest_first(versions):
    return sorted(versions, key=key, reverse=True)
