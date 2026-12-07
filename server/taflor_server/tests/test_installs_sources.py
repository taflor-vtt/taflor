"""The plugin sources (``installs.sources``, SPEC §10.1) against a fake web:
GitHub releases, tags and branches with the token kept to GitHub's API host,
manifest URLs and catalogues with their hashes, uploads, folders and dev links."""

import hashlib
import io
import json
import os
import tempfile
import zipfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings
from django.utils import translation

from taflor_server.installs import sources
from taflor_server.installs.fetch import FetchError
from taflor_server.tests.fakeweb import FakeResponse, FakeWeb, redirect

API = "https://api.github.com/repos/someone/lantern"
COMMIT = "a" * 40
TOKEN = "ghp_secret"


def plugin_zip(top="lantern/", manifest=True, extra=b""):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        if manifest:
            archive.writestr(f"{top}table-plugin.json", json.dumps({"id": "lantern"}))
        archive.writestr(f"{top}main.js", "export default {};" + extra.decode())
    return buffer.getvalue()


def sha(data):
    return hashlib.sha256(data).hexdigest()


class GitHubTests(SimpleTestCase):
    def setUp(self):
        translation.activate("en")
        self.addCleanup(translation.deactivate)
        self.web = FakeWeb(self)
        self.archive = plugin_zip()
        self.web.pages.update(
            {
                f"{API}/commits/v1.2.0": FakeResponse({"sha": COMMIT}),
                f"{API}/releases/latest": FakeResponse(
                    {
                        "tag_name": "v1.2.0",
                        "assets": [
                            {"id": 7, "name": "notes.txt"},
                            {"id": 8, "name": "lantern-1.2.0.zip"},
                        ],
                    }
                ),
                f"{API}/releases/assets/8": redirect(
                    "https://objects.githubusercontent.com/asset/8?sig=x"
                ),
                "https://objects.githubusercontent.com/asset/8?sig=x": FakeResponse(
                    self.archive
                ),
            }
        )

    def assert_token_only_to_the_api(self):
        for url, headers in self.web.calls:
            host = url.split("/")[2]
            if host == "api.github.com":
                continue
            with self.subTest(url=url):
                self.assertNotIn("Authorization", headers)

    def test_the_latest_release_and_its_zip_asset(self):
        fetched = sources.from_github("someone/lantern", token=TOKEN)
        self.assertEqual(fetched.data, self.archive)
        self.assertEqual(fetched.sha256, sha(self.archive))
        self.assertEqual(fetched.version, "1.2.0")
        self.assertFalse(fetched.verified)
        self.assertEqual(
            fetched.source,
            {
                "type": "github",
                "repo": "someone/lantern",
                "tag": "v1.2.0",
                "commit": COMMIT,
                "asset": "lantern-1.2.0.zip",
            },
        )
        # The API got the token, the download host didn't.
        api = self.web.headers_to("api.github.com")
        self.assertTrue(api)
        self.assertTrue(all(h["Authorization"] == f"Bearer {TOKEN}" for h in api))
        self.assertTrue(self.web.headers_to("objects.githubusercontent.com"))
        self.assert_token_only_to_the_api()

    def test_a_release_without_a_plugin_asset_takes_the_tag_archive(self):
        source_zip = plugin_zip(top="someone-lantern-aaaaaaa/")
        self.web.pages[f"{API}/releases/assets/8"] = redirect(
            "https://objects.githubusercontent.com/asset/8"
        )
        self.web.pages["https://objects.githubusercontent.com/asset/8"] = FakeResponse(
            plugin_zip(manifest=False)
        )
        self.web.pages[f"{API}/zipball/{COMMIT}"] = redirect(
            "https://codeload.github.com/someone/lantern/legacy.zip/refs/tags/v1.2.0"
        )
        self.web.pages[
            "https://codeload.github.com/someone/lantern/legacy.zip/refs/tags/v1.2.0"
        ] = FakeResponse(source_zip)
        fetched = sources.from_github("someone/lantern", token=TOKEN)
        self.assertEqual(fetched.data, source_zip)
        self.assertIsNone(fetched.source["asset"])
        self.assert_token_only_to_the_api()

    def test_only_a_few_assets_that_fit_are_tried(self):
        assets = [{"id": 20, "name": "huge.zip", "size": 10**9}]
        assets += [{"id": 20 + n, "name": f"other-{n}.zip"} for n in range(1, 6)]
        self.web.pages[f"{API}/releases/latest"] = FakeResponse(
            {"tag_name": "v1.2.0", "assets": assets}
        )
        for n in range(1, 6):
            self.web.pages[f"{API}/releases/assets/{20 + n}"] = FakeResponse(
                plugin_zip(manifest=False)
            )
        self.web.pages[f"{API}/zipball/{COMMIT}"] = FakeResponse(self.archive)
        fetched = sources.from_github("someone/lantern")
        self.assertIsNone(fetched.source["asset"])
        tried = [url for url, _h in self.web.calls if "/releases/assets/" in url]
        self.assertEqual(
            tried, [f"{API}/releases/assets/{20 + n}" for n in range(1, 4)]
        )

    def test_a_tag_without_a_release(self):
        self.web.pages[f"{API}/git/ref/tags/v0.9.0"] = FakeResponse({"ref": "x"})
        self.web.pages[f"{API}/commits/v0.9.0"] = FakeResponse({"sha": "b" * 40})
        # The archive of the commit the source records, not of the tag.
        self.web.pages[f"{API}/zipball/{'b' * 40}"] = redirect(
            "https://codeload.github.com/z"
        )
        self.web.pages["https://codeload.github.com/z"] = FakeResponse(self.archive)
        fetched = sources.from_github("someone/lantern@v0.9.0")
        self.assertEqual((fetched.source["tag"], fetched.version), ("v0.9.0", "0.9.0"))
        self.assertEqual(fetched.source["commit"], "b" * 40)
        self.assertTrue(
            all("Authorization" not in headers for _url, headers in self.web.calls)
        )

    def test_a_branch_is_refused_unless_tracked_in_debug(self):
        with self.assertRaisesMessage(FetchError, "Branches can't be installed"):
            sources.from_github("someone/lantern@main")
        with self.assertRaisesMessage(FetchError, "development only"):
            sources.from_github("someone/lantern@main", track_branch=True)
        self.web.pages[f"{API}/commits/main"] = FakeResponse({"sha": COMMIT})
        self.web.pages[f"{API}/zipball/{COMMIT}"] = redirect(
            "https://codeload.github.com/b"
        )
        self.web.pages["https://codeload.github.com/b"] = FakeResponse(self.archive)
        with override_settings(DEBUG=True):
            fetched = sources.from_github(
                "someone/lantern@main", track_branch=True, token=TOKEN
            )
        self.assertEqual(
            fetched.source,
            {
                "type": "github",
                "repo": "someone/lantern",
                "branch": "main",
                "commit": COMMIT,
                "track_branch": True,
            },
        )
        self.assert_token_only_to_the_api()

    def test_bad_specs_and_no_release(self):
        for spec in ("lantern", "someone/", "a/b/c", "someone/..", "x/y@a..b", ""):
            with (
                self.subTest(spec=spec),
                self.assertRaisesMessage(FetchError, "Not a GitHub repository"),
            ):
                sources.from_github(spec)
        del self.web.pages[f"{API}/releases/latest"]
        with self.assertRaisesMessage(FetchError, "has no release"):
            sources.from_github("someone/lantern")

    def test_the_cap_reaches_the_download(self):
        with self.assertRaisesMessage(FetchError, "larger than"):
            sources.from_github("someone/lantern", max_bytes=10)

    def test_the_update_check(self):
        self.assertEqual(
            sources.available_version(
                {"type": "github", "repo": "someone/lantern"}, token=TOKEN
            ),
            "1.2.0",
        )
        self.assertIsNone(
            sources.available_version(
                {"type": "github", "repo": "someone/lantern", "track_branch": True}
            )
        )


