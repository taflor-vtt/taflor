"""RFC 6902 JSON Patch (SPEC §5.5) for ``doc.update``: ``add``, ``remove``, ``replace``,
``move``, ``copy`` and ``test`` on a JSON value, with RFC 6901 JSON Pointers.

``apply`` works on a copy and returns it, so a patch changes all or nothing. It is the
core's own code rather than a package's (user decision Q6), and it bounds its work: at most
``max_operations`` operations (``MAX_OPERATIONS`` for a document, the protocol's
``jsonPatch.maxItems``), and the values that ``add``, ``replace`` and ``copy`` bring in
may together be at most ``max_bytes`` large, counted without encoding them
(``sizes.measure``). So a few ``copy`` operations can't grow a document a thousandfold
before the store checks its size. Values compare as JSON does: ``1`` equals ``1.0``, ``true`` doesn't equal
``1``. Nothing here recurses, so deeply nested values can't exhaust the stack.

A refused patch raises ``PatchError`` with the index of the operation, and ``too_large``
when it brings in more than ``max_bytes``.
"""

import re

from django.utils.translation import gettext as _

from taflor_server.documents.sizes import measure

OPERATIONS = ("add", "remove", "replace", "move", "copy", "test")
#: The most operations of one document patch: ``common.json#/$defs/jsonPatch`` (maxItems).
MAX_OPERATIONS = 100
_INDEX_RE = re.compile(r"^(0|[1-9][0-9]*)$")
_MISSING = object()


class PatchError(Exception):
    """A refused patch: the text for people and the index of the operation (None for the
    patch as a whole)."""

    def __init__(self, message, index=None, too_large=False):
        super().__init__(message)
        self.index = index
        self.too_large = too_large


def parse_pointer(pointer):
    """The reference tokens of the JSON Pointer ``pointer``: ``[]`` for the whole value.
    ``ValueError`` for a text that is no pointer."""
    if not isinstance(pointer, str):
        raise ValueError(pointer)
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise ValueError(pointer)
    tokens = pointer[1:].split("/")
    for token in tokens:
        if re.search(r"~[^01]|~$", token):
            raise ValueError(pointer)
    return [token.replace("~1", "/").replace("~0", "~") for token in tokens]


def pointer_of(tokens):
    """The JSON Pointer of ``tokens`` (keys and indexes)."""
    return "".join(
        "/" + str(token).replace("~", "~0").replace("/", "~1") for token in tokens
    )


def equal(left, right):
    """Whether two JSON values are equal as RFC 6902's ``test`` compares them."""
    stack = [(left, right)]
    while stack:
        a, b = stack.pop()
        if isinstance(a, bool) or isinstance(b, bool):
            if type(a) is not type(b) or a != b:
                return False
        elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if a != b:
                return False
        elif type(a) is not type(b):
            return False
        elif isinstance(a, dict):
            if a.keys() != b.keys():
                return False
            stack.extend((a[key], b[key]) for key in a)
        elif isinstance(a, list):
            if len(a) != len(b):
                return False
            stack.extend(zip(a, b, strict=True))
        elif a != b:
            return False
    return True


def _index(container, token, *, adding=False):
    """The list index ``token`` names in ``container``; ``len`` for ``-`` when adding."""
    if adding and token == "-":
        return len(container)
    if not _INDEX_RE.match(token):
        raise PatchError(_("%(token)s is no array index") % {"token": token[:40]})
    index = int(token)
    if index > len(container) or (not adding and index == len(container)):
        raise PatchError(
            _("the array index %(index)s is out of range") % {"index": index}
        )
    return index


def _parent(document, tokens):
    """The container that holds the value at ``tokens`` (not the whole value)."""
    node = document
    for token in tokens[:-1]:
        if isinstance(node, dict):
            if token not in node:
                raise PatchError(_("the path doesn't exist"))
            node = node[token]
        elif isinstance(node, list):
            node = node[_index(node, token)]
        else:
            raise PatchError(_("the path doesn't exist"))
    if not isinstance(node, (dict, list)):
        raise PatchError(_("the path doesn't exist"))
    return node


