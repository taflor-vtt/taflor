"""How large a JSON value is, counted without encoding it (SPEC §5.5).

``measure`` walks a value without recursion and stops as soon as the count passes its limit,
so a value that holds one long string many times over (a patch can make one with a few
``copy`` operations) costs no more than the limit to look at. The count is a lower bound of
the encoded size: a string counts its characters and quotes, not its escapes or UTF-8 bytes.
The store checks the exact size only after the count has passed (``store.size_of``), when
encoding can't take more than a few times the limit.
"""

import math

from taflor_server.plugin_kinds import MAX_SAFE_INTEGER


class TooDeep(Exception):
    """The value nests deeper than the depth allowed."""


class BadNumber(Exception):
    """A number JSON and the database can't hold exactly: ``NaN``, an infinity or a whole
    number past ``MAX_SAFE_INTEGER``. ``tokens``: where it is, from the measured value."""

    def __init__(self, tokens):
        super().__init__(tokens)
        self.tokens = tokens


def _tokens(link):
    tokens = []
    while link is not None:
        key, link = link
        tokens.append(key)
    return tokens[::-1]


def measure(value, *, limit, max_depth=None, numbers=True):
    """The size of ``value`` encoded as compact JSON, counted from below, or None as soon as
    it passes ``limit``. ``TooDeep`` past ``max_depth`` (the value itself is depth 1).
    With ``numbers``, ``BadNumber`` for a non-finite float or an unsafe whole number."""
    total = 0
    # (value, depth, link): link is (key, parent's link), so a path costs nothing until
    # it is needed.
    stack = [(value, 1, None)]
    while stack:
        node, depth, link = stack.pop()
        if max_depth is not None and depth > max_depth:
            raise TooDeep
        if isinstance(node, str):
            total += len(node) + 2
        elif isinstance(node, dict):
            total += 1 + len(node)
            for key, child in node.items():
                total += len(key) + 3
                stack.append((child, depth + 1, (key, link)))
        elif isinstance(node, list):
            total += 1 + len(node)
            stack.extend(
                (child, depth + 1, (index, link)) for index, child in enumerate(node)
            )
        elif isinstance(node, bool) or node is None:
            total += 4
        elif isinstance(node, int):
            if numbers and not -MAX_SAFE_INTEGER <= node <= MAX_SAFE_INTEGER:
                raise BadNumber(_tokens(link))
            total += 1
        elif isinstance(node, float):
            if numbers and not math.isfinite(node):
                raise BadNumber(_tokens(link))
            total += 1
        else:
            total += 1
        if total > limit:
            return None
    return total
