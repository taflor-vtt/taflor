"""Archives, a fake network and a throwaway public folder for the tests."""

import io
import json
import shutil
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


class FakeNet:
    """The network: ``urls`` maps a URL to bytes."""

    def __init__(self):
        self.urls = {}
        self.calls = []

    def download(self, url):
        self.calls.append(url)
        if url not in self.urls:
            from registry_tools.fetch import FetchError

            raise FetchError(f"{url}: 404")
        return self.urls[url]

    def patch(self, test):
        patcher = mock.patch.object(checks, "download", self.download)
        patcher.start()
        test.addCleanup(patcher.stop)


def public_dir(test):
    """A temporary REGISTRY_PUBLIC_DIR for ``test``, removed afterwards."""
    folder = Path(tempfile.mkdtemp(prefix="registry-public-"))
    test.addCleanup(shutil.rmtree, folder, ignore_errors=True)
    override = override_settings(PUBLIC_DIR=str(folder))
    override.enable()
    test.addCleanup(override.disable)
    return folder
