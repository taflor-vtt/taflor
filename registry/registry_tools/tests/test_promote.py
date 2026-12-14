"""The queue's rule: which changes of pending go into main without a maintainer
(registry_tools.promote)."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from registry_tools import entries, promote

from .support import REVIEWED, listing

SOURCE = "https://lorebase.eu/taflor/plugins"


def version(number, tier="content", **fields):
    return {
        "version": number,
        "download": f"{SOURCE}/releases/download/sea%40{number}/sea-{number}.zip",
        "sha256": "a" * 64,
        "size": 1000,
        "tier": tier,
        "reviewed": REVIEWED,
        **fields,
    }


def text(*versions, **fields):
    return entries.dump(listing(versions=list(versions), **fields))


OLD = text(version("1.0.0"))
PATH = "plugins/sea.toml"


class RuleTests(unittest.TestCase):
    def assertAllowed(self, *changes):
        self.assertEqual(promote.problems(changes), [])

    def assertRefused(self, fragment, *changes):
        found = promote.problems(changes)
        self.assertTrue(any(fragment in problem for problem in found), found)

    # Allowed

    def test_a_t0_version(self):
        self.assertAllowed((PATH, OLD, text(version("1.1.0"), version("1.0.0"))))

    def test_t1_and_t2_versions(self):
        self.assertAllowed((PATH, OLD, text(version("1.2.0", "iframe"), version("1.1.0", "skin"), version("1.0.0"))))

    def test_versions_of_two_listings(self):
        other = text(version("2.0.0"), source="https://lorebase.eu/taflor/plugins")
        other_new = text(version("2.1.0", "skin"), version("2.0.0"))
        self.assertAllowed(
            (PATH, OLD, text(version("1.1.0"), version("1.0.0"))),
            ("plugins/moss.toml", other, other_new),
        )

    def test_a_t2_update_of_a_t3_plugin(self):
        # The rule asks for no T3 version to be added, whatever the old ones were.
        old = text(version("1.0.0", "module"))
        self.assertAllowed((PATH, old, text(version("1.1.0", "iframe"), version("1.0.0", "module"))))

    # Refused

    def test_a_new_listing(self):
        self.assertRefused("a new listing", (PATH, None, OLD))

    def test_a_t3_version(self):
        self.assertRefused("T3", (PATH, OLD, text(version("1.1.0", "module"), version("1.0.0"))))

    def test_an_extension(self):
        self.assertRefused("server extension", ("extensions/clocks.toml", None, "owner = 'x'\n"))
        self.assertRefused("server extension", ("extensions/clocks.toml", "a = 1\n", "a = 2\n"))

    def test_a_changed_owner(self):
        self.assertRefused("owner", (PATH, OLD, text(version("1.1.0"), version("1.0.0"), owner="someone")))

    def test_a_changed_source(self):
        changed = "https://lorebase.eu/someone/plugins"
        new = text(version("1.1.0"), version("1.0.0"), source=changed)
        self.assertRefused("source", (PATH, OLD, new))

    def test_a_changed_manifest_url(self):
        new = text(version("1.1.0"), version("1.0.0"), manifest="https://example.org/table-plugin.json")
        self.assertRefused("manifest", (PATH, OLD, new))

    def test_a_removed_version(self):
        old = text(version("1.1.0"), version("1.0.0"))
        self.assertRefused("removes version 1.0.0", (PATH, old, text(version("1.2.0"), version("1.1.0"))))

    def test_an_edited_version(self):
        edited = version("1.0.0", sha256="b" * 64)
        self.assertRefused("changes version 1.0.0", (PATH, OLD, text(version("1.1.0"), edited)))

    def test_a_yanked_old_version(self):
        yanked = version("1.0.0", status="yanked", reason="Broken.")
        self.assertRefused("changes version 1.0.0", (PATH, OLD, text(version("1.1.0"), yanked)))

    def test_a_removed_listing(self):
        self.assertRefused("removes the listing", (PATH, OLD, None))

    def test_a_blocked_listing(self):
        old = text(version("1.0.0"), status="blocked", reason="Malware.", reasonType="malware")
        new = text(version("1.1.0"), version("1.0.0"), status="blocked", reason="Malware.", reasonType="malware")
        self.assertRefused("blocked", (PATH, old, new))

    def test_a_download_outside_the_source(self):
        elsewhere = version("1.1.0", download="https://evil.example/sea-1.1.0.zip")
        self.assertRefused("no release asset", (PATH, OLD, text(elsewhere, version("1.0.0"))))
        # A sibling repository whose name starts like the source's isn't the source.
        sibling = version("1.1.0", download=f"{SOURCE}-evil/releases/download/x/sea-1.1.0.zip")
        self.assertRefused("no release asset", (PATH, OLD, text(sibling, version("1.0.0"))))

    def test_a_download_in_the_source_but_no_release(self):
        # Issue attachments and pull request commits are served below the repository too.
        for url in (f"{SOURCE}/attachments/0f3c/sea.zip", f"{SOURCE}/raw/commit/{'b' * 40}/sea.zip"):
            added = version("1.1.0", download=url)
            self.assertRefused("no release asset", (PATH, OLD, text(added, version("1.0.0"))))

    def test_a_tag_with_its_id(self):
        # Taflor's plugins tag their releases <id>@<version>, %40 in the URL.
        tagged = version("1.1.0", download=f"{SOURCE}/releases/download/sea%401.1.0/sea-1.1.0.zip")
        self.assertAllowed((PATH, OLD, text(tagged, version("1.0.0"))))
        plain = version("1.1.0", download=f"{SOURCE}/releases/download/v1.1.0/sea-1.1.0.zip")
        self.assertAllowed((PATH, OLD, text(plain, version("1.0.0"))))

    def test_a_download_that_climbs_out_of_the_release(self):
        # The registry's fetch sends the path as it is, and the server may resolve it.
        releases = f"{SOURCE}/releases/download"
        for tail in (
            "../../../mallory/x/raw/branch/main/evil.zip",
            "%2e%2e/%2e%2e/%2e%2e/mallory/x/raw/branch/main/evil.zip",
            "%2E%2E/evil.zip",
            "../evil.zip",
            "./evil.zip",
            "x/..%5c..%5cevil.zip",
            "x\\..\\evil.zip",
            "a%2f..%2f..%2fb/evil.zip",
            "%252e%252e/evil.zip",
            "%EF%BC%8E%EF%BC%8E/evil.zip",
            "x/evil.zip?y=1",
            "x/evil.zip#y",
            "x/evil%20.zip",
            "/evil.zip",
            "x/",
            "x/y/evil.zip",
            "evil.zip",
        ):
            added = version("1.1.0", download=f"{releases}/{tail}")
            with self.subTest(tail=tail):
                self.assertRefused("no release asset", (PATH, OLD, text(added, version("1.0.0"))))

    def test_a_version_added_yanked(self):
        added = version("1.1.0", status="yanked", reason="Oops.")
        self.assertRefused("added as yanked", (PATH, OLD, text(added, version("1.0.0"))))

    def test_other_files(self):
        for path in (".forgejo/workflows/publish.yml", "scripts/build.py", "keys/x.pub", "plugins/README.md"):
            self.assertRefused("not a plugin listing", (path, None, "x\n"))

    def test_a_broken_listing(self):
        self.assertRefused("no TOML", (PATH, OLD, "owner = \n"))
        self.assertRefused("tier", (PATH, OLD, text(version("1.1.0", "nonsense"), version("1.0.0"))))

    def test_another_layout(self):
        self.assertRefused("layout", (PATH, OLD, "\n" + text(version("1.1.0"), version("1.0.0"))))

    def test_no_new_version(self):
        self.assertRefused("adds no version", (PATH, OLD, OLD))

    def test_one_refused_change_holds_all(self):
        allowed = (PATH, OLD, text(version("1.1.0"), version("1.0.0")))
        self.assertRefused("a new listing", allowed, ("plugins/moss.toml", None, OLD))


def git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


class GitTests(unittest.TestCase):
    """``check`` and the script on a real repository: main, and pending on top of it."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="promote-test-"))
        self.addCleanup(shutil.rmtree, self.repo)
        git(self.repo, "init", "--quiet", "--initial-branch=main")
        (self.repo / "plugins").mkdir()
        (self.repo / PATH).write_text(OLD)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "--quiet", "-m", "main")
        git(self.repo, "checkout", "--quiet", "-b", "pending")

    def commit(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "--quiet", "-m", path)

    def test_a_t0_version_may_go(self):
        self.commit(PATH, text(version("1.1.0"), version("1.0.0")))
        self.assertEqual(promote.check(self.repo, "main", "pending"), ([PATH], []))

    def test_nothing_to_move(self):
        self.assertEqual(promote.check(self.repo, "main", "pending"), ([], []))

    def test_a_workflow_waits(self):
        self.commit(PATH, text(version("1.1.0"), version("1.0.0")))
        self.commit(".forgejo/workflows/publish.yml", "on: push\n")
        _changed, found = promote.check(self.repo, "main", "pending")
        self.assertIn(".forgejo/workflows/publish.yml: not a plugin listing", found)

    def test_a_binary_file_waits_for_its_path(self):
        (self.repo / "registry").mkdir()
        (self.repo / "registry" / "x.pyc").write_bytes(b"\xff\x00")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "--quiet", "-m", "binary")
        _changed, found = promote.check(self.repo, "main", "pending")
        self.assertEqual(found, ["registry/x.pyc: not a plugin listing"])

    def test_a_symlink_waits(self):
        (self.repo / "plugins" / "moss.toml").symlink_to("sea.toml")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "--quiet", "-m", "link")
        _changed, found = promote.check(self.repo, "main", "pending")
        self.assertEqual(found, ["plugins/moss.toml: not a regular file"])

    def test_main_moved_on(self):
        self.commit(PATH, text(version("1.1.0"), version("1.0.0")))
        git(self.repo, "checkout", "--quiet", "main")
        self.commit("README.md", "Main moved.\n")
        _changed, found = promote.check(self.repo, "main", "pending")
        self.assertIn("fast-forward", found[0])

    def test_a_merge_of_main_into_pending(self):
        self.commit(PATH, text(version("1.1.0"), version("1.0.0")))
        git(self.repo, "checkout", "--quiet", "main")
        self.commit("README.md", "Main moved.\n")
        git(self.repo, "checkout", "--quiet", "pending")
        git(self.repo, "merge", "--quiet", "--no-edit", "main")
        # Main's own change isn't pending's: only the listing counts.
        self.assertEqual(promote.check(self.repo, "main", "pending"), ([PATH], []))


if __name__ == "__main__":
    unittest.main()
