"""The website image copies every repository file its build reads.

The Dockerfile copies single paths of the repository, not all of it, so the image doesn't change
with unrelated files. A script that starts reading another path (a docs hook, the demo build)
must get a COPY line too, or the image build fails while the checkout builds fine. Standard
library only, like the other website tests.
"""

import importlib.util
import posixpath
import re
import unittest
from pathlib import Path

WEBSITE = Path(__file__).resolve().parents[1]
ROOT = WEBSITE.parent
WORKFLOW = ROOT / ".forgejo" / "workflows" / "website.yml"

#: A COPY of the build context (not ``--from`` another stage): ``COPY <source> <target>``.
COPY = re.compile(r"^COPY\s+(?!--from)(\S+)\s+\S+\s*$", re.MULTILINE)


def build_stage(dockerfile):
    """The Dockerfile's text up to its second ``FROM``: the stage that runs build.sh."""
    stages = re.split(r"^FROM\s", dockerfile, flags=re.MULTILINE)
    return stages[1]


def copied(dockerfile):
    """The repository paths the build stage copies, as written (a folder ends in ``/``)."""
    return COPY.findall(build_stage(dockerfile))


def covers(sources, path):
    """Whether one of ``sources`` copies the repository path ``path``."""
    return any(
        path == source.rstrip("/") or (source.endswith("/") and path.startswith(source))
        for source in sources
    )


def docs_hooks_paths():
    """The repository paths website/docs_hooks.py reads (its module-level ``Path``s)."""
    spec = importlib.util.spec_from_file_location(
        "docs_hooks", WEBSITE / "docs_hooks.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {
        value.relative_to(ROOT).as_posix()
        for name, value in vars(module).items()
        if name.isupper() and isinstance(value, Path) and value != ROOT
    }


def script_paths(script, variable, base):
    """The paths a shell script names as ``"$<variable>/<path>"``, relative to the repository
    (``base`` is where ``$<variable>`` points, relative to the repository). A path that goes on
    with a variable (``"$repo/plugins/$plugin"``) counts up to it; the repository itself
    (``"$here/.."``) doesn't count."""
    paths = set()
    for match in re.finditer(
        rf'"\${variable}/([^"$]+)', script.read_text(encoding="utf-8")
    ):
        path = posixpath.normpath(posixpath.join(base, match.group(1)))
        if path != ".":
            paths.add(path)
    return paths


def workflow_paths(workflow):
    """The ``paths`` filter of the workflow's ``push`` trigger (a YAML list of quoted globs)."""
    block = re.search(r"^ {4}paths:\n((?: {6}(?:#.*|- .*)\n)+)", workflow, re.MULTILINE)
    return (
        re.findall(r'^ {6}- "([^"]+)"', block.group(1), re.MULTILINE) if block else []
    )


def triggers(globs, source):
    """Whether a change to the COPY ``source`` matches one of the workflow's path ``globs``
    (``dir/**`` for a folder and everything below it, else the exact file)."""
    path = source.rstrip("/")
    return any(
        path == glob or (glob.endswith("/**") and (path + "/").startswith(glob[:-2]))
        for glob in globs
    )


class DockerfileCopyTests(unittest.TestCase):
    def setUp(self):
        self.sources = copied((WEBSITE / "Dockerfile").read_text(encoding="utf-8"))

    def test_the_docs_hooks_inputs_are_copied(self):
        paths = docs_hooks_paths()
        self.assertIn("CHANGELOG.md", paths)
        for path in sorted(paths):
            with self.subTest(path=path):
                self.assertTrue(covers(self.sources, path), f"no COPY for {path}")

    def test_the_docs_snippet_paths_are_copied(self):
        # pymdownx.snippets reads its base paths from the repository root, and with
        # check_paths a missing file fails the strict build in the image.
        config = (WEBSITE / "mkdocs.yml").read_text(encoding="utf-8")
        match = re.search(r"^\s*base_path:\s*\[([^\]]*)\]", config, re.MULTILINE)
        self.assertIsNotNone(match)
        paths = [path.strip() for path in match.group(1).split(",") if path.strip()]
        self.assertTrue(paths)
        sources = copied((WEBSITE / "Dockerfile").read_text(encoding="utf-8"))
        for path in paths:
            self.assertTrue(covers(sources, path + "/"), path)

    def test_the_build_scripts_inputs_are_copied(self):
        paths = script_paths(WEBSITE / "build.sh", "here", "website") | script_paths(
            WEBSITE / "demo" / "build.sh", "repo", "."
        )
        self.assertIn("CHANGELOG.md", paths)
        self.assertIn("server/taflor_server/plugins", paths)
        for path in sorted(paths):
            with self.subTest(path=path):
                self.assertTrue(covers(self.sources, path), f"no COPY for {path}")

    def test_the_image_workflow_runs_for_every_copied_path(self):
        globs = workflow_paths(WORKFLOW.read_text(encoding="utf-8"))
        self.assertIn(".forgejo/workflows/website.yml", globs)
        for source in self.sources:
            with self.subTest(source=source):
                self.assertTrue(
                    triggers(globs, source), f"website.yml paths miss {source}"
                )

    def test_triggers(self):
        self.assertTrue(triggers(["docs/**"], "docs/"))
        self.assertTrue(
            triggers(
                ["server/taflor_server/plugins/**"], "server/taflor_server/plugins/"
            )
        )
        self.assertTrue(triggers(["CHANGELOG.md"], "CHANGELOG.md"))
        self.assertFalse(triggers(["docs/**"], "docsx/"))
        self.assertFalse(triggers(["website/**"], "CHANGELOG.md"))

    def test_covers(self):
        self.assertTrue(covers(["docs/"], "docs/index.md"))
        self.assertTrue(covers(["docs/"], "docs"))
        self.assertTrue(covers(["CHANGELOG.md"], "CHANGELOG.md"))
        self.assertFalse(covers(["docs/"], "docsx/a.md"))
        self.assertFalse(
            covers(["server/taflor_server/static/table/"], "server/taflor_server")
        )

    def test_only_the_build_stage_counts(self):
        dockerfile = (
            "FROM a AS build\nCOPY docs/ docs/\nFROM b\nCOPY website/x /etc/x\n"
        )
        self.assertEqual(copied(dockerfile), ["docs/"])


if __name__ == "__main__":
    unittest.main()
