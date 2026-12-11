"""The plugin registry on taflor.org: how nginx serves it and how its tree arrives (RG-5).

nginx serves /registry/index.json and /registry/files/ from /srv/registry/current, and proxies the
submission service's paths (website/nginx/default.conf). The registry's CI uploads each signed
tree through website/deploy/registry-receive.sh, the forced command of its deploy key. The tests
run that script with a real rsync and rrsync through a stand-in for ssh, and skip without them.
"""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

WEBSITE = Path(__file__).resolve().parent.parent
CONF = (WEBSITE / "nginx" / "default.conf").read_text(encoding="utf-8")
DEPLOY = WEBSITE / "deploy"
RECEIVE = DEPLOY / "registry-receive.sh"


def location(prefix):
    """The body of nginx's ``location <prefix> {...}``, nested blocks included."""
    start = re.search(rf"^\s*location {re.escape(prefix)} \{{", CONF, re.MULTILINE)
    if start is None:
        raise AssertionError(f"no location {prefix}")
    depth, index = 1, start.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(CONF[index], 0)
        index += 1
    return CONF[start.end() : index - 1]


class NginxTests(unittest.TestCase):
    def test_the_index_is_json_with_a_short_cache(self):
        block = location("= /registry/index.json")
        self.assertIn("alias /srv/registry/current/index.json;", block)
        self.assertIn("default_type application/json;", block)
        self.assertIn('add_header Cache-Control "public, max-age=300";', block)
        self.assertIn('add_header Access-Control-Allow-Origin "*" always;', block)
        self.assertIn("sandbox", block)
        self.assertIn("include /etc/nginx/snippets/headers.conf;", block)

    def test_the_mirror_is_immutable_with_fixed_types(self):
        block = location("^~ /registry/files/")
        self.assertIn("alias /srv/registry/current/files/;", block)
        self.assertIn('"public, max-age=31536000, immutable";', block)
        types = dict(
            (suffix, kind)
            for kind, *suffixes in (
                line.strip().rstrip(";").split()
                for line in re.search(r"types \{(.*?)\}", block, re.S)
                .group(1)
                .splitlines()
                if line.strip()
            )
            for suffix in suffixes
        )
        self.assertEqual(types["zip"], "application/zip")
        self.assertEqual(types["whl"], "application/octet-stream")
        self.assertEqual(types["json"], "application/json")
        self.assertEqual(types["svg"], "image/svg+xml")
        self.assertEqual(
            {types[s] for s in ("png", "jpg", "jpeg", "webp")} - {""},
            {
                "image/png",
                "image/jpeg",
                "image/webp",
            },
        )
        self.assertIn("default_type application/octet-stream;", block)
        # An SVG opened on its own runs nothing.
        self.assertIn("default-src 'none'", block)
        self.assertIn("sandbox", block)

    def test_caching_headers_only_on_success(self):
        # "always" would keep a 404 (a file not uploaded yet) for a year.
        for prefix in ("= /registry/index.json", "^~ /registry/files/"):
            with self.subTest(prefix=prefix):
                (line,) = [
                    x for x in location(prefix).splitlines() if "Cache-Control" in x
                ]
                self.assertNotIn("always", line)

    def test_the_service_paths_are_proxied_and_limited(self):
        block = location("~ ^/registry/(?:submit|review|language|static)/")
        self.assertIn("proxy_pass $registry_service;", block)
        self.assertIn("set $registry_service http://registry:8200;", block)
        self.assertIn("resolver 127.0.0.11", block)
        self.assertIn("proxy_set_header X-Forwarded-Proto https;", block)
        self.assertIn("limit_req zone=registry_login burst", block)
        self.assertIn("limit_req zone=registry_login_device burst", block)
        self.assertIn("limit_req zone=registry_submit burst", block)
        self.assertIn("form-action 'self'", block)
        # Under the ingress mesh one address is everyone: the keys are fixed, or the service's
        # device cookie, never the client address.
        self.assertNotIn("$binary_remote_addr", CONF)
        self.assertIn('"~^1:(.+)$" $1;', CONF)
        self.assertIn('"POST:/registry/submit/" "submit";', CONF)
        self.assertIn("real_ip_header X-Forwarded-For;", CONF)

    def test_the_stack_mounts_the_tree_read_only(self):
        stack = (DEPLOY / "deployment.yml").read_text(encoding="utf-8")
        self.assertRegex(
            stack,
            r"source: \$\{TAFLOR_REGISTRY_DIR:\?[^}]*\}\n\s+target: /srv/registry\n"
            r"\s+read_only: true",
        )
        script = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
        self.assertIn(
            'export TAFLOR_REGISTRY_DIR="${TAFLOR_REGISTRY_DIR:-$DEPLOYMENT_DIR/registry}"',
            script,
        )
        self.assertIn("--compose-file registry.yml", script)
        service = (DEPLOY / "registry.yml").read_text(encoding="utf-8")
        self.assertNotIn("ports:", service)
        self.assertNotIn("traefik_public", service)
        self.assertNotIn("traefik.", service)
        # The deploy key is a secret only the container's user can read (ssh insists).
        self.assertIn("REGISTRY_GIT_SSH_KEY: /run/secrets/registry_git_key", service)
        self.assertRegex(service, r'uid: "10001"\n\s+gid: "10001"\n\s+mode: 0400')
        # The service pushes to the queue repository and follows taflor/registry's main.
        self.assertIn(
            "REGISTRY_GIT_UPSTREAM: ${REGISTRY_GIT_UPSTREAM-https://lorebase.eu/taflor/registry.git}",
            service,
        )


