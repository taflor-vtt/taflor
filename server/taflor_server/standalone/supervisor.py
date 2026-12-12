"""The supervisor of ``taflor serve`` (SPEC §9.5, OD-31): it runs hypercorn as its child and
restarts it when ``restart.request_restart`` asks, without a restart of the container.

The supervisor writes ``restart/supervisor-<id>.json`` (``restart.state``) and gives its id to
hypercorn's processes in ``TAFLOR_SUPERVISOR``. Once a second it looks at
``restart/request.json``. A request newer than the running hypercorn:

1. runs ``taflor extension sync``, ``taflor migrate`` and ``taflor manage
   taflor_extension_records`` in new processes, so they load what the next start loads, as
   ``taflor serve`` does before its first hypercorn. When the migrations fail, hypercorn runs on
   unchanged, and the state is ``failed`` with the reason.
2. writes ``restart/drain-<id>``: hypercorn's processes close the table's websockets with code
   1012 (``drain``), and the clients connect again after the restart.
3. stops hypercorn (SIGTERM, its graceful shutdown) and starts it again.

SIGTERM and SIGINT stop hypercorn the same way, and the supervisor exits with its exit code. So
does a hypercorn that ends on its own: the container's restart policy takes over, as before.
"""

import fcntl
import logging
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

from taflor_server.standalone import restart
from taflor_server.standalone.ext_install import lockfile

logger = logging.getLogger(__name__)

#: How often the supervisor looks for a request, in seconds.
POLL_SECONDS = 1.0
#: How long hypercorn's processes get to close their websockets before it stops.
DRAIN_SECONDS = 2.0
#: How long hypercorn gets to stop after SIGTERM before SIGKILL (its graceful timeout is 3 s).
STOP_SECONDS = 15.0
#: How long ``taflor extension sync`` and ``taflor migrate`` may take.
PREPARE_SECONDS = 30 * 60
#: How much of a failed command's output the state keeps.
DETAIL_CHARS = 2000
#: The command that writes the server extensions' rows, which ``taflor serve`` runs too.
RECORDS_COMMAND = "taflor_extension_records"
#: What a restart runs before it stops hypercorn, in order, each with whether the restart
#: needs it: a failed sync leaves the extensions it couldn't build out, as at a start of the
#: image, and failed rows only make ``taflor extension list`` stale.
PREPARE_STEPS = (
    (("extension", "sync"), False),
    (("migrate",), True),
    (("manage", RECORDS_COMMAND), False),
)


def taflor_command(*args):
    """The ``taflor`` command with ``args``, in this Python."""
    return [sys.executable, "-m", "taflor_server.standalone.cli", *args]


