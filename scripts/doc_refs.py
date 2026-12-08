#!/usr/bin/env python3
"""The code-reference linter of the docs (SPEC §13.1): every file path and symbol the docs name
exists.

    scripts/doc_refs.py check     every page of docs/ and SPEC.md; exit 1 with one line per miss
    scripts/doc_refs.py links     the external links of docs/, fetched (the nightly link check)

What ``check`` reads, outside fenced blocks that include a file (``--8<--``, which the strict
build checks):

- Paths in code spans and link targets that start with a top folder of the repository
  (``server/``, ``docs/``, ``scripts/``, ``protocol/``, ``testkit/``, ``website/``,
  ``api-surface/``), with ``taflor_server/`` and ``static/`` read below ``server/``. A path with a
  placeholder (``<id>``, ``*``, ``{x}``) needs one match of its pattern.
- Python names in code spans: ``taflor_server.<...>`` and ``api.<...>`` (``taflor_server.api``),
  and in ``python`` blocks that parse, the imports from ``taflor_server`` and the attributes of
  ``api`` when the block imports it. They resolve through the modules' AST: a module, then the
  names it defines or imports, then the members of a class.
- JavaScript names: what ``js`` and ``mjs`` blocks import from ``@taflor/api`` and
  ``@taflor/testkit``, and the first column of an ``| export |`` table, against the exports of
  the modules behind them (``export``, ``export ... from``, ``export * as`` and the JSDoc
  ``@typedef`` and ``@callback`` names).

``IGNORED`` lists what looks like a reference and isn't one, each with its reason.

``links`` reads every ``http(s)`` link of docs/ outside code (where URLs are examples) but those
of ``LINKS_SKIPPED``, and fetches each once (HEAD, then GET), a few at a time. It needs the
network, so CI runs it nightly only (.forgejo/workflows/docs-links.yml).

Plain Python 3 without dependencies, so it runs among the quick checks before anything is
installed. Its tests: scripts/tests/test_doc_refs.py.
"""

import ast
import fnmatch
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: The top folders a path in the docs may start with, and the folders it may be below. A
#: schema's name (``protocol/v3/state.json``) is a path below protocol/schemas/.
PATH_PREFIXES = {
    "server/": ("",),
    "docs/": ("",),
    "scripts/": ("",),
    "protocol/": ("", "protocol/schemas/"),
    "testkit/": ("",),
    "website/": ("",),
    "api-surface/": ("",),
    "taflor_server/": ("server/",),
    "static/": ("server/taflor_server/",),
}

#: The Python packages names may start with, and the folder each is in.
PACKAGES = {"taflor_server": "server", "taflor_protocol": "protocol"}

#: The JavaScript modules a docs block may import from, and their entry files.
JS_MODULES = {
    "@taflor/api": "server/taflor_server/static/table/js/api/index.js",
    "@taflor/testkit": "testkit/index.js",
}

#: Spans that look like references and aren't: text -> why.
IGNORED = {
    "server/taflor_server/static/table/sandbox/region.jpg": "removed at the cut (docs/assets.md)",
    "server/taflor_server/static/table/dev-media/drone.ogg": "removed at the cut (docs/assets.md)",
    "server/taflor_server/static/table/dev-media/scene.webm": "removed at the cut (docs/assets.md)",
}
#: A system check's id (``taflor_server.E001``) is no symbol.
CHECK_ID = re.compile(r"taflor_server\.[EWI]\d{3}")

#: External links the nightly check leaves out: placeholders, and hosts that refuse robots.
LINKS_SKIPPED = re.compile(
    r"https?://(?:[^/]*\.)?(?:example\.(?:org|com|net)|localhost|127\.0\.0\.1|"
    r"table\.example|play\.example)(?:[:/]|$)|<|\{"
)

