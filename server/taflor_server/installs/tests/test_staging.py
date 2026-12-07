"""Staging, committing and verifying plugins (``installs.staging``)."""

import datetime
import json
import os
import shutil
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from taflor_server.installs import staging, validate
from taflor_server.installs.tests.archives import MANIFEST, plugin, zipped

SOURCE = {"type": "zip", "name": "moss-1.0.0.zip"}
NOW = datetime.datetime(2026, 12, 7, 12, 0, tzinfo=datetime.UTC)


class StagingTests(SimpleTestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(self.clean)
        data = zipped(
            plugin(
                {
                    "img/moss.svg": '<svg xmlns="http://www.w3.org/2000/svg"/>',
                    "data/a.json": {},
                }
            )
        )
        self.checked = validate.check(
            validate.read_zip(data), archive_sha256=validate.sha256_of(data)
        )

    def clean(self):
        for directory, folders, _files in os.walk(self.root):
            os.chmod(directory, 0o755)
            for name in folders:
                os.chmod(os.path.join(directory, name), 0o755)
        shutil.rmtree(self.root)

    def stage(self, checked=None):
        return staging.stage(
            self.root,
            checked or self.checked,
            source=SOURCE,
            installed_by="ada",
            now=NOW,
        )

    def test_sweep_removes_old_folders_nobody_holds(self):
        self.assertEqual(
            staging.sweep(self.root, keep=set(), before=NOW), []
        )  # no .staging/ yet
        old, held, young = self.stage(), self.stage(), self.stage()
        stray = self.root / staging.STAGING_DIR / "stray-file"
        stray.write_text("x")
        before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=1)
        long_ago = (before - datetime.timedelta(hours=1)).timestamp()
        for path in (old.path, held.path, stray):
            os.utime(path, (long_ago, long_ago))
        removed = staging.sweep(self.root, keep={held.path.name}, before=before)
        self.assertEqual(removed, sorted([old.path.name, stray.name]))
        self.assertFalse(old.path.exists())
        self.assertFalse(stray.exists())
        self.assertTrue(held.path.is_dir())
        self.assertTrue(young.path.is_dir())

    def test_stage_writes_read_only_files_and_the_record(self):
        staged = self.stage()
        self.assertEqual(staged.path.parent, self.root / ".staging")
        self.assertEqual(
            (staged.path / "img" / "moss.svg").read_bytes(),
            self.checked.files["img/moss.svg"],
        )
        self.assertTrue(staging.is_read_only(staged.path / "img" / "moss.svg"))
        self.assertTrue(staging.is_read_only(staged.path / "img"))
        self.assertTrue(staging.is_read_only(staged.path / ".install.json"))
        record = json.loads((staged.path / ".install.json").read_text())
        self.assertEqual(record, staged.record)
        self.assertEqual(
            {
                key: record[key]
                for key in (
                    "id",
                    "version",
                    "kind",
                    "tier",
                    "source",
                    "sha256",
                    "verified",
                    "installed_by",
                )
            },
            {
                "id": "moss",
                "version": "1.0.0",
                "kind": "content",
                "tier": "content",
                "source": SOURCE,
                "sha256": self.checked.sha256,
                "verified": False,
                "installed_by": "ada",
            },
        )
        self.assertEqual(record["installed_at"], "2026-12-07T12:00:00+00:00")
        self.assertEqual(
            sorted(record["files"]), ["data/a.json", "img/moss.svg", MANIFEST]
        )
        self.assertEqual(record["files"]["data/a.json"], validate.sha256_of(b"{}"))

    def test_commit_renames_into_place(self):
        staged = self.stage()
        target = staging.commit(self.root, staged)
        self.assertEqual(target, self.root / "moss" / "1.0.0")
        self.assertFalse(staged.path.exists())
        self.assertTrue(staging.is_read_only(target))
        self.assertEqual(staging.verify(target), [])
        # The same version again is refused, and the staged copy is kept for discard.
        again = self.stage()
        with self.assertRaisesRegex(
            staging.StagingError, "moss@1.0.0 is installed already"
        ):
            staging.commit(self.root, again)
        self.assertTrue(again.path.exists())
        staging.discard(again)
        self.assertFalse(again.path.exists())
        self.assertEqual(list((self.root / ".staging").iterdir()), [])

    def test_a_game_scoped_install(self):
        target = staging.commit(self.root, self.stage(), game="nordlicht")
        self.assertEqual(target, self.root / "g" / "nordlicht" / "moss" / "1.0.0")
        # Its own namespace: the instance may have its own moss@1.0.0.
        self.assertEqual(
            staging.commit(self.root, self.stage()), self.root / "moss" / "1.0.0"
        )
        for key in ("../x", "Nord", "", 5):
            with self.assertRaises(staging.StagingError):
                staging.target_of(self.root, "moss", "1.0.0", key)

    def test_verify_finds_changed_missing_and_extra_files(self):
        target = staging.commit(self.root, self.stage())
        for folder in (target, target / "img", target / "data"):
            os.chmod(folder, 0o755)
        os.chmod(target / "data" / "a.json", 0o644)
        (target / "data" / "a.json").write_text('{"changed": true}')
        os.chmod(target / "img" / "moss.svg", 0o644)
        (target / "img" / "moss.svg").unlink()
        (target / "img" / "extra.svg").write_text("<svg/>")
        self.assertEqual(
            staging.verify(target),
            [
                "data/a.json: changed since it was installed",
                "img/extra.svg: not installed with the plugin",
                "img/moss.svg: missing",
            ],
        )
        (target / ".install.json").chmod(0o644)
        (target / ".install.json").write_text("nope")
        self.assertEqual(
            staging.verify(target), [".install.json is missing or unreadable"]
        )

    def test_a_failed_stage_leaves_nothing(self):
        broken = validate.Checked(
            manifest=self.checked.manifest,
            tier="content",
            files={MANIFEST: b"{}", "a/b.json": b"{}", "a/b.json/c.json": b"{}"},
            sha256="0" * 64,
            verified=False,
        )
        with self.assertRaises(OSError):
            self.stage(broken)
        self.assertEqual(list((self.root / ".staging").iterdir()), [])
