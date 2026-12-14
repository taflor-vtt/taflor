"""Archives, wheels, a fake network and a throwaway registry repository for the tests."""

import io
import json
import subprocess
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

from django.test import override_settings

from submissions import checks


def manifest(**fields):
    data = {
        "manifestVersion": 2,
        "id": "moss",
        "version": "1.0.0",
        "kind": "content",
        "title": {"en": "Moss"},
        "license": "CC0-1.0",
        "api": "^1.0",
    }
    data.update(fields)
    return {key: value for key, value in data.items() if value is not None}


def plugin_zip(files=None, **fields):
    """A plugin archive below ``<id>-<version>/``, as a release builds it."""
    data = manifest(**fields)
    top = f"{data['id']}-{data['version']}"
    contents = {"table-plugin.json": json.dumps(data), **(files or {})}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in sorted(contents.items()):
            info = zipfile.ZipInfo(f"{top}/{path}", (2026, 1, 1, 0, 0, 0))
            archive.writestr(info, content)
    return buffer.getvalue()


def content_zip(version="1.0.0", note="green"):
    """A content plugin: T0."""
    return plugin_zip({"notes.md": f"# Moss\n\nA {note} cloth.\n"}, version=version)


def module_zip(version="1.1.0"):
    """The same plugin with an entry module: T3."""
    return plugin_zip(
        {"main.js": "export default function setup(api) {}\n", "notes.md": "# Moss\n"},
        version=version,
        kind="client",
        entry="main.js",
    )


def wheel(package="taflor-clocks", version="1.0.0", requires=("python-dateutil>=2",)):
    name = package.replace("-", "_")
    metadata = f"Metadata-Version: 2.4\nName: {package}\nVersion: {version}\n"
    metadata += "".join(f"Requires-Dist: {item}\n" for item in requires)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{name}/__init__.py", "")
        archive.writestr(f"{name}-{version}.dist-info/METADATA", metadata)
        archive.writestr(f"{name}-{version}.dist-info/WHEEL", "Wheel-Version: 1.0\n")
    return buffer.getvalue()


class FakeNet:
    """The network: ``urls`` maps a URL to bytes, or to a dict for a JSON answer."""

    def __init__(self):
        self.urls = {}
        self.calls = []

    def download(self, url):
        self.calls.append(url)
        if url not in self.urls:
            from registry_tools.fetch import FetchError

            raise FetchError(f"{url}: 404")
        value = self.urls[url]
        return value if isinstance(value, bytes) else json.dumps(value).encode()

    def fetch_json(self, url):
        self.calls.append(url)
        if url not in self.urls:
            from taflor_server.installs.fetch import FetchError

            raise FetchError(f"{url} answered with status 404.", status=404)
        value = self.urls[url]
        return json.loads(value) if isinstance(value, bytes) else value

    def patch(self, test):
        for name in ("download", "fetch_json"):
            patcher = mock.patch.object(checks, name, getattr(self, name))
            patcher.start()
            test.addCleanup(patcher.stop)


def git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=Setup", "-c", "user.email=setup@example.org", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


class RegistryRepo:
    """Two bare repositories in a temporary folder, as on lorebase: ``origin`` is
    taflor/registry with main, ``queue`` the queue repository with the service's branch
    pending. The service's clone is a clone of the queue."""

    def __init__(self, test):
        self.tmp = Path(tempfile.mkdtemp(prefix="registry-test-"))
        test.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])
        self.origin = self.tmp / "origin.git"
        git(self.tmp, "init", "--quiet", "--bare", "--initial-branch=main", str(self.origin))
        self.queue = self.tmp / "queue.git"
        git(self.tmp, "init", "--quiet", "--bare", "--initial-branch=main", str(self.queue))
        seed = self.tmp / "seed"
        git(self.tmp, "clone", "--quiet", str(self.origin), str(seed))
        for folder in ("plugins", "extensions"):
            (seed / folder).mkdir()
            (seed / folder / "README.md").write_text("Listings.\n")
        git(seed, "add", ".")
        git(seed, "commit", "--quiet", "-m", "Bootstrap")
        git(seed, "push", "--quiet", "origin", "HEAD:main")
        self.seed = seed
        self.clone = self.tmp / "clone"
        git(self.tmp, "clone", "--quiet", str(self.queue), str(self.clone))
        override = override_settings(
            REPO=str(self.clone),
            GIT_REMOTE="origin",
            GIT_BRANCH="pending",
            GIT_UPSTREAM=str(self.origin),
            GIT_UPSTREAM_BRANCH="main",
            GIT_SSH_KEY="",
            MIRROR_URL="https://mirror.test/files",
        )
        override.enable()
        test.addCleanup(override.disable)

    def add_listing(self, section, plugin_id, text):
        """Commit a listing on origin's main, as a maintainer would."""
        git(self.seed, "pull", "--quiet", "origin", "main")
        (self.seed / section / f"{plugin_id}.toml").write_text(text)
        git(self.seed, "add", ".")
        git(self.seed, "commit", "--quiet", "-m", f"List {plugin_id}")
        git(self.seed, "push", "--quiet", "origin", "HEAD:main")

    def show(self, path, ref="pending"):
        """A file of the queue's pending, or with ``ref="main"`` of origin's main."""
        repo = self.origin if ref == "main" else self.queue
        return git(self.tmp, "--git-dir", str(repo), "show", f"{ref}:{path}")

    def log(self, ref="pending"):
        repo = self.origin if ref == "main" else self.queue
        return git(self.tmp, "--git-dir", str(repo), "log", "-1", "--format=%an <%ae>%n%B", ref)

    def promote(self):
        """What the promote workflow does: main fast-forwards to the queue's pending."""
        git(self.tmp, "--git-dir", str(self.queue), "push", "--quiet", str(self.origin), "pending:main")