SPAN = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
LINK = re.compile(r"\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE = re.compile(
    r"^(```+|~~~+)\s*([\w+-]*)[^\n]*\n(.*?)^\1\s*$", re.MULTILINE | re.DOTALL
)
DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
PLACEHOLDER = re.compile(r"<[^>]*>|\{[^}]*\}|\*")


# --- Python ------------------------------------------------------------------------------------


class Python:
    """Resolves dotted names of the repository's Python packages through their AST."""

    def __init__(self, root):
        self.root = Path(root)
        self._trees = {}

    def module_file(self, dotted):
        """The file of module ``dotted``, or None."""
        top = dotted.split(".", 1)[0]
        if top not in PACKAGES:
            return None
        base = self.root / PACKAGES[top] / dotted.replace(".", "/")
        if base.with_suffix(".py").is_file():
            return base.with_suffix(".py")
        if (base / "__init__.py").is_file():
            return base / "__init__.py"
        return None

    def tree(self, path):
        if path not in self._trees:
            self._trees[path] = ast.parse(path.read_text(encoding="utf-8"))
        return self._trees[path]

    def names(self, module):
        """``{name: node}`` of what module ``module`` defines or imports at its top level,
        inside top-level ``if`` and ``try`` blocks too."""
        found = {}

        def walk(body):
            for node in body:
                if isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    found[node.name] = node
                elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    targets = (
                        node.targets if isinstance(node, ast.Assign) else [node.target]
                    )
                    for target in targets:
                        for name in ast.walk(target):
                            if isinstance(name, ast.Name):
                                found[name.id] = node
                elif isinstance(node, ast.ImportFrom):
                    source = _absolute(module, node, self.module_file(module))
                    for alias in node.names:
                        found[alias.asname or alias.name] = ("from", source, alias.name)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.asname:
                            found[alias.asname] = ("module", alias.name)
                        else:
                            top = alias.name.split(".", 1)[0]
                            found[top] = ("module", top)
                elif isinstance(node, (ast.If, ast.Try)):
                    walk(node.body)
                    walk(node.orelse)
                    for handler in getattr(node, "handlers", ()):
                        walk(handler.body)
                    walk(getattr(node, "finalbody", []))

        path = self.module_file(module)
        if path is not None:
            walk(self.tree(path).body)
        return found

    def resolve(self, dotted, _depth=0):
        """None when ``dotted`` exists, else what is missing."""
        if _depth > 20:
            return None
        parts = dotted.split(".")
        for cut in range(len(parts), 0, -1):
            module = ".".join(parts[:cut])
            if self.module_file(module) is not None:
                return self._attrs(module, parts[cut:], dotted, _depth)
        return (
            f"no module {parts[0]}"
            if parts[0] not in PACKAGES
            else f"no module {dotted}"
        )

    def _attrs(self, module, rest, dotted, depth):
        if not rest:
            return None
        names = self.names(module)
        if "__getattr__" in names:
            return None
        node = names.get(rest[0])
        if node is None:
            if self.module_file(f"{module}.{rest[0]}") is not None:
                return self._attrs(f"{module}.{rest[0]}", rest[1:], dotted, depth)
            return f"{module} has no {rest[0]}"
        if isinstance(node, tuple):
            if node[0] == "module":
                if node[1].split(".", 1)[0] not in PACKAGES:
                    return None
                return self.resolve(".".join([node[1], *rest[1:]]), depth + 1)
            _kind, source, name = node
            if source is None or source.split(".", 1)[0] not in PACKAGES:
                return None
            return self.resolve(".".join([source, name, *rest[1:]]), depth + 1)
        if isinstance(node, ast.ClassDef) and len(rest) > 1:
            return self._member(module, node, rest[1], depth)
        return None

    def _member(self, module, cls, name, depth=0):
        """None when class ``cls`` of ``module`` has ``name``: in its body, as ``self.<name>``
        in a method, or in a base class. A base outside the repository's packages (Django's
        ``Model``, ``AppConfig``) may have anything."""
        if depth > 20 or name in _members(cls):
            return None
        names = self.names(module)
        for base in cls.bases:
            if isinstance(base, ast.Name) and base.id in NO_MEMBERS:
                continue
            target = names.get(base.id) if isinstance(base, ast.Name) else None
            if isinstance(target, ast.ClassDef):
                if self._member(module, target, name, depth + 1) is None:
                    return None
                continue
            if isinstance(target, tuple) and target[0] == "from" and target[1]:
                found = self._class(target[1], target[2])
                if found is not None:
                    if self._member(found[0], found[1], name, depth + 1) is None:
                        return None
                    continue
            return None
        return f"{module}.{cls.name} has no {name}"

    def _class(self, module, name):
        """``(module, ClassDef)`` of class ``name`` of ``module`` in the repository, or None."""
        if module.split(".", 1)[0] not in PACKAGES or self.module_file(module) is None:
            return None
        node = self.names(module).get(name)
        if isinstance(node, ast.ClassDef):
            return module, node
        if isinstance(node, tuple) and node[0] == "from" and node[1]:
            return self._class(node[1], node[2])
        return None


