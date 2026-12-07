"""Every JSON Schema is served at its ``$id``, https://taflor.org/schemas/<path>.

website/build.sh runs build_schemas.py into the site's ``schemas/`` folder, the image serves
the site from nginx's root, and ``location /schemas/`` in website/nginx/default.conf serves the
files with open CORS. Editors and validators fetch a schema by its ``$id``, so an ``$id`` that
leads nowhere breaks them. Standard library only, like the other website tests.
"""

import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

WEBSITE = Path(__file__).resolve().parents[1]
ROOT = WEBSITE.parent
SCHEMAS = ROOT / "protocol" / "schemas"
NGINX_CONF = WEBSITE / "nginx" / "default.conf"


def load_build_schemas():
    spec = importlib.util.spec_from_file_location(
        "build_schemas", WEBSITE / "build_schemas.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_schemas = load_build_schemas()


def location(conf, prefix):
    """The body of nginx's ``location <prefix> { … }``, nested blocks included."""
    start = re.search(rf"^\s*location {re.escape(prefix)} \{{", conf, re.MULTILINE)
    if start is None:
        return None
    depth, index = 1, start.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(conf[index], 0)
        index += 1
    return conf[start.end() : index - 1]


class SchemasServedTests(unittest.TestCase):
    def test_every_id_maps_to_a_served_file(self):
        ids = {
            json.loads(path.read_text(encoding="utf-8"))["$id"]: path
            for path in SCHEMAS.rglob("*.json")
        }
        self.assertIn("https://taflor.org/schemas/manifest/v2.json", ids)
        with tempfile.TemporaryDirectory() as site:
            build_schemas.copy_schemas(SCHEMAS, Path(site) / "schemas")
            for schema_id, source in sorted(ids.items()):
                with self.subTest(schema_id=schema_id):
                    url = urlsplit(schema_id)
                    self.assertEqual((url.scheme, url.netloc), ("https", "taflor.org"))
                    self.assertTrue(url.path.startswith("/schemas/"))
                    served = Path(site) / url.path.lstrip("/")
                    self.assertTrue(served.is_file(), f"nothing at {url.path}")
                    self.assertEqual(served.read_bytes(), source.read_bytes())

    def test_build_sh_writes_them_into_the_site(self):
        script = (WEBSITE / "build.sh").read_text(encoding="utf-8")
        self.assertIn(
            'python3 "$here/build_schemas.py" "$here/../protocol/schemas" "$dist/schemas"',
            script,
        )

    def test_nginx_serves_them_as_json_schema_with_open_cors(self):
        conf = NGINX_CONF.read_text(encoding="utf-8")
        self.assertIn("root /usr/share/nginx/html;", conf)
        block = location(conf, "/schemas/")
        self.assertIsNotNone(block, "no location /schemas/")
        self.assertIn("try_files $uri =404;", block)
        self.assertIn("default_type application/schema+json;", block)
        self.assertIn('add_header Access-Control-Allow-Origin "*" always;', block)
        self.assertIn("include /etc/nginx/snippets/headers.conf;", block)

    def test_an_id_that_isnt_the_path_fails_the_build(self):
        with tempfile.TemporaryDirectory() as folder:
            schemas = Path(folder) / "schemas"
            (schemas / "manifest").mkdir(parents=True)
            (schemas / "manifest" / "v2.json").write_text(
                json.dumps({"$id": "https://taflor.org/schemas/manifest/v3.json"}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "manifest/v2.json"):
                build_schemas.copy_schemas(schemas, Path(folder) / "out")
            self.assertFalse((Path(folder) / "out").exists())


if __name__ == "__main__":
    unittest.main()