TOOLS = all(
    shutil.which(tool) for tool in ("rsync", "rrsync", "flock", "sha256sum", "sh")
)


@unittest.skipUnless(TOOLS, "needs rsync, rrsync, flock and sha256sum")
class ReceiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.served = self.tmp / "registry"
        self.ssh = self.tmp / "ssh"
        # What sshd does for a forced command: the client's command goes to SSH_ORIGINAL_COMMAND.
        self.ssh.write_text(
            f'#!/bin/sh\nshift\nSSH_ORIGINAL_COMMAND="$*" exec sh {RECEIVE}\n',
            encoding="utf-8",
        )
        self.ssh.chmod(0o755)
        self.env = {
            **os.environ,
            "TAFLOR_REGISTRY_DIR": str(self.served),
            "TAFLOR_REGISTRY_KEEP": "2",
        }

    def tree(self, files, name="publish"):
        """A publish/ tree as the CI writes it, with SHA256SUMS. Returns (path, its sha256)."""
        root = self.tmp / name
        shutil.rmtree(root, ignore_errors=True)
        for path, content in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(content)
        lines = [
            f"{hashlib.sha256(files[p]).hexdigest()}  {p}\n" for p in sorted(files)
        ]
        (root / "SHA256SUMS").write_text("".join(lines), encoding="utf-8")
        return root, hashlib.sha256("".join(lines).encode()).hexdigest()

    def upload(self, root):
        return subprocess.run(
            [
                "rsync",
                "-r",
                "--checksum",
                "--delete",
                "--chmod=D755,F644",
                "-e",
                str(self.ssh),
                f"{root}/",
                "jaar:",
            ],
            env=self.env,
            capture_output=True,
            text=True,
        )

    def remote(self, command):
        return subprocess.run(
            [str(self.ssh), "jaar", *command.split()],
            env=self.env,
            capture_output=True,
            text=True,
        )

    def deploy(self, files, name="publish"):
        root, sums = self.tree(files, name)
        self.assertEqual(self.upload(root).returncode, 0)
        result = self.remote(f"activate {sums}")
        self.assertEqual(result.returncode, 0, result.stderr)
        return sums

    def served_files(self):
        current = self.served / "current"
        return sorted(
            str(p.relative_to(current)) for p in current.rglob("*") if p.is_file()
        )

    def test_an_upload_becomes_the_served_release(self):
        self.deploy(
            {
                "index.json": b"{}",
                "files/a/1.0.0.zip": b"zip",
                "files/a/1.0.0/icon.svg": b"<svg/>",
            }
        )
        current = self.served / "current"
        self.assertTrue(current.is_symlink())
        self.assertTrue(os.readlink(current).startswith("releases/"))
        self.assertEqual(
            self.served_files(),
            ["files/a/1.0.0.zip", "files/a/1.0.0/icon.svg", "index.json"],
        )

    def test_a_file_the_new_index_drops_leaves_the_served_tree(self):
        self.deploy({"index.json": b"1", "files/a/1.0.0.zip": b"bad"})
        old = os.readlink(self.served / "current")
        self.deploy({"index.json": b"2"}, name="next")
        self.assertEqual(self.served_files(), ["index.json"])
        # The previous release stays for a rollback.
        self.assertTrue((self.served / old / "files" / "a" / "1.0.0.zip").is_file())

    def test_old_releases_are_pruned(self):
        for number in range(4):
            self.deploy({"index.json": str(number).encode()}, name=f"p{number}")
        releases = sorted(p.name for p in (self.served / "releases").iterdir())
        self.assertEqual(len(releases), 2)
        self.assertIn(
            os.readlink(self.served / "current").removeprefix("releases/"), releases
        )

    def test_another_runs_sums_are_refused(self):
        self.deploy({"index.json": b"1"})
        before = os.readlink(self.served / "current")
        root, _ = self.tree({"index.json": b"2"}, "other")
        self.assertEqual(self.upload(root).returncode, 0)
        result = self.remote("activate " + "0" * 64)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("isn't this run's", result.stderr)
        self.assertEqual(os.readlink(self.served / "current"), before)

    def test_a_changed_file_is_refused(self):
        root, sums = self.tree({"index.json": b"{}", "files/a/1.0.0.zip": b"zip"})
        self.assertEqual(self.upload(root).returncode, 0)
        (self.served / "incoming" / "files" / "a" / "1.0.0.zip").write_bytes(b"other")
        result = self.remote(f"activate {sums}")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.served / "current").exists())

    def test_a_symlink_is_refused(self):
        root, sums = self.tree({"index.json": b"{}", "files/a/1.0.0.zip": b"zip"})
        self.assertEqual(self.upload(root).returncode, 0)
        # What a stolen key could upload with rsync --links: a link whose target has the hash.
        target = self.tmp / "elsewhere.zip"
        target.write_bytes(b"zip")
        link = self.served / "incoming" / "files" / "a" / "1.0.0.zip"
        link.unlink()
        link.symlink_to(target)
        result = self.remote(f"activate {sums}")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink", result.stderr)
        self.assertFalse((self.served / "current").exists())

    def test_a_leftover_current_new_does_not_block(self):
        self.served.mkdir()
        (self.served / "current.new").symlink_to("releases/gone")
        self.deploy({"index.json": b"{}"})
        self.assertEqual(self.served_files(), ["index.json"])
        self.assertFalse((self.served / "current.new").is_symlink())

    def test_paths_outside_the_tree_are_refused(self):
        for bad in ("files/../../x", "other.txt", "files/a//b", "/etc/passwd"):
            with self.subTest(path=bad):
                incoming = self.served / "incoming"
                incoming.mkdir(parents=True, exist_ok=True)
                sums = f"{hashlib.sha256(b'').hexdigest()}  index.json\n{hashlib.sha256(b'').hexdigest()}  {bad}\n"
                (incoming / "SHA256SUMS").write_text(sums, encoding="utf-8")
                (incoming / "index.json").write_bytes(b"")
                result = self.remote(
                    f"activate {hashlib.sha256(sums.encode()).hexdigest()}"
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.served / "current").exists())

    def test_only_upload_and_activate(self):
        for command in ("sh -c id", "", "activate x", "rsync --server --sender -r . ."):
            with self.subTest(command=command):
                result = subprocess.run(
                    ["sh", str(RECEIVE)],
                    env={**self.env, "SSH_ORIGINAL_COMMAND": command},
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