#: Bases that give a class no members worth naming.
NO_MEMBERS = {"object", "ABC", "Protocol", "Generic"}


def _members(cls):
    found = set()
    for item in cls.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(item.name)
            for node in ast.walk(item):
                if (
                    isinstance(node, ast.Attribute)
                    and isinstance(node.ctx, ast.Store)
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "self"
                ):
                    found.add(node.attr)
        elif isinstance(item, (ast.Assign, ast.AnnAssign)):
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            for target in targets:
                found.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name))
    return found


def _absolute(module, node, path):
    """The absolute module of ``from ... import`` ``node`` in ``module``."""
    if not node.level:
        return node.module
    package = module.split(".")
    if path is None or path.name != "__init__.py":
        package = package[:-1]
    package = package[: len(package) - (node.level - 1)] if node.level > 1 else package
    return ".".join([*package, *([node.module] if node.module else [])])


# --- JavaScript --------------------------------------------------------------------------------

EXPORT_FROM = re.compile(r"export\s*\{([^}]*)\}\s*from\s*[\"']([^\"']+)[\"']")
EXPORT_LIST = re.compile(r"export\s*\{([^}]*)\}\s*;?\s*$", re.MULTILINE)
EXPORT_STAR_AS = re.compile(r"export\s*\*\s*as\s+(\w+)\s+from")
EXPORT_STAR = re.compile(r"export\s*\*\s*from\s*[\"']([^\"']+)[\"']")
EXPORT_DECL = re.compile(
    r"export\s+(?:default\s+)?(?:async\s+)?(?:function\*?|class|const|let|var)\s+(\w+)"
)
TYPEDEF = re.compile(r"@(?:typedef|callback)\s+(?:\{[^\n]*?\}\s+)?([A-Za-z_]\w*)")
JS_IMPORT = re.compile(
    r"import\s+(?:type\s+)?\{([^}]*)\}\s+from\s+[\"'](@taflor/(?:api|testkit))[\"']"
)


def js_exports(path, _seen=None):
    """The names the module at ``path`` exports, its typedefs included."""
    seen = set() if _seen is None else _seen
    path = Path(path).resolve()
    if path in seen or not path.is_file():
        return set()
    seen.add(path)
    text = path.read_text(encoding="utf-8")
    names = set(EXPORT_STAR_AS.findall(text)) | set(EXPORT_DECL.findall(text))
    names |= set(TYPEDEF.findall(text))
    for group in [
        *(m[0] for m in EXPORT_FROM.findall(text)),
        *EXPORT_LIST.findall(text),
    ]:
        for item in group.split(","):
            item = item.strip()
            if item:
                names.add(item.split(" as ")[-1].strip())
    for source in EXPORT_STAR.findall(text):
        names |= js_exports(path.parent / source, seen)
    if re.search(r"export\s+default\b", text):
        names.add("default")
    return names


