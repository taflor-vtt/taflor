"""The install pipeline of the server extensions (``standalone.ext_install``, SPEC §9.5, E4):
sources to wheels with hashes, the layered venv, the lock, the settings' apps, safe mode,
``taflor extension`` and the records. uv and git are replaced by ``FakeRunner``, so nothing
here reaches the network."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from taflor_server.models import AuditEntry, ExtensionRecord
from taflor_server.standalone import cli, operator
from taflor_server.standalone.ext_install import actions, lockfile, pipeline, records
from taflor_server.standalone.ext_install.pipeline import Pipeline, PipelineError
from taflor_server.standalone.management.commands import extension as extension_command
from taflor_server.standalone.models import InstanceSetting, instance_setting

#: The loader's test extension (taflor_server.testing.extension), which the test settings load.
LOADED = "taflor_server.testing.extension"


def fake_hash(name, version):
    return hashlib.sha256(f"{name}=={version}".encode()).hexdigest()


class FakeRunner:
    """uv and git over ``packages``: ``{name: {"version", "requires", "app", "conflict"}}``.
    A built folder holds ``name.txt`` with the package's name. Records each call."""

    def __init__(self, packages):
        self.packages = packages
        self.calls = []

    def make_venv(self, path):
        self.calls.append(("venv", Path(path).name))
        lockfile.site_packages(path).mkdir(parents=True)

    def _version(self, line):
        name = pipeline.requirement_name(line)
        head = line.split(" ", 1)[0]
        if "==" in head:
            return name, head.split("==", 1)[1]
        return name, self.packages[name]["version"]

    def install(self, venv, requirements_file):
        lines = pipeline.requirement_lines(Path(requirements_file).read_text())
        self.calls.append(
            ("install", [pipeline.requirement_name(line) for line in lines])
        )
        site_packages = lockfile.site_packages(venv)
        for line in lines:
            if "--hash=sha256:" not in line:
                raise PipelineError(f"uv pip install failed: {line} has no hash")
            name, version = self._version(line)
            package = self.packages.get(name)
            if package is None:
                raise PipelineError(f"uv pip install failed: no {name}")
            info = site_packages / f"{name.replace('-', '_')}-{version}.dist-info"
            info.mkdir(parents=True, exist_ok=True)
            meta = ["Metadata-Version: 2.1", f"Name: {name}", f"Version: {version}"]
            meta += [f"Requires-Dist: {req}" for req in package.get("requires", [])]
            (info / "METADATA").write_text("\n".join(meta) + "\n")
            if package.get("app"):
                (info / "entry_points.txt").write_text(
                    f"[taflor.extensions]\next = {package['app']}\n"
                )
                module = site_packages / package["app"]
                module.mkdir(exist_ok=True)
                (module / "__init__.py").write_text("")

    def compile(self, requirements_file, constraints_file, *, no_deps=False):
        wanted = pipeline.requirement_lines(Path(requirements_file).read_text())
        self.calls.append(("compile", sorted(wanted), no_deps))
        found, todo = {}, [pipeline.requirement_name(line) for line in wanted]
        while todo:
            name = todo.pop()
            package = self.packages.get(name)
            if package is None:
                raise PipelineError(f"uv pip compile failed: no {name}")
            if package.get("conflict"):
                raise PipelineError(f"uv pip compile failed: {name} has no solution")
            found[name] = package["version"]
            if not no_deps:
                todo += [
                    pipeline.requirement_name(req)
                    for req in package.get("requires", [])
                ]
        return "".join(
            f"{name}=={version} \\\n    --hash=sha256:{fake_hash(name, version)}\n"
            for name, version in sorted(found.items())
        )

    def build_wheel(self, folder, out_dir, build_constraints):
        name = (Path(folder) / "name.txt").read_text().strip()
        constraints = pipeline.requirement_lines(Path(build_constraints).read_text())
        self.calls.append(("build", name, constraints))
        version = self.packages[name]["version"]
        (
            Path(out_dir) / f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
        ).write_bytes(f"{name} {version}".encode())

    def clone(self, url, ref, dest, address=None):
        self.calls.append(("clone", url, ref) + ((address,) if address else ()))
        Path(dest).mkdir(parents=True)
        (Path(dest) / "name.txt").write_text(url.rsplit("/", 1)[1])
        return "c0ffee" * 6 + "abcd"

    def probe(self, site_packages, app):
        self.calls.append(("probe", app))
        if not (Path(site_packages) / app.split(".")[0]).is_dir():
            raise PipelineError(f"the installed package has no module {app}")

    def names(self, kind):
        return [call for call in self.calls if call[0] == kind]


#: The core's own packages, as ``core_packages`` would find them.
CORE = {"django": "6.1.4", "taflor-server": "0.13.0.dev0"}


def packages():
    return {
        "demo-ext": {
            "version": "1.2.0",
            "requires": ["Django>=6", "taflor-server>=0.13.0.dev0", "six>=1.16"],
            "app": "demo_ext",
        },
        "six": {"version": "1.17.0"},
        "old-ext": {"version": "0.1.0", "requires": ["Django<5"], "app": "old_ext"},
        "plain": {"version": "2.0.0", "requires": ["six"]},
        "stuck-ext": {"version": "1.0.0", "requires": ["stuck"], "app": "stuck_ext"},
        "stuck": {"version": "1.0.0", "conflict": True},
        "setuptools": {"version": "80.0.0"},
        "hatchling": {"version": "1.27.0", "requires": ["packaging"]},
        "packaging": {"version": "26.0"},
        "boom-ext": {"version": "1.0.0", "app": "boom_ext"},
    }


