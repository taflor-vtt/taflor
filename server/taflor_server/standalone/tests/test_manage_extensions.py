"""The Server extensions screen (SPEC §9.5, §10.7, §11.1, E6): the list, the install with its
confirmation and the source rules of the UI, the removal, the jobs, and read-only instances."""

import ipaddress
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from taflor_server.installs import fetch
from taflor_server.models import AuditEntry, ExtensionRecord
from taflor_server.standalone import operator, restart
from taflor_server.standalone.ext_install import actions, lockfile, pipeline
from taflor_server.standalone.manage_extensions import jobs, views
from taflor_server.standalone.tests.test_extension_install import (
    CORE,
    FakeRunner,
    packages,
)
from taflor_server.standalone.tests.test_host import StandaloneWorld

LIST = reverse("standalone_extensions:list")
INSTALL = reverse("standalone_extensions:install")


def remove_url(app):
    return reverse("standalone_extensions:remove", args=[app])


class ScreenMixin(StandaloneWorld):
    def setUp(self):
        super().setUp()
        self.data = Path(tempfile.mkdtemp(prefix="taflor-ext-ui-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        overridden = override_settings(
            TABLE_DATA_DIR=self.data, TAFLOR_CONFIG="", TABLE_INSTALL_JOBS_INLINE=True
        )
        overridden.enable()
        self.addCleanup(overridden.disable)
        operator.reset()
        self.addCleanup(operator.reset)
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for name in (
            restart.SUPERVISOR_ENV,
            "TABLE_SAFE_MODE",
            "TAFLOR_SECURITY_SAFE_MODE",
            "TAFLOR_EXTENSIONS_UI_INSTALL",
            "TAFLOR_EXTENSIONS_GIT_HOSTS",
        ):
            os.environ.pop(name, None)
        self.runner = FakeRunner(packages())
        for target, name, value in (
            (jobs, "RUNNER", self.runner),
            (pipeline, "core_packages", lambda exclude=(): dict(CORE)),
            (lockfile, "_used", None),
        ):
            patched = mock.patch.object(target, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        path = list(sys.path)
        self.addCleanup(sys.path.__setitem__, slice(None), path)
        self.log_in(self.admin)

    def lock(self):
        return lockfile.read_lock(self.data)

    def install(self, source="pip:demo-ext==1.2.0", **extra):
        """The two steps: the source, then the confirmation."""
        response = self.client.post(INSTALL, {"source": source, **extra})
        self.assertEqual(response.status_code, 200, response.content.decode()[-2000:])
        return self.client.post(
            INSTALL, {"source": source, "confirm_step": "1", "confirm": "on", **extra}
        )


class InstallTests(ScreenMixin, TestCase):
    def test_the_source_then_the_confirmation_then_the_job(self):
        response = self.client.post(INSTALL, {"source": "pip:demo-ext==1.2.0"})
        html = response.content.decode()
        self.assertIn("runs with all the rights of the server", html)
        self.assertIn('name="confirm_step"', html)
        # Nothing ran before the confirmation.
        self.assertEqual(self.runner.calls, [])
        # Without the box ticked, it asks again.
        response = self.client.post(
            INSTALL, {"source": "pip:demo-ext==1.2.0", "confirm_step": "1"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.runner.calls, [])
        response = self.client.post(
            INSTALL,
            {"source": "pip:demo-ext==1.2.0", "confirm_step": "1", "confirm": "on"},
        )
        job_url = response["Location"]
        self.assertTrue(job_url.startswith("/manage/extensions/jobs/"))
        html = self.client.get(job_url).content.decode()
        self.assertIn("demo-ext 1.2.0 is installed as demo_ext.", html)
        # Without a supervisor there is no button, with one there is.
        self.assertIn("restart every Taflor process yourself", html)
        self.assertEqual(self.lock()["extensions"]["demo_ext"]["installed_by"], "admin")
        record = ExtensionRecord.objects.get(app_name="demo_ext")
        self.assertEqual(record.status, "pending-restart")
        entry = AuditEntry.objects.get(action="extension.install")
        self.assertEqual((entry.actor_name, entry.target), ("admin", "demo_ext"))
        os.environ[restart.SUPERVISOR_ENV] = "sup1"
        html = self.client.get(job_url).content.decode()
        self.assertIn('value="extension.install"', html)
        self.assertIn(reverse("standalone_restart:request"), html)

    def test_the_page_says_how_to_install_one(self):
        html = self.client.get(LIST).content.decode()
        self.assertIn("How to install a server extension", html)
        command = "taflor extension install pip:&lt;package&gt;==&lt;version&gt;"
        self.assertIn(command, html)
        self.assertIn(f"docker compose exec taflor {command}", html)
        self.assertNotIn("registry:", html)
        self.assertIn("<code>docker compose restart taflor</code>", html)
        for url in (
            "https://taflor.org/docs/hosting/extensions/",
            "https://taflor.org/docs/hosting/docker/#plugins",
            "https://taflor.org/docs/extending/server-extensions/",
        ):
            self.assertIn(f'href="{url}"', html)
        html = self.client.get(LIST, HTTP_ACCEPT_LANGUAGE="de").content.decode()
        self.assertIn("So installierst du eine Servererweiterung", html)
        self.assertIn("in Docker mit <code>docker compose restart taflor</code>", html)

    def test_the_list_shows_it_waiting_for_the_restart(self):
        self.install()
        html = self.client.get(LIST).content.decode()
        self.assertIn("<code>demo_ext</code>", html)
        self.assertIn("loads at the restart", html)
        self.assertIn(remove_url("demo_ext"), html)
        # The recent jobs.
        self.assertIn("Install pip:demo-ext==1.2.0", html)

    def test_a_failed_install_shows_why(self):
        self.install("pip:stuck-ext==1.0.0")
        job = jobs.recent()[0]
        self.assertEqual(job["status"], jobs.FAILED)
        html = self.client.get(
            reverse("standalone_extensions:job", args=[job["id"]])
        ).content.decode()
        self.assertIn("The install failed, and nothing changed", html)
        self.assertIn("has no solution", html)
        self.assertEqual(self.lock()["extensions"], {})

    def test_path_sources_are_the_operators(self):
        response = self.client.post(INSTALL, {"source": f"path:{self.data}"})
        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "taflor extension install on the server", response.content.decode()
        )

    def test_git_only_from_an_allowed_host_at_a_public_address(self):
        response = self.client.post(
            INSTALL, {"source": "git+https://evil.example/a/demo-ext@v1"}
        )
        self.assertEqual(response.status_code, 400)
        html = response.content.decode()
        self.assertIn("Downloads from evil.example are not allowed.", html)
        self.assertIn("github.com, gitlab.com, codeberg.org", html)
        with mock.patch.object(
            fetch, "resolve", return_value=[ipaddress.ip_address("10.0.0.5")]
        ):
            response = self.client.post(
                INSTALL, {"source": "git+https://github.com/a/demo-ext@v1"}
            )
        self.assertIn("github.com is not a public address.", response.content.decode())
        os.environ["TAFLOR_EXTENSIONS_GIT_HOSTS"] = "git.example.org"
        with mock.patch.object(
            fetch, "resolve", return_value=[ipaddress.ip_address("185.199.108.1")]
        ):
            self.install("git+https://git.example.org/a/demo-ext@v1.2.0")
        # The clone may connect to the checked address only.
        self.assertIn(
            (
                "clone",
                "https://git.example.org/a/demo-ext",
                "v1.2.0",
                "185.199.108.1",
            ),
            self.runner.calls,
        )
        self.assertIn("demo_ext", self.lock()["extensions"])

    def test_the_clone_options(self):
        runner = pipeline.Runner(uv="/bin/true", git="/usr/bin/git")
        with mock.patch.object(runner, "_run", return_value="c0ffee\n") as run:
            runner.clone(
                "https://github.com/a/b", "v1", "/tmp/x", address="2001:db8::1"
            )
        args = run.call_args_list[0].args[1]
        self.assertEqual(
            args[:8],
            [
                "-c",
                "protocol.allow=never",
                "-c",
                "protocol.https.allow=always",
                "-c",
                "http.followRedirects=false",
                "-c",
                "http.curloptResolve=github.com:443:[2001:db8::1]",
            ],
        )

    def test_an_app_name_is_a_module_path(self):
        response = self.client.post(
            INSTALL, {"source": "pip:demo-ext==1.2.0", "app": "demo ext; rm"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "A Django app is a Python module path.", response.content.decode()
        )

    def test_taflor_toml_keeps_its_apps(self):
        (self.data / "taflor.toml").write_text('[extensions]\nenabled = ["demo_ext"]\n')
        operator.reset()
        self.install()
        job = jobs.recent()[0]
        self.assertEqual(job["status"], jobs.FAILED)
        self.assertIn("taflor.toml installs demo_ext", job["message"])


class ReadOnlyTests(ScreenMixin, TestCase):
    def test_ui_install_false(self):
        os.environ["TAFLOR_EXTENSIONS_UI_INSTALL"] = "false"
        html = self.client.get(LIST).content.decode()
        self.assertIn(
            "TAFLOR_EXTENSIONS_UI_INSTALL sets extensions.ui_install to false", html
        )
        self.assertNotIn(f'action="{INSTALL}"', html)
        response = self.client.post(
            INSTALL,
            {"source": "pip:demo-ext==1.2.0", "confirm_step": "1", "confirm": "on"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.runner.calls, [])

    def test_the_hosted_preset(self):
        (self.data / "taflor.toml").write_text('[setup]\npreset = "hosted"\n')
        operator.reset()
        self.assertIn("preset hosted sets", self.client.get(LIST).content.decode())

    def test_preconfigured(self):
        with mock.patch.object(
            views,
            "instance_setting",
            side_effect=lambda key, default=None: (
                "preconfigured" if key == "setup.mode" else default
            ),
        ):
            html = self.client.get(LIST).content.decode()
            self.assertIn("This instance is preconfigured", html)
            self.assertEqual(self.client.get(remove_url("x")).status_code, 403)

    def test_admins_only(self):
        self.log_in(self.gm)
        self.assertEqual(self.client.get(LIST).status_code, 403)
        self.assertEqual(
            self.client.post(INSTALL, {"source": "pip:demo-ext==1.2.0"}).status_code,
            403,
        )
        self.assertNotIn(
            LIST, self.client.get(reverse("manage:audit")).content.decode()
        )


class RemoveTests(ScreenMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.install()

    def test_keep_its_tables(self):
        response = self.client.get(remove_url("demo_ext"))
        html = response.content.decode()
        # Not loaded in this process, so only "keep".
        self.assertIn("its tables can't be dropped here", html)
        self.assertNotIn('value="drop"', html)
        response = self.client.post(remove_url("demo_ext"), {"data": "drop"})
        self.assertEqual(response.status_code, 400)
        response = self.client.post(remove_url("demo_ext"), {"data": "keep"})
        job = jobs.get(response["Location"].rstrip("/").rsplit("/", 1)[1])
        self.assertEqual(job["status"], jobs.DONE, job["message"])
        self.assertNotIn("demo_ext", self.lock()["extensions"])
        self.assertFalse(ExtensionRecord.objects.filter(app_name="demo_ext").exists())
        entry = AuditEntry.objects.get(action="extension.remove")
        self.assertEqual(entry.detail["keep_data"], True)

    def test_drop_its_tables_after_a_backup(self):
        held = []
        with (
            mock.patch.object(actions, "app_config") as config,
            mock.patch.object(actions, "has_tables", return_value=True),
            mock.patch.object(
                actions,
                "call_command",
                side_effect=lambda *args, **kw: held.append(args),
            ),
        ):
            config.return_value.label = "demo_ext"
            self.assertIn(
                'value="drop"', self.client.get(remove_url("demo_ext")).content.decode()
            )
            self.client.post(remove_url("demo_ext"), {"data": "drop"})
        self.assertEqual(held, [("backup",), ("migrate", "demo_ext", "zero")])
        self.assertNotIn("demo_ext", self.lock()["extensions"])

    def test_unknown_and_operator_owned(self):
        self.assertEqual(self.client.get(remove_url("nothing_here")).status_code, 404)
        lock = self.lock()
        lock["extensions"]["demo_ext"]["origin"] = "operator"
        lockfile.write_lock(self.data, lock)
        response = self.client.get(remove_url("demo_ext"))
        self.assertEqual(response.status_code, 400)
        self.assertIn("taflor.toml installs demo_ext", response.content.decode())


class JobTests(ScreenMixin, TestCase):
    def test_a_job_whose_process_went_is_stale(self):
        jobs.folder().mkdir(parents=True)
        job = {
            "id": "abcdefghijklmnopqrstuvwx",
            "kind": "install",
            "params": {"source": "pip:x==1"},
            "actor": "admin",
            "actor_id": self.admin.pk,
            "status": jobs.RUNNING,
            "message": "",
            "result": {},
            "created": 1.0,
        }
        jobs.save(job)
        self.assertTrue(jobs.get(job["id"])["stale"])
        self.assertIsNone(jobs.running())
        url = reverse("standalone_extensions:job_status", args=[job["id"]])
        response = self.client.get(url)
        self.assertEqual(response["HX-Refresh"], "true")
        self.assertIn("the server restarted while it ran", response.content.decode())
        self.assertEqual(
            self.client.get(
                reverse("standalone_extensions:job", args=["short"])
            ).status_code,
            404,
        )
