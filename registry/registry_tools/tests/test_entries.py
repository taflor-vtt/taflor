"""The listing format: reading, writing in a stable layout, adding a version, the checks."""

import datetime
import difflib
import unittest

from registry_tools import entries

from .support import REVIEWED, listing

VERSION = {
    "version": "1.0.0",
    "download": "https://example.org/sea-1.0.0.zip",
    "sha256": "a" * 64,
    "size": 1000,
    "tier": "content",
    "reviewed": REVIEWED,
}


class DumpTests(unittest.TestCase):
    def test_round_trip(self):
        data = listing(
            title={"en": 'Sea "patterns"', "de": "Meeresmuster ü"},
            tags=["sea", "cloth"],
            systems=[{"id": "pbta", "version": "^1.0"}],
            versions=[VERSION, {**VERSION, "version": "1.1.0", "status": "yanked", "reason": "A broken\ntile."}],
        )
        text = entries.dump(data)
        again = entries.loads(text)
        self.assertEqual([version["version"] for version in again["versions"]], ["1.1.0", "1.0.0"])
        self.assertEqual(entries.dump(again), text)
        self.assertEqual(again["title"]["de"], "Meeresmuster ü")
        self.assertEqual(again["versions"][0]["reason"], "A broken\ntile.")
        self.assertIn('reviewed = { by = "ci", at = 2026-12-11T07:30:00Z }', text)
        self.assertTrue(text.startswith('owner = "taflor"\nsource = '))

    def test_add_version(self):
        data = listing(versions=[VERSION])
        added = entries.add_version(data, {**VERSION, "version": "1.0.1"})
        self.assertEqual([version["version"] for version in added["versions"]], ["1.0.1", "1.0.0"])
        self.assertEqual(len(data["versions"]), 1)
        with self.assertRaises(ValueError):
            entries.add_version(added, VERSION)
        before = entries.dump(data).splitlines()
        after = entries.dump(added).splitlines()
        changed = [line for line in difflib.ndiff(before, after) if line[:2] in ("- ", "+ ")]
        self.assertTrue(changed and all(line.startswith("+ ") for line in changed), changed)

    def test_path_for(self):
        self.assertEqual(entries.path_for("/r", "plugins", "sea").as_posix(), "/r/plugins/sea.toml")
        for section, listing_id in (("themes", "sea"), ("plugins", "../x"), ("plugins", "Sea")):
            with self.assertRaises(ValueError):
                entries.path_for("/r", section, listing_id)


class ProblemTests(unittest.TestCase):
    def problems(self, data, section="plugins", listing_id="sea"):
        return entries.problems(data, section=section, id=listing_id)

    def test_a_good_listing(self):
        self.assertEqual(self.problems(listing(category="maps", versions=[VERSION])), [])

    def test_required_and_unknown_fields(self):
        found = self.problems({"source": "http://x", "colour": "red", "versions": [{"version": "1.0"}]})
        found += self.problems(listing(icon="https://x.example/i.png", media=[]))
        joined = "\n".join(found)
        for expected in (
            "unknown field 'colour'",
            "unknown field 'icon'",
            "unknown field 'media'",
            "owner:",
            "source: an https URL",
            "version: a strict",
            "sha256:",
            "size:",
            "tier:",
            "reviewed:",
            "download:",
        ):
            self.assertIn(expected, joined)

    def test_statuses(self):
        self.assertIn("reason: a blocked status needs one", "\n".join(self.problems(listing(status="blocked"))))
        found = self.problems(listing(versions=[{**VERSION, "status": "blocked", "reason": "Bad."}]))
        self.assertTrue(any("reasonType: a block needs one" in problem for problem in found))
        found = self.problems(listing(versions=[{**VERSION, "reasonType": "malware"}]))
        self.assertTrue(any("reasonType: only with status blocked" in problem for problem in found))

    def test_versions_once_and_without_build_metadata(self):
        found = self.problems(listing(versions=[VERSION, VERSION, {**VERSION, "version": "1.0.1+b"}]))
        self.assertIn("version 1.0.0: listed twice", found)
        self.assertTrue(any("no build metadata" in problem for problem in found))

    def test_size_limit(self):
        found = self.problems(listing(versions=[{**VERSION, "size": 20_000_001}]))
        self.assertTrue(any("size:" in problem for problem in found))

    def test_reviewed_needs_an_offset(self):
        naive = {"by": "sven", "at": datetime.datetime(2026, 12, 11, 8, 0)}
        found = self.problems(listing(versions=[{**VERSION, "reviewed": naive}]))
        self.assertTrue(any("reviewed:" in problem for problem in found))

    def test_extension(self):
        wheel = {
            "version": "1.0.0",
            "download": "https://example.org/x-1.0.0-py3-none-any.whl",
            "sha256": "b" * 64,
            "size": 10,
            "api": ">=1.1,<2",
            "dependencies": [],
            "reviewed": REVIEWED,
        }
        good = listing(package="taflor-clocks", plugin="clocks", title={"en": "Clocks"}, versions=[wheel])
        self.assertEqual(self.problems(good, "extensions", "clocks"), [])
        bad = listing(
            package="Taflor_Clocks", versions=[{**wheel, "tier": "module", "download": "https://e.org/x.zip"}]
        )
        joined = "\n".join(self.problems(bad, "extensions", "clocks"))
        for expected in ("package:", "title:", "unknown field 'tier'", "ending in .whl"):
            self.assertIn(expected, joined)
        self.assertIn("unknown field 'package'", "\n".join(self.problems(listing(package="x"))))


if __name__ == "__main__":
    unittest.main()
