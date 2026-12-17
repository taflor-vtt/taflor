"""Restarting the standalone server (SPEC §9.5, §10.7, OD-31, E5): the request, the "restart
required" banner with its pending changes, the supervisor of ``taflor serve`` and the
websockets it closes first."""

import asyncio
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from channels.generic.websocket import AsyncWebsocketConsumer
from channels.testing import WebsocketCommunicator
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from taflor_server.models import AuditEntry
from taflor_server.standalone import drain, restart, supervisor
from taflor_server.standalone.ext_install import lockfile
from taflor_server.standalone.management.commands import serve
from taflor_server.standalone.tests.test_host import StandaloneWorld

DASHBOARD = reverse("manage:dashboard")
REQUEST = reverse("standalone_restart:request")


def lock_with(**entries):
    lock = lockfile.empty_lock()
    lock["extensions"] = {
        app: {"origin": "ui", "status": "installed", "version": version, "sha256": sha}
        for app, (version, sha) in entries.items()
    }
    return lock


class DataDirMixin:
    def setUp(self):
        super().setUp()
        self.data = Path(tempfile.mkdtemp(prefix="taflor-restart-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        overridden = override_settings(TABLE_DATA_DIR=self.data, TAFLOR_CONFIG="")
        overridden.enable()
        self.addCleanup(overridden.disable)
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for name in (
            restart.SUPERVISOR_ENV,
            "TABLE_SAFE_MODE",
            "TAFLOR_SECURITY_SAFE_MODE",
        ):
            os.environ.pop(name, None)


class ChangesTests(SimpleTestCase):
    def test_what_a_start_would_change(self):
        before = lock_with(a_ext=("1.0", "a" * 64), b_ext=("2.0", "b" * 64))
        loaded = lockfile.Loaded(["a_ext", "b_ext"], before, False)
        self.assertEqual(restart.changes(loaded, ["a_ext", "b_ext"], before, False), [])
        now = lock_with(a_ext=("1.1", "c" * 64), c_ext=("0.1", "d" * 64))
        self.assertEqual(
            restart.changes(loaded, ["a_ext", "c_ext"], now, False),
            [
                "a_ext is updated to 1.1.",
                "c_ext 0.1 is installed and loads.",
                "b_ext is removed.",
            ],
        )

    def test_safe_mode_names_itself_not_each_extension(self):
        lock = lock_with(a_ext=("1.0", "a" * 64))
        loaded = lockfile.Loaded(["a_ext"], lock, False)
        self.assertEqual(
            restart.changes(loaded, [], lock, True),
            ["Safe mode goes on: the installed server extensions stay out."],
        )
        loaded = lockfile.Loaded([], lock, True)
        self.assertEqual(
            restart.changes(loaded, ["a_ext"], lock, False),
            ["Safe mode goes off: the installed server extensions load again."],
        )

    def test_nothing_without_a_record_of_the_start(self):
        self.assertEqual(
            restart.changes(None, ["a_ext"], lockfile.empty_lock(), False), []
        )


class BannerTests(DataDirMixin, StandaloneWorld, TestCase):
    def setUp(self):
        super().setUp()
        loaded = mock.patch.object(
            lockfile, "LOADED", lockfile.Loaded([], lockfile.empty_lock(), False)
        )
        loaded.start()
        self.addCleanup(loaded.stop)
        self.log_in(self.admin)

    def install(self, app="json", version="1.0"):
        # json: an app the next start can import (restart.pending_changes checks).
        lockfile.write_lock(self.data, lock_with(**{app: (version, "a" * 64)}))

    def page(self):
        return self.client.get(DASHBOARD).content.decode()

    def test_no_banner_without_changes(self):
        self.assertNotIn("Restart required", self.page())

    def test_an_app_that_cant_be_imported_is_no_pending_change(self):
        # Review E5: it stays out at the next start as now, so a restart changes nothing.
        self.install("no_such_extension_anywhere")
        self.assertNotIn("Restart required", self.page())

    def test_the_banner_lists_the_changes_with_its_button(self):
        self.install()
        os.environ[restart.SUPERVISOR_ENV] = "sup1"
        html = self.page()
        self.assertIn("Restart required.", html)
        self.assertIn("<li>json 1.0 is installed and loads.</li>", html)
        self.assertIn(f'action="{REQUEST}"', html)
        self.assertIn('name="next" value="/manage/dashboard/"', html)
        # On every screen of the management UI.
        self.assertIn(
            "Restart required.",
            self.client.get(reverse("manage:audit")).content.decode(),
        )

    def test_without_a_supervisor_the_operator_restarts(self):
        self.install()
        html = self.page()
        self.assertIn("restart every Taflor process yourself", html)
        self.assertNotIn(f'action="{REQUEST}"', html)

    def test_replicas_are_named(self):
        self.install()
        os.environ[restart.SUPERVISOR_ENV] = "sup1"
        with override_settings(REDIS_URL="redis://localhost:6379/0"):
            self.assertIn("Restart replicas elsewhere yourself.", self.page())

    def test_restarting_and_failed(self):
        self.install()
        os.environ[restart.SUPERVISOR_ENV] = "sup1"
        state = {
            "id": "sup1",
            "status": "running",
            "started": time.time(),
            "handled": 0,
        }
        restart.write_json(restart.state_path("sup1"), state)
        restart.write_json(restart.request_path(), {"id": "r", "at": time.time() + 1})
        html = self.page()
        self.assertIn("The server is restarting.", html)
        self.assertNotIn("Restart required.", html)
        restart.write_json(
            restart.state_path("sup1"),
            {
                **state,
                "status": "failed",
                "detail": "taflor migrate failed: boom",
                "handled": time.time() + 2,
            },
        )
        html = self.page()
        self.assertIn("The restart failed.", html)
        self.assertIn("taflor migrate failed: boom", html)
        self.assertIn("manage-banner-failed", html)

    def test_only_instance_admins_see_it(self):
        self.install()
        os.environ[restart.SUPERVISOR_ENV] = "sup1"
        request = RequestFactory().get(DASHBOARD)
        request.manage = SimpleNamespace(is_admin=False)
        self.assertIsNone(restart.banner(request))
        request.manage = SimpleNamespace(is_admin=True)
        self.assertEqual(restart.banner(request).title, "Restart required.")
        # Without the management access of manage_view (another page): no banner.
        request = RequestFactory().get("/")
        self.assertIsNone(restart.banner(request))


class RequestTests(DataDirMixin, StandaloneWorld, TestCase):
    def setUp(self):
        super().setUp()
        self.log_in(self.admin)

    def test_the_button_writes_the_request(self):
        os.environ[restart.SUPERVISOR_ENV] = "sup1"
        response = self.client.post(REQUEST, {"next": "/manage/plugins/"})
        self.assertRedirects(
            response, "/manage/plugins/", fetch_redirect_response=False
        )
        asked = json.loads(restart.request_path().read_text())
        self.assertEqual(asked["by"], "admin")
        self.assertAlmostEqual(asked["at"], time.time(), delta=5)
        entry = AuditEntry.objects.get(action="server.restart")
        self.assertEqual(entry.actor_name, "admin")

    def test_elsewhere_goes_to_the_dashboard(self):
        os.environ[restart.SUPERVISOR_ENV] = "sup1"
        response = self.client.post(REQUEST, {"next": "https://evil.example/"})
        self.assertRedirects(response, DASHBOARD, fetch_redirect_response=False)

    def test_without_a_supervisor_nothing_is_asked(self):
        self.client.post(REQUEST)
        self.assertFalse(restart.request_path().exists())

    def test_post_by_an_admin_only(self):
        self.assertEqual(self.client.get(REQUEST).status_code, 405)
        self.log_in(self.gm)
        os.environ[restart.SUPERVISOR_ENV] = "sup1"
        self.assertEqual(self.client.post(REQUEST).status_code, 403)
        self.assertFalse(restart.request_path().exists())

    def test_the_api_for_the_extensions_screen(self):
        asked = restart.request_restart(self.admin, reason="extension.install")
        self.assertEqual(json.loads(restart.request_path().read_text()), asked)
        self.assertEqual(
            AuditEntry.objects.get(action="server.restart").detail,
            {"reason": "extension.install"},
        )


SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


def live_members(group, seconds=5):
    """The processes of process group ``group`` that still run, after waiting up to
    ``seconds`` for them to go. A zombie is left out: it holds no port and no file, and only
    PID 1 can reap an orphan (the image's tini does, a CI container's PID 1 may not)."""
    end = time.monotonic() + seconds
    while True:
        members = [
            pid
            for pid in subprocess.run(
                ["pgrep", "-g", str(group)], capture_output=True, text=True
            ).stdout.split()
            if _state(pid) not in (None, "Z")
        ]
        if not members or time.monotonic() > end:
            return members
        time.sleep(0.1)


def _state(pid):
    """The state letter of process ``pid`` (``R``, ``S``, ``Z`` ...), or None when it's gone."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    return stat.rpartition(")")[2].split()[0]


class SupervisorTests(DataDirMixin, SimpleTestCase):
    def setUp(self):
        super().setUp()
        for name, value in (("DRAIN_SECONDS", 0.2), ("POLL_SECONDS", 0.05)):
            patched = mock.patch.object(supervisor, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        self.lines = []
        self.sup = supervisor.Supervisor(SLEEPER, self.data, write=self.lines.append)
        self.addCleanup(self.kill)

    def kill(self):
        if self.sup.child is not None and self.sup.child.poll() is None:
            self.sup.child.kill()
            self.sup.child.wait()

    def state(self):
        return restart.read_json(restart.state_path(self.sup.id, self.data))

    def test_a_request_restarts_hypercorn(self):
        stale = lockfile.venvs_dir(self.data) / "20261201-000000-old"
        stale.mkdir(parents=True)
        self.sup.start()
        self.sup.save_state()
        first = self.sup.child
        drained = []
        real_stop = self.sup.stop

        def stop():
            drained.append(restart.drain_path(self.sup.id, self.data).exists())
            code = real_stop()
            drained.append(restart.drain_path(self.sup.id, self.data).exists())
            return code

        with (
            mock.patch.object(self.sup, "prepare", return_value=""),
            mock.patch.object(self.sup, "stop", side_effect=stop),
        ):
            self.sup.restart({"id": "r1", "at": time.time(), "by": "admin"})
        self.assertIsNotNone(first.poll())
        self.assertIsNot(self.sup.child, first)
        self.assertIsNone(self.sup.child.poll())
        # Review E6: the venv the stopped hypercorn held goes after the restart.
        self.assertFalse(stale.exists())
        # The drain file is there while hypercorn stops, and gone with the new one.
        self.assertEqual(drained, [False, True])
        self.assertFalse(restart.drain_path(self.sup.id, self.data).exists())
        state = self.state()
        self.assertEqual(state["status"], "running")
        self.assertGreater(state["started"], state["handled"] - 1)
        self.assertIn("Restart requested by admin.", self.lines)

    def test_a_failed_migration_keeps_the_server_running(self):
        self.sup.start()
        first = self.sup.child
        with mock.patch.object(
            self.sup, "prepare", return_value="taflor migrate failed: boom"
        ):
            self.sup.restart({"id": "r1", "at": time.time()})
        self.assertIs(self.sup.child, first)
        self.assertIsNone(first.poll())
        self.assertEqual(
            (self.state()["status"], self.state()["detail"]),
            ("failed", "taflor migrate failed: boom"),
        )

    def test_prepare_runs_sync_migrate_then_the_records(self):
        # EXT-2: the restart writes the extensions' rows as the new hypercorn loads them, as
        # `taflor serve` does, so `taflor extension list` doesn't stay at pending-restart.
        with mock.patch.object(
            self.sup,
            "step",
            side_effect=[
                (1, "sync failed"),
                (0, "No migrations to apply."),
                (1, "records failed"),
            ],
        ) as step:
            self.assertEqual(self.sup.prepare(), "")
        self.assertEqual(
            [call.args[0] for call in step.call_args_list],
            [
                ("extension", "sync"),
                ("migrate",),
                ("manage", "taflor_extension_records"),
            ],
        )
        with mock.patch.object(
            self.sup, "step", side_effect=[(0, ""), (1, "ImproperlyConfigured: x")]
        ) as step:
            self.assertIn(
                "taflor migrate failed: ImproperlyConfigured", self.sup.prepare()
            )
        # A failed migration stops the restart before the rows change.
        self.assertEqual(len(step.call_args_list), 2)

    def test_a_step_runs_a_taflor_command_and_a_signal_stops_it(self):
        with mock.patch.object(
            supervisor,
            "taflor_command",
            side_effect=lambda *args: [sys.executable, "-c", "print('done')"],
        ):
            self.assertEqual(self.sup.step(("migrate",)), (0, "done"))
        sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
        with mock.patch.object(supervisor, "taflor_command", return_value=sleeper):
            threading.Timer(0.3, self.sup.on_signal, (signal.SIGTERM, None)).start()
            started = time.monotonic()
            code, _output = self.sup.step(("migrate",))
        self.assertEqual(code, -1)
        self.assertLess(time.monotonic() - started, 10)

    def test_prepare_waits_for_another_supervisor(self):
        # Review E5: supervisors of one data directory migrate one after the other.
        folder = restart.folder(self.data)
        folder.mkdir(parents=True, exist_ok=True)
        other = open(folder / ".prepare.lock", "a")
        self.addCleanup(other.close)
        fcntl.flock(other, fcntl.LOCK_EX)
        order = []

        def release():
            order.append("other done")
            fcntl.flock(other, fcntl.LOCK_UN)

        threading.Timer(0.4, release).start()
        with mock.patch.object(
            self.sup, "step", side_effect=lambda args: order.append(args) or (0, "")
        ):
            self.assertEqual(self.sup.prepare(), "")
        self.assertEqual(
            order,
            [
                "other done",
                ("extension", "sync"),
                ("migrate",),
                ("manage", "taflor_extension_records"),
            ],
        )

    def test_hypercorns_workers_go_with_it(self):
        # Review E5: hypercorn runs in its own process group, and what is left of the group
        # after it ended is killed, so no worker keeps the port.
        script = (
            "import subprocess, sys, time\n"
            "worker = subprocess.Popen([sys.executable, '-c', "
            "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
            "print(worker.pid, flush=True)\n"
            "time.sleep(60)\n"
        )
        sup = supervisor.Supervisor(
            [sys.executable, "-c", script], self.data, write=self.lines.append
        )
        sup.start()
        self.addCleanup(lambda: sup.child.poll() is None and sup.kill_group())
        self.assertEqual(os.getpgid(sup.child.pid), sup.child.pid)
        time.sleep(0.5)
        with mock.patch.object(supervisor, "STOP_SECONDS", 0.5):
            sup.stop()
        self.assertEqual(live_members(sup.child.pid), [])

    def test_a_hypercorn_that_ends_takes_its_workers_along(self):
        # Review E6: hypercorn ending on its own leaves no worker that keeps the port.
        script = (
            "import subprocess, sys\n"
            "worker = subprocess.Popen([sys.executable, '-c', "
            "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
            "print(worker.pid, flush=True)\n"
            "raise SystemExit(4)\n"
        )
        sup = supervisor.Supervisor(
            [sys.executable, "-c", script], self.data, write=self.lines.append
        )
        with mock.patch("signal.signal"):
            self.assertEqual(sup.run(), 4)
        self.assertEqual(live_members(sup.child.pid), [])

    def test_run_ends_with_hypercorn_and_on_a_signal(self):
        ending = supervisor.Supervisor(
            [sys.executable, "-c", "raise SystemExit(3)"],
            self.data,
            write=self.lines.append,
        )
        self.assertEqual(ending.run(), 3)
        self.assertFalse(restart.state_path(ending.id, self.data).exists())

        # A request newer than the running hypercorn restarts it from the loop, and a signal
        # stops hypercorn and the supervisor.
        def ask_then_stop():
            restart.write_json(
                restart.request_path(self.data), {"id": "r", "at": time.time() + 1}
            )
            time.sleep(0.3)
            self.sup.on_signal(signal.SIGTERM, None)

        with mock.patch.object(self.sup, "restart") as restarted:
            threading.Timer(0.2, ask_then_stop).start()
            code = self.sup.run()
        self.assertTrue(restarted.called)
        self.assertEqual(code, -signal.SIGTERM)
        self.assertFalse(restart.state_path(self.sup.id, self.data).exists())


class ServeTests(DataDirMixin, SimpleTestCase):
    def test_serve_runs_hypercorn_under_the_supervisor(self):
        command = serve.Command()
        with (
            mock.patch.object(supervisor.Supervisor, "run", return_value=0) as run,
            self.assertRaises(SystemExit) as exit,
        ):
            command.exec(["hypercorn"])
        run.assert_called_once()
        self.assertEqual(exit.exception.code, 0)


class EchoConsumer(AsyncWebsocketConsumer):
    left = []

    async def connect(self):
        await self.accept()

    async def disconnect(self, code):
        EchoConsumer.left.append(code)

    async def receive(self, text_data=None, bytes_data=None):
        await self.send(text_data=text_data)


class DrainTests(SimpleTestCase):
    def test_open_websockets_close_with_1012_and_new_ones_wait(self):
        async def scenario():
            middleware = drain.Drain(EchoConsumer.as_asgi())
            EchoConsumer.left.clear()
            socket = WebsocketCommunicator(middleware, "/ws/table/1/")
            connected, _ = await socket.connect()
            self.assertTrue(connected)
            await socket.send_to(text_data="hi")
            self.assertEqual(await socket.receive_from(), "hi")
            self.assertEqual(await middleware.drain(), 1)
            closed = await socket.receive_output()
            self.assertEqual(closed, {"type": "websocket.close", "code": 1012})
            # The app ends in its own time.
            async with asyncio.timeout(10):
                while middleware.connections:
                    await asyncio.sleep(0.01)
            self.assertEqual(EchoConsumer.left, [1012])
            late = WebsocketCommunicator(middleware, "/ws/table/1/")
            connected, code = await late.connect()
            self.assertEqual((connected, code), (False, 1012))
            # Once the drain file goes (a restart that failed), they connect again.
            middleware.draining = False
            again = WebsocketCommunicator(middleware, "/ws/table/1/")
            connected, _ = await again.connect()
            self.assertTrue(connected)
            await again.disconnect()

        asyncio.run(scenario())

    def test_watch_drains_when_the_file_appears(self):
        data = Path(tempfile.mkdtemp(prefix="taflor-drain-"))
        self.addCleanup(shutil.rmtree, data, ignore_errors=True)

        async def scenario():
            middleware = drain.Drain(EchoConsumer.as_asgi())
            with mock.patch.object(drain, "WATCH_SECONDS", 0.01):
                task = asyncio.create_task(drain.watch(middleware, "sup1", data))
                await asyncio.sleep(0.05)
                self.assertFalse(middleware.draining)
                path = restart.drain_path("sup1", data)
                path.parent.mkdir(parents=True)
                path.write_text("now")
                await asyncio.sleep(0.05)
                self.assertTrue(middleware.draining)
                path.unlink()
                await asyncio.sleep(0.05)
                self.assertFalse(middleware.draining)
                task.cancel()

        asyncio.run(scenario())