# --- the docs ----------------------------------------------------------------------------------


def pages(root):
    """The Markdown files the linter reads: docs/ and SPEC.md."""
    root = Path(root)
    found = sorted((root / "docs").rglob("*.md"))
    spec = root / "SPEC.md"
    return found + ([spec] if spec.is_file() else [])


def path_problem(root, text):
    """None when ``text`` is no repository path or one that exists, else the problem."""
    text = text.split("#", 1)[0].split("?", 1)[0].strip()
    prefix = next((p for p in PATH_PREFIXES if text.startswith(p)), None)
    if prefix is None:
        return None
    folders = PATH_PREFIXES[prefix]
    if " " in text or "\\" in text:
        return None
    # A placeholder right after the top folder (``docs/<id>/``) is a URL route, not a path.
    if PLACEHOLDER.match(text[len(prefix) :]):
        return None
    for below in folders:
        if _exists(Path(root) / below, text):
            return None
    if PLACEHOLDER.search(text):
        return f"{text}: nothing matches"
    return f"{text}: no such file or folder"


def _exists(base, text):
    """Whether ``text`` below ``base`` exists, a placeholder matching anything."""
    if not PLACEHOLDER.search(text):
        return (base / text).exists()
    pattern = PLACEHOLDER.sub("*", text.rstrip("/"))
    head = pattern.split("*", 1)[0]
    start = base / head.rsplit("/", 1)[0] if "/" in head else base
    if not start.is_dir():
        return False
    full = str(base / pattern)
    return any(fnmatch.fnmatch(str(found), full) for found in start.rglob("*"))


def name_of_span(text):
    """The dotted Python name a code span names, or None."""
    text = text.strip()
    text = re.sub(r"\(.*\)$", "", text)
    if not DOTTED.fullmatch(text) or CHECK_ID.fullmatch(text):
        return None
    if text == "taflor_server" or text.startswith(
        ("taflor_server.", "taflor_protocol.")
    ):
        return text
    if text.startswith("api.") and text.count(".") >= 1:
        return "taflor_server." + text
    return None