def _get(document, tokens):
    if not tokens:
        return document
    container = _parent(document, tokens)
    token = tokens[-1]
    if isinstance(container, dict):
        if token not in container:
            raise PatchError(_("the path doesn't exist"))
        return container[token]
    return container[_index(container, token)]


def _add(document, tokens, value):
    """``document`` with ``value`` added at ``tokens`` (the new whole value for ``[]``)."""
    if not tokens:
        return value
    container = _parent(document, tokens)
    token = tokens[-1]
    if isinstance(container, dict):
        container[token] = value
    else:
        container.insert(_index(container, token, adding=True), value)
    return document


def _remove(document, tokens):
    if not tokens:
        raise PatchError(_("the whole value can't be removed"))
    container = _parent(document, tokens)
    token = tokens[-1]
    if isinstance(container, dict):
        if token not in container:
            raise PatchError(_("the path doesn't exist"))
        return container.pop(token)
    return container.pop(_index(container, token))


def _clone(value):
    """A deep copy of the JSON value ``value``, without recursion."""
    if not isinstance(value, (dict, list)):
        return value
    root = {} if isinstance(value, dict) else []
    stack = [(value, root)]
    while stack:
        source, target = stack.pop()
        items = source.items() if isinstance(source, dict) else enumerate(source)
        for key, child in items:
            if isinstance(child, (dict, list)):
                copy = {} if isinstance(child, dict) else []
                stack.append((child, copy))
            else:
                copy = child
            if isinstance(target, dict):
                target[key] = copy
            else:
                target.append(copy)
    return root


def _checked(operations, max_operations):
    """``operations`` as ``(op, path tokens, from tokens, value)``, or ``PatchError``."""
    if not isinstance(operations, list) or not operations:
        raise PatchError(_("a patch is a non-empty list of operations"))
    if len(operations) > max_operations:
        raise PatchError(
            _("a patch has at most %(max)s operations") % {"max": max_operations}
        )
    checked = []
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict) or operation.get("op") not in OPERATIONS:
            raise PatchError(_("an operation needs a known op"), index)
        op = operation["op"]
        try:
            path = parse_pointer(operation.get("path"))
            source = (
                parse_pointer(operation.get("from")) if op in ("move", "copy") else None
            )
        except ValueError:
            raise PatchError(_("path and from must be JSON Pointers"), index) from None
        if op in ("add", "replace", "test") and "value" not in operation:
            raise PatchError(_("%(op)s needs a value") % {"op": op}, index)
        checked.append((op, path, source, operation.get("value", _MISSING)))
    return checked


def apply(document, operations, *, max_operations, max_bytes):
    """``document`` (a JSON value) after the RFC 6902 patch ``operations``, as a new value;
    ``document`` stays as it was. ``PatchError`` when an operation fails, a ``test`` doesn't
    hold or the patch is past its limits: ``max_operations`` operations, and ``max_bytes``
    for the values its ``add``, ``replace`` and ``copy`` operations bring in together."""
    checked = _checked(operations, max_operations)
    result = _clone(document)
    brought = 0

    def bring(value):
        """``value``, charged against ``max_bytes`` before it is copied."""
        nonlocal brought
        size = measure(value, limit=max_bytes - brought, numbers=False)
        if size is None:
            raise PatchError(
                _("the patch brings in more than %(size)s KB")
                % {"size": max_bytes // 1024},
                too_large=True,
            )
        brought += size
        return _clone(value)

    for index, (op, path, source, value) in enumerate(checked):
        try:
            if op == "add":
                result = _add(result, path, bring(value))
            elif op == "remove":
                _remove(result, path)
            elif op == "replace":
                _get(result, path)
                if path:
                    _remove(result, path)
                result = _add(result, path, bring(value))
            elif op == "move":
                if source == path:
                    _get(result, source)
                    continue
                if path[: len(source)] == source:
                    raise PatchError(_("a value can't be moved into itself"))
                moved = _get(result, source)
                _remove(result, source)
                result = _add(result, path, moved)
            elif op == "copy":
                result = _add(result, path, bring(_get(result, source)))
            elif not equal(_get(result, path), value):
                raise PatchError(_("the test failed"))
        except PatchError as error:
            raise PatchError(str(error), index, error.too_large) from None
    return result