class ManifestAndCatalogueTests(SimpleTestCase):
    MANIFEST = "https://plugins.example/lantern/table-plugin.json"
    DOWNLOAD = "https://plugins.example/lantern/lantern-1.2.0.zip"
    INDEX = "https://catalog.example/index.json"

    def setUp(self):
        translation.activate("en")
        self.addCleanup(translation.deactivate)
        self.web = FakeWeb(self)
        self.archive = plugin_zip()
        self.manifest = {
            "id": "lantern",
            "version": "1.2.0",
            "download": self.DOWNLOAD,
            "sha256": sha(self.archive),
        }
        self.web.pages[self.MANIFEST] = lambda: FakeResponse(self.manifest)
        self.web.pages[self.DOWNLOAD] = FakeResponse(self.archive)
        self.index = {
            "plugins": [
                {
                    "id": "lantern",
                    "versions": [
                        {
                            "version": "1.1.0",
                            "manifest": "https://x/1.1",
                            "sha256": "0" * 64,
                        },
                        {
                            "version": "1.2.0",
                            "manifest": self.MANIFEST,
                            "sha256": sha(self.archive),
                        },
                        {
                            "version": "2.0.0-beta.1",
                            "manifest": "https://x/b",
                            "sha256": "1" * 64,
                        },
                        {
                            "version": "3.0.0",
                            "manifest": "http://insecure",
                            "sha256": "2" * 64,
                        },
                    ],
                }
            ]
        }
        self.web.pages[self.INDEX] = lambda: FakeResponse(self.index)

    def test_a_manifest_url_with_its_hash_is_verified(self):
        fetched = sources.from_manifest_url(self.MANIFEST)
        self.assertTrue(fetched.verified)
        self.assertEqual(fetched.version, "1.2.0")
        self.assertEqual(
            fetched.source,
            {
                "type": "manifest_url",
                "manifest": self.MANIFEST,
                "download": self.DOWNLOAD,
            },
        )
        self.assertTrue(
            all("Authorization" not in headers for _url, headers in self.web.calls)
        )

    def test_a_wrong_hash_is_refused_and_none_is_unverified(self):
        self.manifest["sha256"] = "f" * 64
        with self.assertRaisesMessage(FetchError, "sha256"):
            sources.from_manifest_url(self.MANIFEST)
        del self.manifest["sha256"]
        fetched = sources.from_manifest_url(self.MANIFEST)
        self.assertFalse(fetched.verified)
        self.assertEqual(fetched.sha256, sha(self.archive))

    def test_a_manifest_needs_a_version_and_an_https_download(self):
        for change, message in (
            ({"version": None}, "no version"),
            ({"download": "http://plugins.example/x.zip"}, "no https download"),
            ({"sha256": "ABC"}, "invalid sha256"),
        ):
            manifest = {**self.manifest, **change}
            self.web.pages[self.MANIFEST] = FakeResponse(manifest)
            with (
                self.subTest(change=change),
                self.assertRaisesMessage(FetchError, message),
            ):
                sources.from_manifest_url(self.MANIFEST)

    def test_the_catalogue_gives_the_newest_release_and_its_hash(self):
        fetched = sources.from_catalogue(self.INDEX, "lantern")
        self.assertEqual(fetched.version, "1.2.0")
        self.assertEqual(fetched.expected_sha256, sha(self.archive))
        self.assertEqual(fetched.source["type"], "catalog")
        self.assertEqual(fetched.source["catalog"], self.INDEX)
        # The insecure entry was dropped, the beta loses to the release.
        self.assertEqual(
            [e["version"] for e in sources.parse_catalogue(self.index)["lantern"]],
            ["1.1.0", "1.2.0", "2.0.0-beta.1"],
        )

    def test_the_catalogues_hash_wins_and_versions_must_agree(self):
        self.manifest["sha256"] = "e" * 64
        with self.assertRaisesMessage(FetchError, "differ"):
            sources.from_catalogue(self.INDEX, "lantern", "1.2.0")
        del self.manifest["sha256"]
        self.index["plugins"][0]["versions"][1]["sha256"] = "d" * 64
        with self.assertRaisesMessage(FetchError, "sha256"):
            sources.from_catalogue(self.INDEX, "lantern", "1.2.0")
        self.manifest["version"] = "1.3.0"
        with self.assertRaisesMessage(FetchError, "manifest says 1.3.0"):
            sources.from_catalogue(self.INDEX, "lantern", "1.2.0")
        with self.assertRaisesMessage(FetchError, "has no lantern 9.9.9"):
            sources.from_catalogue(self.INDEX, "lantern", "9.9.9")
        with self.assertRaisesMessage(FetchError, "The catalogue has no torch."):
            sources.from_catalogue(self.INDEX, "torch")

    def test_update_checks(self):
        self.assertEqual(
            sources.available_version(
                {"type": "manifest_url", "manifest": self.MANIFEST}
            ),
            "1.2.0",
        )
        self.assertEqual(
            sources.available_version(
                {"type": "catalog", "catalog": self.INDEX, "id": "lantern"}
            ),
            "1.2.0",
        )
        self.assertIsNone(sources.available_version({"type": "zip"}))

    def test_versions_sort_as_semver(self):
        self.assertEqual(sources.newest(["1.10.0", "1.9.0", "1.10.0-rc.1"]), "1.10.0")
        self.assertEqual(
            sources.newest(["1.0.0-alpha", "1.0.0-alpha.1"]), "1.0.0-alpha.1"
        )
        self.assertEqual(
            sources.newest(["1.0.0-beta.2", "1.0.0-beta.11"]), "1.0.0-beta.11"
        )
        self.assertIsNone(sources.newest(["latest", ""]))