def python_block_names(code):
    """The ``taflor_server`` names a parsable Python block uses: its imports, and the attribute
    chains of ``api`` when it imports ``api``."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    names, has_api = [], False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            if node.module.split(".", 1)[0] in PACKAGES:
                for alias in node.names:
                    if alias.name != "*":
                        names.append(f"{node.module}.{alias.name}")
                    if node.module == "taflor_server" and alias.name == "api":
                        has_api = has_api or alias.asname in (None, "api")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".", 1)[0] in PACKAGES:
                    names.append(alias.name)
    if has_api:
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                chain = []
                current = node
                while isinstance(current, ast.Attribute):
                    chain.append(current.attr)
                    current = current.value
                if isinstance(current, ast.Name) and current.id == "api":
                    names.append("taflor_server.api." + ".".join(reversed(chain)))
    return names


def export_table_names(markdown):
    """The names of the first column of every ``| export |`` table."""
    found, inside = [], False
    for line in markdown.splitlines():
        if line.startswith("| export |"):
            inside = True
            continue
        if inside:
            if not line.startswith("|"):
                inside = False
                continue
            first = line.split("|")[1]
            if first.strip().startswith("type definitions"):
                continue
            found += SPAN.findall(first)
    return found


def check_page(root, path, python, exports):
    """The problems of one page: ``(line, text)``."""
    markdown = path.read_text(encoding="utf-8")
    problems = []

    def line_of(index):
        return markdown.count("\n", 0, index) + 1

    blocks = list(FENCE.finditer(markdown))
    inside = [(m.start(), m.end()) for m in blocks]

    def in_block(index):
        return any(start <= index < end for start, end in inside)

    for match in SPAN.finditer(markdown):
        if in_block(match.start()):
            continue
        text = match.group(1)
        if text in IGNORED:
            continue
        problem = path_problem(root, text)
        if problem is None:
            name = name_of_span(text)
            if name is not None:
                missing = python.resolve(name)
                problem = f"`{text}`: {missing}" if missing else None
        if problem:
            problems.append((line_of(match.start()), problem))
    for match in LINK.finditer(markdown):
        if in_block(match.start()):
            continue
        target = match.group(1)
        if "://" in target or target.startswith("#"):
            continue
        problem = path_problem(root, target)
        if problem:
            problems.append((line_of(match.start()), problem))
    for block in blocks:
        language, code = block.group(2).lower(), block.group(3)
        if "--8<--" in code:
            continue
        if language in ("python", "py"):
            for name in python_block_names(code):
                missing = python.resolve(name)
                if missing:
                    problems.append((line_of(block.start()), f"{name}: {missing}"))
        elif language in ("js", "javascript", "mjs", "ts"):
            for group, module in JS_IMPORT.findall(code):
                for item in group.split(","):
                    item = item.strip().split(" as ")[0].strip()
                    if item and item not in exports[module]:
                        problems.append(
                            (line_of(block.start()), f"{module} exports no {item}")
                        )
    for name in export_table_names(markdown):
        for item in re.split(r",\s*", name):
            if item and item not in exports["@taflor/api"]:
                problems.append(
                    (0, f"@taflor/api exports no {item} (its export table)")
                )
    return problems


def check(root=ROOT):
    """Every problem of the docs: ``[(page, line, text)]``."""
    root = Path(root)
    python = Python(root)
    exports = {module: js_exports(root / path) for module, path in JS_MODULES.items()}
    found = []
    for path in pages(root):
        for line, text in check_page(root, path, python, exports):
            found.append((path.relative_to(root).as_posix(), line, text))
    return found


# --- external links ----------------------------------------------------------------------------


def external_links(root=ROOT):
    """``{url: [page, ...]}`` of the docs' external links."""
    found = {}
    for path in pages(root):
        if path.name == "SPEC.md":
            continue
        # Code blocks and code spans hold example URLs (``https://codeberg.org/you/...``) and
        # prefixes, not links.
        text = FENCE.sub("", path.read_text(encoding="utf-8"))
        text = re.sub(r"(`+)[^`]*?\1", "", text)
        for url in re.findall(r"https?://[^\s)\"'<>\]]+", text):
            url = url.rstrip(".,:;")
            if LINKS_SKIPPED.search(url):
                continue
            found.setdefault(url, []).append(path.relative_to(root).as_posix())
    return found


def fetch(url, timeout=20):
    """None when ``url`` answers, else why not."""
    headers = {"User-Agent": "taflor-docs-link-check"}
    last = None
    for method in ("HEAD", "GET"):
        request = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status < 400:
                    return None
                last = f"HTTP {response.status}"
        except urllib.error.HTTPError as error:
            last = f"HTTP {error.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last = str(getattr(error, "reason", error))
    return last


def check_links(root=ROOT, workers=8):
    links = external_links(root)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = dict(zip(links, pool.map(fetch, links), strict=True))
    return [(url, links[url], why) for url, why in sorted(results.items()) if why]


def main(argv):
    command = argv[1] if len(argv) > 1 else ""
    if command == "check":
        problems = check()
        for page, line, text in problems:
            print(f"{page}:{line}: {text}")
        print(f"doc_refs: {len(problems)} problems" if problems else "doc_refs: ok")
        return 1 if problems else 0
    if command == "links":
        broken = check_links()
        for url, where, why in broken:
            print(f"{url}: {why} ({', '.join(sorted(set(where)))})")
        print(
            f"doc_refs links: {len(broken)} broken" if broken else "doc_refs links: ok"
        )
        return 1 if broken else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