class Supervisor:
    """Runs ``command`` (hypercorn) and restarts it on request. ``write`` is the stream for its
    messages (the command's stdout)."""

    def __init__(self, command, data_dir, write=None):
        self.command = command
        self.data_dir = Path(data_dir)
        self.id = uuid.uuid4().hex[:12]
        self.write = write or (lambda line: print(line, flush=True))
        self.child = None
        self.stopping = None
        self.started = 0.0
        self.handled = 0.0
        self.status = restart.RUNNING
        self.detail = ""

    # --- state

    def save_state(self):
        restart.write_json(
            restart.state_path(self.id, self.data_dir),
            {
                "id": self.id,
                "pid": os.getpid(),
                "status": self.status,
                "detail": self.detail,
                "started": self.started,
                "handled": self.handled,
            },
        )

    def cleanup(self):
        for path in (
            restart.state_path(self.id, self.data_dir),
            restart.drain_path(self.id, self.data_dir),
        ):
            path.unlink(missing_ok=True)

    # --- hypercorn

    def start(self):
        environ = {**os.environ, restart.SUPERVISOR_ENV: self.id}
        # Its own process group: a SIGKILL reaches its workers too (``stop``), and a Ctrl+C in
        # the terminal reaches only the supervisor, which stops hypercorn in order.
        self.child = subprocess.Popen(self.command, env=environ, start_new_session=True)
        self.started = time.time()
        restart.drain_path(self.id, self.data_dir).unlink(missing_ok=True)

    def stop(self):
        """Close the websockets, then stop hypercorn. Its exit code."""
        if self.child.poll() is None:
            drain = restart.drain_path(self.id, self.data_dir)
            drain.parent.mkdir(parents=True, exist_ok=True)
            drain.write_text(f"{time.time()}\n", encoding="utf-8")
            self.wait(DRAIN_SECONDS)
            self.child.send_signal(signal.SIGTERM)
            try:
                self.child.wait(STOP_SECONDS)
            except subprocess.TimeoutExpired:
                logger.warning("hypercorn didn't stop in %s s: killed", STOP_SECONDS)
                self.kill_group()
        code = self.child.wait()
        # Workers that outlived hypercorn would keep the port.
        self.kill_group()
        return code

    def kill_group(self):
        """SIGKILL to what is left of hypercorn's process group."""
        try:
            os.killpg(self.child.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def wait(self, seconds):
        """Sleep ``seconds``, or less when hypercorn ends or a signal stops the supervisor."""
        end = time.monotonic() + seconds
        while time.monotonic() < end and self.stopping is None:
            if self.child is not None and self.child.poll() is not None:
                return
            time.sleep(min(0.1, max(0.0, end - time.monotonic())))

    # --- the loop

    def on_signal(self, number, frame):
        self.stopping = number

    def run(self):
        """Serve until a signal stops the supervisor or hypercorn ends: its exit code."""
        for number in (signal.SIGTERM, signal.SIGINT):
            signal.signal(number, self.on_signal)
        self.start()
        self.save_state()
        try:
            while True:
                code = self.child.poll()
                if code is not None:
                    self.write(f"hypercorn ended with exit code {code}.")
                    # Workers that outlived it would keep the port.
                    self.kill_group()
                    return code
                if self.stopping is not None:
                    return self.stop()
                asked = restart.read_json(restart.request_path(self.data_dir))
                if asked and asked.get("at", 0) > max(self.started, self.handled):
                    self.restart(asked)
                self.wait(POLL_SECONDS)
        finally:
            self.cleanup()

    def restart(self, asked):
        """Handle the request ``asked``: prepare, then stop and start hypercorn."""
        self.handled = asked.get("at", time.time())
        self.status, self.detail = restart.RESTARTING, ""
        self.save_state()
        self.write(f"Restart requested by {asked.get('by') or 'the operator'}.")
        failure = self.prepare()
        if self.stopping is not None:
            return
        if failure:
            self.status, self.detail = restart.FAILED, failure
            self.save_state()
            self.write(f"The restart failed, the server runs on: {failure}")
            return
        code = self.stop()
        if self.stopping is not None:
            return
        self.write(f"hypercorn stopped (exit code {code}), starting it again.")
        self.start()
        self.status = restart.RUNNING
        self.save_state()
        # The venv the stopped hypercorn held is free now, unless another process holds it.
        lockfile.prune_venvs(self.data_dir)

    def prepare(self):
        """Run the sync, the migrations and the extensions' rows of the next start
        (``PREPARE_STEPS``). The reason when a step the restart needs fails, else an empty
        text.

        Under the lock ``restart/.prepare.lock``: the supervisors that share the data directory
        get the same request, and one after the other they find the migrations applied."""
        folder = restart.folder(self.data_dir)
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / ".prepare.lock", "a") as stream:
            while True:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    self.wait(0.5)
                    if self.stopping is not None:
                        return "stopped"
            try:
                for args, needed in PREPARE_STEPS:
                    code, output = self.step(args)
                    if output:
                        self.write(output)
                    if self.stopping is not None:
                        return "stopped"
                    if code != 0 and needed:
                        return (
                            f"taflor {' '.join(args)} failed: {output[-DETAIL_CHARS:]}"
                        )
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)
        return ""

    def step(self, args):
        """Run ``taflor <args>``: ``(exit code, output)``. A signal to the supervisor stops it,
        and so does ``PREPARE_SECONDS``."""
        process = subprocess.Popen(
            taflor_command(*args),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        deadline = time.monotonic() + PREPARE_SECONDS
        while True:
            try:
                output, _ = process.communicate(timeout=0.5)
                return process.returncode, output.strip()
            except subprocess.TimeoutExpired:
                if self.stopping is None and time.monotonic() < deadline:
                    continue
            process.terminate()
            try:
                output, _ = process.communicate(timeout=STOP_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                output, _ = process.communicate()
            if self.stopping is None:
                output = f"{output}\ntook longer than {PREPARE_SECONDS} s"
            return -1, output.strip()