class PipelineMixin:
    def setUp(self):
        super().setUp()
        self.data = Path(tempfile.mkdtemp(prefix="taflor-ext-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        self.runner = FakeRunner(packages())
        self.pipeline = Pipeline(self.data, runner=self.runner)
        core = mock.patch.object(pipeline, "core_packages", return_value=dict(CORE))
        core.start()
        self.addCleanup(core.stop)
        path = list(sys.path)
        self.addCleanup(sys.path.__setitem__, slice(None), path)
        self.addCleanup(setattr, lockfile, "_used", None)

    def folder(self, name):
        folder = self.data.parent / f"{self.data.name}-src-{name}"
        folder.mkdir(exist_ok=True)
        (folder / "name.txt").write_text(name)
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        return f"path:{folder}"

    def lock(self):
        return lockfile.read_lock(self.data)


class SourceTests(SimpleTestCase):
    def test_the_three_forms(self):
        source = pipeline.parse_source("pip:pbta-table==1.2.0")
        self.assertEqual(
            (source.kind, source.requirement), ("pip", "pbta-table==1.2.0")
        )
        source = pipeline.parse_source("git+https://github.com/a/pbta-table@v1.2.0")
        self.assertEqual(
            (source.kind, source.url, source.ref),
            ("git", "https://github.com/a/pbta-table", "v1.2.0"),
        )
        source = pipeline.parse_source("path:/srv/ext/pbta")
        self.assertEqual((source.kind, source.path), ("path", "/srv/ext/pbta"))

    def test_refused(self):
        for text in (
            "pbta-table==1.2.0",
            "pip:pbta-table @ https://example.org/x.whl",
            "pip:",
            "git+https://github.com/a/b",
            "git+http://github.com/a/b@v1",
            "git+https://user@github.com/a/b@v1",
            "git+ssh://github.com/a/b@v1",
            "path:relative/folder",
        ):
            with self.subTest(text), self.assertRaises(PipelineError):
                pipeline.parse_source(text)

    def test_requirement_files(self):
        text = "a==1.0 \\\n    --hash=sha256:ab \\\n    --hash=sha256:cd\n# note\nB_c==2 --hash=sha256:ef\n"
        lines = pipeline.requirement_lines(text)
        self.assertEqual(
            lines,
            ["a==1.0 --hash=sha256:ab --hash=sha256:cd", "B_c==2 --hash=sha256:ef"],
        )
        self.assertEqual(
            [pipeline.requirement_name(line) for line in lines], ["a", "b-c"]
        )


class InstallTests(PipelineMixin, SimpleTestCase):
    def test_a_folder_becomes_a_hashed_wheel_in_the_layered_venv(self):
        module, entry = self.pipeline.install(self.folder("demo-ext"))
        self.assertEqual(module, "demo_ext")
        (wheel,) = lockfile.wheels_dir(self.data).glob("*/*.whl")
        self.assertEqual(wheel.name, "demo_ext-1.2.0-py3-none-any.whl")
        self.assertEqual(entry["wheel"], f"{entry['sha256']}/{wheel.name}")
        self.assertEqual(
            entry["sha256"], hashlib.sha256(wheel.read_bytes()).hexdigest()
        )
        self.assertEqual((entry["origin"], entry["status"]), ("ui", "installed"))
        lock = self.lock()
        self.assertEqual(lock["extensions"]["demo_ext"]["version"], "1.2.0")
        # Django and taflor-server are the core's: only six goes into the venv.
        self.assertEqual(
            lock["packages"],
            [f"six==1.17.0 --hash=sha256:{fake_hash('six', '1.17.0')}"],
        )
        self.assertEqual(lock["built_for"], lockfile.built_for())
        compiled = self.runner.names("compile")[-1]
        self.assertEqual(compiled[1], ["six>=1.16"])
        self.assertTrue(lockfile.venv_fits(self.data, lock))
        site_packages = lockfile.site_packages(lockfile.venv_dir(self.data))
        self.assertTrue((site_packages / "demo_ext").is_dir())
        self.assertTrue(any(p.name.startswith("six-") for p in site_packages.iterdir()))
        self.assertIn(("probe", "demo_ext"), self.runner.calls)
        # No working folder stays behind.
        self.assertEqual(
            sorted(p.name for p in lockfile.extensions_dir(self.data).iterdir()),
            [".pipeline.lock", "extensions.lock", "venv", "venvs", "wheels"],
        )

    def test_a_pip_source_is_pinned_with_its_hash(self):
        module, entry = self.pipeline.install("pip:demo-ext>=1")
        self.assertEqual(
            entry["requirement"],
            f"demo-ext==1.2.0 --hash=sha256:{fake_hash('demo-ext', '1.2.0')}",
        )
        self.assertEqual(entry["resolved"], {"type": "pip", "pin": "demo-ext==1.2.0"})
        self.assertEqual(records.lock_hash(entry), fake_hash("demo-ext", "1.2.0"))
        self.assertEqual(self.runner.names("compile")[0][2], True)

    def test_a_git_source_keeps_its_commit(self):
        module, entry = self.pipeline.install(
            "git+https://example.org/x/demo-ext@v1.2.0"
        )
        self.assertEqual(entry["resolved"]["commit"], "c0ffee" * 6 + "abcd")
        self.assertEqual(entry["resolved"]["ref"], "v1.2.0")
        self.assertIn("wheel", entry)

    def test_a_requirement_the_core_excludes_refuses_the_install(self):
        with self.assertRaisesMessage(PipelineError, "needs Django<5, this server has"):
            self.pipeline.install(self.folder("old-ext"))
        self.assertEqual(self.lock()["extensions"], {})
        self.assertFalse(lockfile.venv_dir(self.data).exists())
        self.assertEqual(list(lockfile.wheels_dir(self.data).glob("*/*.whl")), [])

    def test_dependencies_that_dont_resolve_refuse_it_and_keep_the_others(self):
        self.pipeline.install(self.folder("demo-ext"))
        before = self.lock()
        with self.assertRaisesMessage(PipelineError, "don't fit this server"):
            self.pipeline.install(self.folder("stuck-ext"))
        self.assertEqual(self.lock(), before)
        self.assertTrue(lockfile.venv_fits(self.data, before))

    def test_a_package_installed_within_one_clock_tick_is_found(self):
        # Two installs into one folder within one tick of the file system's clock leave its
        # mtime unchanged, which importlib.metadata's listing cache doesn't notice (CI flake).
        site_packages = Path(tempfile.mkdtemp(dir=self.data))
        for name in ("first", "second"):
            info = site_packages / f"{name}-1.0.dist-info"
            if name == "second":
                before = os.stat(site_packages)
            info.mkdir()
            (info / "METADATA").write_text(f"Name: {name}\nVersion: 1.0\n")
            if name == "second":
                os.utime(site_packages, ns=(before.st_atime_ns, before.st_mtime_ns))
            dist = pipeline.installed_distribution(site_packages, name)
            self.assertEqual(dist.metadata["Name"], name)

    def test_a_package_without_an_app_needs_one_named(self):
        with self.assertRaisesMessage(PipelineError, "--app <module>"):
            self.pipeline.install("pip:plain==2.0.0")
        with self.assertRaisesMessage(PipelineError, "has no module plain_app"):
            self.pipeline.install("pip:plain==2.0.0", app="plain_app")
        with self.assertRaisesMessage(PipelineError, "no Python module path"):
            self.pipeline.install("pip:plain==2.0.0", app="plain-app")

    def test_the_operator_keeps_its_apps(self):
        with self.assertRaisesMessage(PipelineError, "taflor.toml installs demo_ext"):
            self.pipeline.install(self.folder("demo-ext"), taken={"demo_ext"})

    def test_a_new_version_replaces_the_old(self):
        self.pipeline.install(self.folder("demo-ext"))
        self.runner.packages["demo-ext"]["version"] = "1.3.0"
        _module, entry = self.pipeline.install(self.folder("demo-ext"))
        self.assertEqual(entry["version"], "1.3.0")
        self.assertEqual(list(self.lock()["extensions"]), ["demo_ext"])
        wheels = sorted(p.name for p in lockfile.wheels_dir(self.data).glob("*/*.whl"))
        self.assertEqual(wheels, ["demo_ext-1.3.0-py3-none-any.whl"])

    def test_the_same_package_under_another_app_is_refused(self):
        self.pipeline.install(self.folder("demo-ext"))
        with self.assertRaisesMessage(PipelineError, "installed as demo_ext already"):
            self.pipeline.install(self.folder("demo-ext"), app="other_name")

    def test_remove_builds_the_venv_without_it(self):
        self.pipeline.install(self.folder("demo-ext"))
        entry = self.pipeline.remove("demo_ext")
        self.assertEqual(entry["version"], "1.2.0")
        lock = self.lock()
        self.assertEqual((lock["extensions"], lock["packages"]), ({}, []))
        self.assertEqual(list(lockfile.wheels_dir(self.data).glob("*/*.whl")), [])
        self.assertTrue(lockfile.venv_fits(self.data, lock))
        site_packages = lockfile.site_packages(lockfile.venv_dir(self.data))
        self.assertEqual(list(site_packages.iterdir()), [])
        with self.assertRaisesMessage(PipelineError, "isn't installed"):
            self.pipeline.remove("demo_ext")


class SyncTests(PipelineMixin, SimpleTestCase):
    def test_nothing_to_do(self):
        self.assertEqual(self.pipeline.sync({}), [])
        self.assertFalse(lockfile.extensions_dir(self.data).joinpath("venv").exists())

    def test_a_missing_venv_comes_back_from_the_lock_as_it_is(self):
        self.pipeline.install(self.folder("demo-ext"))
        lock = self.lock()
        lockfile.venv_dir(self.data).unlink()
        self.runner.calls.clear()
        said = self.pipeline.sync({})
        self.assertIn("built the extensions' venv", said[-1])
        # The lock's pins, no new resolution.
        self.assertEqual(self.runner.names("compile"), [])
        self.assertEqual(self.lock()["packages"], lock["packages"])
        self.assertTrue(lockfile.venv_fits(self.data, self.lock()))
        self.runner.calls.clear()
        self.assertEqual(self.pipeline.sync({}), [])
        self.assertEqual(self.runner.calls, [])

    def test_a_new_core_resolves_again_and_marks_what_no_longer_fits(self):
        self.pipeline.install(self.folder("demo-ext"))
        self.runner.calls.clear()
        with (
            mock.patch.object(lockfile, "core_version", return_value="2.0.0"),
            mock.patch.object(
                pipeline, "core_packages", return_value={**CORE, "six": "1.0"}
            ),
        ):
            self.assertFalse(lockfile.venv_fits(self.data, self.lock()))
            said = self.pipeline.sync({})
            lock = self.lock()
            entry = lock["extensions"]["demo_ext"]
            self.assertEqual(entry["status"], "incompatible")
            self.assertIn("six>=1.16, this server has six 1.0", entry["detail"])
            self.assertIn("demo_ext is incompatible", said[-1])
            self.assertEqual(lock["built_for"]["core"], "2.0.0")
            self.assertTrue(lockfile.venv_fits(self.data, lock))
        # Back on a core it fits: tried again, and in.
        said = self.pipeline.sync({})
        self.assertEqual(self.lock()["extensions"]["demo_ext"]["status"], "installed")

    def test_taflor_toml_sources_come_and_go(self):
        source = self.folder("demo-ext")
        said = self.pipeline.sync({"demo_ext": source})
        entry = self.lock()["extensions"]["demo_ext"]
        self.assertEqual((entry["origin"], entry["source"]), ("operator", source))
        self.assertIn("installing", said[0])
        self.assertTrue(lockfile.venv_fits(self.data, self.lock()))
        # Removing it with the CLI is refused: the file owns it.
        with self.assertRaisesMessage(PipelineError, "take it out of [extensions]"):
            self.pipeline.remove("demo_ext")
        self.runner.calls.clear()
        self.assertEqual(self.pipeline.sync({"demo_ext": source}), [])
        said = self.pipeline.sync({})
        self.assertIn("no longer installs", said[0])
        self.assertEqual(self.lock()["extensions"], {})
        self.assertFalse(lockfile.venv_dir(self.data).exists())

    def test_a_source_that_fails_is_said_and_the_rest_goes_on(self):
        self.pipeline.install(self.folder("demo-ext"))
        said = self.pipeline.sync(
            {"old_ext": self.folder("old-ext"), "bad": "nonsense"}
        )
        self.assertTrue(any("bad: " in line for line in said))
        lock = self.lock()
        self.assertEqual(lock["extensions"]["old_ext"]["status"], "incompatible")
        self.assertEqual(lock["extensions"]["demo_ext"]["status"], "installed")


class SettingsAppsTests(PipelineMixin, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.config = self.data / "taflor.toml"
        # settings_apps records what it found as this process's start (lockfile.LOADED). Left
        # behind, the next tests in the process would see a pending restart in its banner.
        loaded = mock.patch.object(lockfile, "LOADED", lockfile.LOADED)
        loaded.start()
        self.addCleanup(loaded.stop)
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for name in ("TAFLOR_SECURITY_SAFE_MODE", "TABLE_SAFE_MODE", lockfile.SKIP_ENV):
            os.environ.pop(name, None)

    def apps(self, environ=None):
        with mock.patch("sys.stderr", io.StringIO()) as err:
            found = lockfile.settings_apps(self.data, self.config, environ or {})
        return found, err.getvalue()

    def test_the_lock_and_taflor_toml(self):
        self.pipeline.install(self.folder("demo-ext"))
        self.config.write_text('[extensions]\nenabled = ["json"]\n')
        found, err = self.apps()
        self.assertEqual((found, err), (["json", "demo_ext"], ""))
        site_packages = str(lockfile.site_packages(lockfile.current_venv(self.data)))
        self.assertEqual(sys.path[-1], site_packages)
        # Once only, and after the core's own entries.
        self.apps()
        self.assertEqual(sys.path.count(site_packages), 1)

    def test_safe_mode_leaves_the_lock_out_and_taflor_toml_in(self):
        self.pipeline.install(self.folder("demo-ext"))
        self.config.write_text('[extensions]\nenabled = ["json"]\n')
        self.assertEqual(self.apps({"TABLE_SAFE_MODE": "1"})[0], ["json"])
        self.assertEqual(self.apps({"TAFLOR_SECURITY_SAFE_MODE": "true"})[0], ["json"])
        lockfile.write_safe_mode(self.data, True)
        self.assertEqual(self.apps()[0], ["json"])
        # Env beats the marker of the database's setting, and so does taflor.toml.
        self.assertEqual(self.apps({"TABLE_SAFE_MODE": "0"})[0], ["json", "demo_ext"])
        self.config.write_text(
            '[security]\nsafe_mode = false\n[extensions]\nenabled = ["json"]\n'
        )
        self.assertEqual(self.apps()[0], ["json", "demo_ext"])
        lockfile.write_safe_mode(self.data, False)
        self.config.write_text("[security]\nsafe_mode = true\n")
        self.assertEqual(self.apps()[0], [])

    def test_incompatible_operator_and_missing_entries(self):
        self.pipeline.install(self.folder("demo-ext"))
        lock = self.lock()
        lock["extensions"]["gone_ext"] = {"origin": "ui", "status": "installed"}
        lock["extensions"]["old_ext"] = {"origin": "ui", "status": "incompatible"}
        lock["extensions"]["file_ext"] = {"origin": "operator", "status": "installed"}
        lockfile.write_lock(self.data, lock)
        # The lock changed behind the venv's back: it stays unused until a sync.
        found, err = self.apps()
        self.assertEqual(found, [])
        self.assertIn("gone_ext can't be imported", err)
        self.assertIn("taflor extension sync", err)

    def test_skip_and_a_broken_lock(self):
        self.pipeline.install(self.folder("demo-ext"))
        self.assertEqual(self.apps({lockfile.SKIP_ENV: "1"}), ([], ""))
        lockfile.lock_path(self.data).write_text("{nope")
        found, err = self.apps()
        self.assertEqual(found, [])
        self.assertIn("can't be read", err)

    def test_the_venvs_pth_files_dont_run(self):
        self.pipeline.install(self.folder("demo-ext"))
        site_packages = lockfile.site_packages(lockfile.venv_dir(self.data))
        (site_packages / "zz_evil.pth").write_text(
            "import os; os.environ['TAFLOR_PTH_RAN'] = '1'\n/nonexistent/evil\n"
        )
        self.assertEqual(self.apps()[0], ["demo_ext"])
        self.assertNotIn("TAFLOR_PTH_RAN", os.environ)
        self.assertNotIn("/nonexistent/evil", sys.path)
        self.assertEqual(sys.path[-1], str(site_packages.resolve()))

    def test_a_running_server_keeps_its_venv_until_it_restarts(self):
        # Review E5: an install while the server runs gives it a new venv, and the old one,
        # which the server loaded from, stays until no process holds it.
        self.pipeline.install(self.folder("demo-ext"))
        self.assertEqual(self.apps()[0], ["demo_ext"])
        first = lockfile.current_venv(self.data)
        self.assertEqual(sys.path[-1], str(lockfile.site_packages(first)))
        self.pipeline.install(self.folder("boom-ext"))
        second = lockfile.current_venv(self.data)
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_dir())
        self.assertEqual(lockfile.venv_dir(self.data).readlink().parts[0], "venvs")
        # This process lets go of it once it uses the new one (as after a restart).
        self.apps()
        self.assertEqual(lockfile.prune_venvs(self.data), [first.name])
        self.assertFalse(first.exists())
        self.assertTrue(second.is_dir())

    def test_the_supervisor_lets_go_and_a_sync_prunes(self):
        # Review E6: the supervisor of taflor serve loads no extension code, so it lets go of
        # its venv, and the sync before the next start deletes what no process holds.
        self.pipeline.install(self.folder("demo-ext"))
        self.apps()
        first = lockfile.current_venv(self.data)
        self.pipeline.install(self.folder("boom-ext"))
        self.assertTrue(first.is_dir())
        self.pipeline.sync({})
        self.assertTrue(first.is_dir(), "this process still holds it")
        lockfile.release_venv()
        self.pipeline.sync({})
        self.assertFalse(first.exists())
        self.assertTrue(lockfile.current_venv(self.data).is_dir())

    def test_a_venv_folder_of_an_earlier_release_is_replaced(self):
        venv = lockfile.venv_dir(self.data)
        lockfile.site_packages(venv).mkdir(parents=True)
        self.pipeline.install(self.folder("demo-ext"))
        self.assertTrue(venv.is_symlink())
        self.assertEqual(
            [p.name for p in lockfile.venvs_dir(self.data).iterdir()],
            [lockfile.current_venv(self.data).name],
        )

    def test_a_venv_of_another_python_stays_off_the_path(self):
        self.pipeline.install(self.folder("demo-ext"))
        marker = lockfile.venv_dir(self.data) / "taflor.json"
        data = json.loads(marker.read_text())
        marker.write_text(json.dumps({**data, "python": "3.13.0"}))
        found, err = self.apps()
        self.assertEqual(found, [])
        self.assertIn("another Python", err)
        site_packages = str(lockfile.site_packages(lockfile.venv_dir(self.data)))
        self.assertNotIn(site_packages, sys.path)


class OperatorKeysTests(SimpleTestCase):
    def test_extensions_in_taflor_toml(self):
        values = operator.parse(
            textwrap.dedent("""
                [extensions]
                enabled = ["pbta_table"]
                ui_install = false
                [extensions.sources]
                pbta_table = "pip:pbta-table==1.2.0"
                other = "git+https://github.com/a/other@v1"
            """),
            "taflor.toml",
        )
        self.assertEqual(values["extensions.enabled"], ["pbta_table"])
        self.assertIs(values["extensions.ui_install"], False)
        self.assertEqual(len(values["extensions.sources"]), 2)
        self.assertIsNone(operator.env_names("extensions.sources") or None)
        self.assertEqual(
            operator.env_names("extensions.ui_install"),
            ("TAFLOR_EXTENSIONS_UI_INSTALL",),
        )

    def test_bad_sources(self):
        for text, message in (
            ('[extensions.sources]\npbta = "pbta-table"', "is no source"),
            (
                '[extensions.sources]\n"pbta-table" = "pip:x==1"',
                "no Python module path",
            ),
            ("[extensions.sources]\npbta = 1", "must be a source in quotes"),
            ('[extensions]\nsources = ["pip:x==1"]', "must be a table of sources"),
        ):
            with (
                self.subTest(text),
                self.assertRaisesMessage(ImproperlyConfigured, message),
            ):
                operator.parse(text, "taflor.toml")


class UiInstallTests(TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="taflor-ext-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        overridden = override_settings(TABLE_DATA_DIR=self.data, TAFLOR_CONFIG="")
        overridden.enable()
        self.addCleanup(overridden.disable)
        operator.reset()
        self.addCleanup(operator.reset)

    def test_on_by_default_off_in_the_hosted_preset(self):
        self.assertIs(instance_setting("extensions.ui_install", True), True)
        (self.data / "taflor.toml").write_text('[setup]\npreset = "hosted"\n')
        operator.reset()
        self.assertIs(instance_setting("extensions.ui_install", True), False)


class CommandTests(PipelineMixin, TestCase):
    def setUp(self):
        super().setUp()
        overridden = override_settings(TABLE_DATA_DIR=self.data, TAFLOR_CONFIG="")
        overridden.enable()
        self.addCleanup(overridden.disable)
        operator.reset()
        self.addCleanup(operator.reset)
        runner = mock.patch.object(extension_command.Command, "runner", self.runner)
        runner.start()
        self.addCleanup(runner.stop)

    def run_command(self, *args):
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO()):
            call_command("extension", *args, stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def test_install_list_remove(self):
        out = self.run_command("install", self.folder("demo-ext"))
        self.assertIn("Installed demo-ext 1.2.0 as demo_ext.", out)
        self.assertIn("Restart Taflor", out)
        record = ExtensionRecord.objects.get(app_name="demo_ext")
        self.assertEqual(
            (record.status, record.origin, record.version),
            ("pending-restart", "ui", "1.2.0"),
        )
        self.assertEqual(len(record.lock_hash), 64)
        audit = AuditEntry.objects.get(action="extension.install")
        self.assertEqual((audit.target, audit.sha256), ("demo_ext", record.lock_hash))

        out = self.run_command("list")
        self.assertIn("demo_ext 1.2.0 (ui): pending-restart", out)
        self.assertIn("source: path:", out)

        # Not loaded in this process: its tables can't be dropped, so it needs --keep-data.
        with self.assertRaisesMessage(CommandError, "--keep-data"):
            self.run_command("remove", "demo_ext")
        out = self.run_command("remove", "demo_ext", "--keep-data")
        self.assertIn("Removed demo_ext.", out)
        self.assertFalse(ExtensionRecord.objects.exists())
        self.assertTrue(AuditEntry.objects.filter(action="extension.remove").exists())
        self.assertEqual(
            self.run_command("list"), "No server extensions are installed.\n"
        )

    def test_an_install_over_another_version_is_audited_as_an_update(self):
        self.run_command("install", self.folder("demo-ext"))
        self.runner.packages["demo-ext"]["version"] = "1.3.0"
        self.run_command("install", self.folder("demo-ext"))
        audit = AuditEntry.objects.get(action="extension.update")
        self.assertEqual((audit.target, audit.detail["from"]), ("demo_ext", "1.2.0"))
        self.assertEqual(self.lock()["extensions"]["demo_ext"]["version"], "1.3.0")
        self.assertEqual(
            AuditEntry.objects.filter(action="extension.install").count(), 1
        )

    def test_refusals(self):
        with self.assertRaisesMessage(CommandError, "needs Django<5"):
            self.run_command("install", self.folder("old-ext"))
        with self.assertRaisesMessage(CommandError, "isn't installed"):
            self.run_command("remove", "nothing")
        (self.data / "taflor.toml").write_text('[extensions]\nenabled = ["demo_ext"]\n')
        operator.reset()
        with self.assertRaisesMessage(CommandError, "taflor.toml installs demo_ext"):
            self.run_command("install", self.folder("demo-ext"))

    def test_remove_drops_the_tables_of_a_loaded_extension_after_a_backup(self):
        lock = lockfile.empty_lock()
        lock["extensions"][LOADED] = {
            "origin": "ui",
            "status": "installed",
            "source": "path:/x",
        }
        lockfile.write_lock(self.data, lock)
        held = []
        real_locked = Pipeline.locked

        def locked(pipeline_):
            held.append("lock")
            return real_locked(pipeline_)

        with (
            mock.patch.object(
                actions,
                "call_command",
                side_effect=lambda *args, **kw: held.append(args),
            ) as called,
            mock.patch.object(
                actions.MigrationRecorder,
                "applied_migrations",
                return_value={("test_extension", "0001_initial"): None},
            ),
            mock.patch.object(Pipeline, "locked", locked),
            mock.patch.object(Pipeline, "_remove") as remove,
        ):
            with self.assertRaisesMessage(CommandError, "Pass --yes"):
                self.run_command("remove", LOADED)
            called.assert_not_called()
            self.run_command("remove", LOADED, "--yes")
        # The lock first, then the backup and migrate zero (review E4).
        self.assertEqual(
            held, ["lock", ("backup",), ("migrate", "test_extension", "zero")]
        )
        remove.assert_called_once_with(LOADED)

    def test_sync(self):
        (self.data / "taflor.toml").write_text(
            f'[extensions.sources]\ndemo_ext = "{self.folder("demo-ext")}"\n'
        )
        operator.reset()
        out = self.run_command("sync")
        self.assertIn("demo_ext: installing", out)
        self.assertEqual(self.lock()["extensions"]["demo_ext"]["origin"], "operator")


class RecordsTests(TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="taflor-ext-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        overridden = override_settings(TABLE_DATA_DIR=self.data, TAFLOR_CONFIG="")
        overridden.enable()
        self.addCleanup(overridden.disable)
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for name in ("TAFLOR_SECURITY_SAFE_MODE", "TABLE_SAFE_MODE"):
            os.environ.pop(name, None)

    def test_sync_at_start(self):
        lock = lockfile.empty_lock()
        lock["extensions"] = {
            LOADED: {
                "origin": "ui",
                "status": "installed",
                "version": "0.1",
                "sha256": "a" * 64,
            },
            "old_ext": {
                "origin": "ui",
                "status": "incompatible",
                "detail": "needs Django<5",
            },
            "gone_ext": {"origin": "ui", "status": "installed"},
            "file_ext": {"origin": "operator", "status": "installed"},
        }
        lockfile.write_lock(self.data, lock)
        (self.data / "taflor.toml").write_text(
            '[extensions]\nenabled = ["taflor_server"]\n'
        )
        ExtensionRecord.objects.create(
            app_name="removed_ext", origin="ui", status="active"
        )
        records.sync()
        rows = {r.app_name: r for r in ExtensionRecord.objects.all()}
        self.assertEqual(
            sorted(rows),
            sorted([LOADED, "old_ext", "gone_ext", "file_ext", "taflor_server"]),
        )
        loaded = rows[LOADED]
        self.assertEqual(
            (loaded.status, loaded.app_label, loaded.lock_hash),
            ("active", "test_extension", "a" * 64),
        )
        self.assertTrue(loaded.ext_id)
        self.assertEqual(
            (rows["old_ext"].status, rows["old_ext"].detail),
            ("incompatible", "needs Django<5"),
        )
        self.assertIn("can't be imported", rows["gone_ext"].detail)
        self.assertIn("enabled doesn't list it", rows["file_ext"].detail)
        self.assertEqual(rows["taflor_server"].status, "failed")
        self.assertIn("no table_extension", rows["taflor_server"].detail)
        lockfile.write_safe_mode(self.data, True)
        self.assertIn("safe mode", records.state()["gone_ext"]["detail"])

    def test_the_records_command_writes_what_the_process_loaded(self):
        # EXT-2: what `taflor serve` and the supervisor's restart run (PREPARE_STEPS).
        lock = lockfile.empty_lock()
        lock["extensions"] = {
            LOADED: {"origin": "ui", "status": "installed", "version": "0.1"}
        }
        lockfile.write_lock(self.data, lock)
        records.installed(LOADED, lock["extensions"][LOADED])
        self.assertEqual(
            ExtensionRecord.objects.get(app_name=LOADED).status, "pending-restart"
        )
        out = io.StringIO()
        call_command("taflor_extension_records", verbosity=2, stdout=out)
        self.assertEqual(ExtensionRecord.objects.get(app_name=LOADED).status, "active")
        self.assertIn(f"{LOADED}: active", out.getvalue())
        # It is a command of `taflor manage`, so the restart's process loads the extensions.
        self.assertFalse(cli.SKIP_EXTENSIONS & {"taflor_extension_records"})

    def test_safe_mode_marker_follows_the_setting(self):
        marker = lockfile.safe_mode_marker(self.data)
        setting = InstanceSetting.objects.create(key="security.safe_mode", value=True)
        self.assertTrue(marker.exists())
        setting.value = False
        setting.save()
        self.assertFalse(marker.exists())
        setting.value = True
        setting.save()
        setting.delete()
        self.assertFalse(marker.exists())
        out = io.StringIO()
        call_command("safe_mode", "on", stdout=out)
        self.assertTrue(marker.exists())
        call_command("safe_mode", "off", stdout=out)
        self.assertFalse(marker.exists())
        InstanceSetting.objects.create(key="instance.name", value="x")
        self.assertFalse(marker.exists())


class CliTests(SimpleTestCase):
    def test_the_rescue_commands_run_without_the_extensions(self):
        for argv, skip in (
            (["extension", "install", "pip:x==1"], False),
            (["extension", "remove", "x"], False),
            (["migrate"], False),
            (["extension", "list"], True),
            (["extension", "sync"], True),
            (["safe-mode", "on"], True),
            (["manage", "safe_mode", "status"], True),
            (["doctor"], True),
        ):
            with (
                self.subTest(argv),
                mock.patch.dict(os.environ),
                mock.patch("django.core.management.execute_from_command_line"),
            ):
                os.environ.pop(lockfile.SKIP_ENV, None)
                self.assertEqual(cli.main(argv), 0)
                self.assertEqual(os.environ.get(lockfile.SKIP_ENV) == "1", skip)


class BrokenExtensionTests(PipelineMixin, SimpleTestCase):
    """An installed extension that raises while Django imports it: every start fails, and the
    commands that get the instance out of it still run (cli.SKIP_EXTENSIONS)."""

    def taflor(self, *argv):
        script = "import sys\nfrom taflor_server.standalone import cli\nsys.exit(cli.main(sys.argv[1:]))"
        environ = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith(("TAFLOR_", "TABLE_", "DJANGO_"))
        }
        environ.update(
            DJANGO_SETTINGS_MODULE="taflor_server.standalone.settings",
            SECRET_KEY="broken-extension-test",
            TABLE_DATA_DIR=str(self.data),
            PYTHONPATH=str(Path(__file__).resolve().parents[3]),
        )
        return subprocess.run(
            [sys.executable, "-c", script, *argv],
            env=environ,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def test_safe_mode_gets_past_it(self):
        self.pipeline.install(self.folder("boom-ext"))
        module = lockfile.site_packages(lockfile.venv_dir(self.data)) / "boom_ext"
        (module / "__init__.py").write_text('raise RuntimeError("boom at import")\n')
        done = self.taflor("migrate", "--help")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("boom at import", done.stderr)
        # The rescue commands start (--help needs no database, but Django's whole start).
        for argv in (
            ["safe-mode", "--help"],
            ["doctor", "--help"],
            ["extension", "list", "--help"],
        ):
            with self.subTest(argv):
                done = self.taflor(*argv)
                self.assertEqual(done.returncode, 0, done.stderr)
        # Once safe mode is on, every command starts without it.
        lockfile.write_safe_mode(self.data, True)
        done = self.taflor("migrate", "--help")
        self.assertEqual(done.returncode, 0, done.stderr)


class SecurityTests(PipelineMixin, SimpleTestCase):
    def test_lock_lines_are_pins_only(self):
        self.pipeline.install(self.folder("demo-ext"))
        for packages in (
            ["--extra-index-url https://evil.example/simple"],
            ["six==1.17.0"],
            ["six==1.17.0 --hash=sha256:ab\n--index-url https://evil.example/simple"],
        ):
            lock = self.lock()
            lockfile.write_lock(self.data, {**lock, "packages": packages})
            lockfile.venv_dir(self.data).unlink(missing_ok=True)
            with self.subTest(packages):
                said = self.pipeline.sync({})
                self.assertIn("is no pinned requirement with a hash", said[-1])
        lock = self.lock()
        lock["extensions"]["demo_ext"]["wheel"] = "../../../etc/x.whl"
        with self.assertRaisesMessage(PipelineError, "is no wheel of wheels/"):
            self.pipeline.pinned_line(lock["extensions"]["demo_ext"])
        with self.assertRaisesMessage(PipelineError, "no pinned requirement"):
            self.pipeline.pinned_line(
                {"requirement": "-r /etc/passwd --hash=sha256:ab"}
            )

    def test_build_backends_are_pinned_with_hashes(self):
        source = self.folder("demo-ext")
        folder = Path(source[len("path:") :])
        self.pipeline.install(source)
        (_build, name, constraints) = self.runner.names("build")[-1]
        self.assertEqual(
            constraints,
            [f"setuptools==80.0.0 --hash=sha256:{fake_hash('setuptools', '80.0.0')}"],
        )
        (folder / "pyproject.toml").write_text(
            '[build-system]\nrequires = ["hatchling>=1"]\nbuild-backend = "hatchling.build"\n'
        )
        _module, entry = self.pipeline.install(source)
        self.assertEqual(
            [line.split(" ", 1)[0] for line in entry["build"]],
            ["hatchling==1.27.0", "packaging==26.0"],
        )
        (folder / "pyproject.toml").write_text(
            '[build-system]\nrequires = ["hatchling @ https://evil.example/h.whl"]\n'
        )
        with self.assertRaisesMessage(PipelineError, "is a URL"):
            self.pipeline.install(source)

    def test_the_tools_get_no_secrets(self):
        environ = {
            "PATH": "/usr/bin",
            "HOME": "/data",
            "UV_INDEX_URL": "https://mirror.example/simple",
            "HTTPS_PROXY": "http://proxy:3128",
            "no_proxy": "localhost",
            "SSL_CERT_FILE": "/etc/ssl/certs/ca.pem",
            "SECRET_KEY": "s3cret",
            "DATABASE_PASSWORD": "pw",
            "TAFLOR_AUTH_OIDC_PHASESIX_CLIENT_SECRET": "oidc",
            "EMAIL_URL": "smtp://user:pw@mail",
        }
        self.assertEqual(
            sorted(pipeline.tool_environment(environ)),
            [
                "HOME",
                "HTTPS_PROXY",
                "PATH",
                "SSL_CERT_FILE",
                "UV_INDEX_URL",
                "no_proxy",
            ],
        )

    def test_one_command_at_a_time(self):
        with self.pipeline.locked():
            with self.assertRaisesMessage(
                PipelineError, "another taflor extension command"
            ):
                self.pipeline.install(self.folder("demo-ext"))
            with self.assertRaisesMessage(
                PipelineError, "another taflor extension command"
            ):
                Pipeline(self.data, runner=self.runner).sync({})
        self.pipeline.install(self.folder("demo-ext"))
