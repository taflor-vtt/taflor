"""The plugin registry on taflor.org: how nginx serves it and how the stack runs its service.

The registry's service (registry/, deploy/registry.yml) writes index.json into the volume
registry-public. nginx mounts that volume read-only, serves /registry/index.json from it, answers
410 for the former mirror /registry/files/ and proxies the service's own paths
(website/nginx/default.conf). The image is built by .forgejo/workflows/registry-image.yml.
"""

import re
import unittest
from pathlib import Path

WEBSITE = Path(__file__).resolve().parent.parent
ROOT = WEBSITE.parent
CONF = (WEBSITE / "nginx" / "default.conf").read_text(encoding="utf-8")
DEPLOY = WEBSITE / "deploy"
WORKFLOW = ROOT / ".forgejo" / "workflows" / "registry-image.yml"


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


def text(path):
    return path.read_text(encoding="utf-8")


class NginxTests(unittest.TestCase):
    def test_the_index_comes_from_the_volume_with_a_short_cache(self):
        block = location("= /registry/index.json")
        self.assertIn("alias /srv/registry/index.json;", block)
        self.assertIn("default_type application/json;", block)
        self.assertIn('add_header Cache-Control "public, max-age=300";', block)
        self.assertIn('add_header Access-Control-Allow-Origin "*" always;', block)
        self.assertIn("sandbox", block)
        self.assertIn("include /etc/nginx/snippets/headers.conf;", block)
        # "always" would keep a 404 (no index written yet) as well.
        (line,) = [x for x in block.splitlines() if "Cache-Control" in x]
        self.assertNotIn("always", line)

    def test_the_former_mirror_is_gone(self):
        block = location("^~ /registry/files/")
        self.assertIn("return 410;", block)
        self.assertNotIn("alias", block)
        self.assertNotIn("Cache-Control", block)
        self.assertNotIn("/srv/registry/current", CONF)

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


class StackTests(unittest.TestCase):
    def test_nginx_mounts_the_index_volume_read_only(self):
        stack = text(DEPLOY / "deployment.yml")
        self.assertRegex(stack, r"\nvolumes:\n  registry-public:\n")
        self.assertRegex(
            stack,
            r"- type: volume\n\s+source: registry-public\n\s+target: /srv/registry\n"
            r"\s+read_only: true\n\s+volume:\n\s+nocopy: true\n",
        )
        self.assertNotIn("TAFLOR_REGISTRY_DIR", stack)
        self.assertNotIn("TAFLOR_REGISTRY_DIR", text(DEPLOY / "deploy.sh"))

    def test_the_service_writes_the_index_into_the_volume(self):
        service = text(DEPLOY / "registry.yml")
        self.assertIn("REGISTRY_PUBLIC_DIR: /public", service)
        self.assertRegex(
            service, r"- type: volume\n\s+source: registry-public\n\s+target: /public\n"
        )
        self.assertIn("target: /data", service)
        self.assertNotIn("ports:", service)
        self.assertNotIn("traefik_public", service)
        self.assertNotIn("traefik.", service)
        self.assertIn("--compose-file registry.yml", text(DEPLOY / "deploy.sh"))
        self.assertIn(
            "$REGISTRY/sven/taflor-registry-service:latest", text(DEPLOY / "deploy.sh")
        )

    def test_nothing_of_the_old_registry_is_left(self):
        self.assertFalse((DEPLOY / "registry-receive.sh").exists())
        self.assertTrue((DEPLOY / "registry-manage.sh").is_file())
        files = [*DEPLOY.iterdir(), WEBSITE / "nginx" / "default.conf"]
        for path in files:
            content = text(path)
            with self.subTest(path=path.name):
                for gone in (
                    "taflor/registry",
                    "registry-queue",
                    "registry-receive",
                    "REGISTRY_GIT",
                    "REGISTRY_REPO",
                    "known_hosts",
                    "secrets:",
                    "pending",
                    "poll_listings",
                    "mirror_url",
                ):
                    self.assertNotIn(gone, content)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = text(WORKFLOW)

    def test_it_builds_the_registry_image_from_the_repository_root(self):
        self.assertIn("docker build -f registry/Dockerfile", self.workflow)
        self.assertRegex(
            self.workflow, r"docker build -f registry/Dockerfile [^\n]* \.\n"
        )
        self.assertIn("IMAGE_NAME: sven/taflor-registry-service", self.workflow)

    def test_it_runs_on_every_branch_for_what_the_image_holds(self):
        on_push = self.workflow.split("\n  push:\n", 1)[1].split(
            "\n  workflow_dispatch:", 1
        )[0]
        self.assertIn('branches: ["**"]', on_push)
        paths = re.findall(r'^\s+- "([^"]+)"$', on_push, re.MULTILINE)
        for path in (
            "registry/**",
            "server/taflor_server/**/*.py",
            "protocol/**",
            ".forgejo/workflows/registry-image.yml",
        ):
            self.assertIn(path, paths)

    def test_only_main_pushes(self):
        steps = self.workflow.split("      - name: ")
        (push,) = [step for step in steps if "docker push" in step]
        self.assertIn("if: forgejo.ref == 'refs/heads/main'", push)
        self.assertIn("secrets.REGISTRY_TOKEN", push)
        # The token reaches no other step, the build of a branch's code included.
        others = [step for step in steps if step is not push]
        self.assertFalse(any("secrets." in step for step in others))
        self.assertFalse(any("docker login" in step for step in others))

    def test_a_branch_run_leaves_latest_alone(self):
        steps = self.workflow.split("      - name: ")
        (cleanup,) = [step for step in steps if "docker image rm" in step]
        script = cleanup.split("run: |", 1)[1]
        unconditional, main_only = script.split(
            'if [ "$GIT_REF" = refs/heads/main ]; then'
        )
        self.assertNotIn(":latest", unconditional)
        self.assertIn('docker image rm "$image:latest"', main_only)
        self.assertIn("GIT_REF: ${{ forgejo.ref }}", cleanup)


if __name__ == "__main__":
    unittest.main()