class LocalSourcesTests(SimpleTestCase):
    def setUp(self):
        translation.activate("en")
        self.addCleanup(translation.deactivate)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "lantern"
        self.folder.mkdir()
        (self.folder / "table-plugin.json").write_text("{}")
        (self.folder / "main.js").write_text("export default {};")
        os.utime(self.folder / "main.js", (1_700_000_000, 1_700_000_000))
        os.utime(self.folder / "table-plugin.json", (1_600_000_000, 1_600_000_000))

    def test_a_folder(self):
        fetched = sources.from_folder(str(self.folder))
        self.assertEqual(fetched.folder, self.folder.resolve())
        self.assertEqual(
            fetched.source, {"type": "folder", "path": str(self.folder.resolve())}
        )
        for path, message in (
            ("relative/path", "absolute path"),
            (str(self.folder / "missing"), "No such folder"),
            (str(self.folder.parent), "has no table-plugin.json"),
        ):
            with self.subTest(path=path), self.assertRaisesMessage(FetchError, message):
                sources.from_folder(path)

    def test_a_dev_link_needs_debug_and_versions_by_mtime(self):
        with self.assertRaisesMessage(FetchError, "DEBUG"):
            sources.from_dev_link(str(self.folder))
        with override_settings(DEBUG=True):
            fetched = sources.from_dev_link(str(self.folder))
        self.assertEqual(fetched.version, "0.0.0-dev+1700000000")
        self.assertTrue(fetched.source["dev"])
        self.assertEqual(fetched.source["type"], "folder")

    def test_a_zip_upload_is_capped(self):
        data = plugin_zip()
        fetched = sources.from_zip_upload(data, filename="../x/lantern.zip")
        self.assertEqual(fetched.source, {"type": "zip", "filename": "lantern.zip"})
        self.assertEqual(fetched.sha256, sha(data))
        with self.assertRaisesMessage(FetchError, "larger than"):
            sources.from_zip_upload(io.BytesIO(data), max_bytes=10)

        class Upload(io.BytesIO):
            name = "big.zip"
            size = 10**9

            def chunks(self):
                raise AssertionError("a declared size above the cap isn't read")

        with self.assertRaisesMessage(FetchError, "larger than"):
            sources.from_zip_upload(Upload(), max_bytes=100)

    def test_holds_manifest_reads_one_top_folder_only(self):
        self.assertTrue(sources.holds_manifest(plugin_zip(top="")))
        self.assertTrue(sources.holds_manifest(plugin_zip(top="lantern/")))
        self.assertFalse(sources.holds_manifest(plugin_zip(top="a/b/")))
        self.assertFalse(sources.holds_manifest(b"not a zip"))
