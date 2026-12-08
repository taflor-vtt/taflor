"""``scripts/doc_refs.py``: the code-reference linter of the docs (G6)."""

import importlib.util
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "doc_refs.py"
spec = importlib.util.spec_from_file_location("doc_refs", SCRIPT)
doc_refs = importlib.util.module_from_spec(spec)
sys.modules["doc_refs"] = doc_refs
spec.loader.exec_module(doc_refs)

FILES = {
    "server/taflor_server/__init__.py": "",
    "server/taflor_server/api.py": """\
        from taflor_server import registry
        from taflor_server.host import TableHost as Host
        from .models import TableObject

        __all__ = ["create_object", "registry"]


        def create_object(table, user, kind, values):
            pass
        """,
    "server/taflor_server/registry.py": """\
        class Messages:
            name = "messages"

            def register(self, message_type):
                self.last = message_type


        messages = Messages()
        """,
    "server/taflor_server/host.py": """\
        from abc import ABC


        class TableHost(ABC):
            def role_for(self, table, user):
                pass


        class DefaultHost(TableHost):
            def table_created(self, table):
                pass
        """,
    "server/taflor_server/models.py": """\
        from django.db import models


        class TableObject(models.Model):
            pass
        """,
    "server/taflor_server/static/table/js/api/index.js": """\
        export { Emitter } from "../Emitter.js";
        export * as effects from "./effects.js";
        export const API_VERSION = "1.0.0";
        /** @typedef {object} Plugin */
        """,
    "testkit/index.js": 'export { mountPlugin } from "./src/mount.js";\n',
    "docs/examples/plugins/lantern/main.js": "",
}

GOOD = """\
    # Good

    `server/taflor_server/api.py`, `taflor_server/host.py`, `static/table/js/api/index.js`,
    `docs/examples/plugins/<id>/main.js`, `docs/<id>/access/` (a route) and
    [the module](../server/taflor_server/registry.py) is no repository path, since it is relative.
    `taflor_server.api`, `api.create_object()`, `api.registry.messages.register`,
    `taflor_server.host.DefaultHost.role_for`, `taflor_server.models.TableObject.objects`,
    `api.Host.role_for`, `api.TableObject`, `taflor_server.E001` and `ctx.messages.send`.

    | export | stability |
    |---|---|
    | `API_VERSION` | stable |
    | type definitions (`Plugin`, `Whatever`) | stable |
    | `effects`, `Emitter` | experimental |

    ```python
    from taflor_server import api
    from taflor_server.host import DefaultHost

    api.registry.messages.register("x.a.b")
    ```

    ```python
    "sheets": {"not": "python on its own"},
    ```

    ```js
    import { Emitter, effects } from "@taflor/api";
    import { mountPlugin } from "@taflor/testkit";
    ```

    ```python
    --8<-- "nothing/here.py"
    ```
    """

BAD = """\
    # Bad

    `server/taflor_server/gone.py`, `docs/examples/plugins/<id>/gone.js`, `api.delete_everything`,
    `taflor_server.host.TableHost.nothing`, `taflor_server.nowhere.thing` and
    [gone](server/taflor_server/old.py).

    | export | stability |
    |---|---|
    | `pings` | experimental |

    ```python
    from taflor_server import api
    from taflor_server.host import NoHost

    api.registry.nothing()
    ```

    ```js
    import { TableObject } from "@taflor/api";
    ```
    """


class DocRefsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="taflor-doc-refs-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for name, text in FILES.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(text))

    def page(self, name, text):
        path = self.root / "docs" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))

    def test_what_exists_passes(self):
        self.page("good.md", GOOD)
        self.assertEqual(doc_refs.check(self.root), [])

    def test_every_kind_of_miss_is_named_with_its_line(self):
        self.page("bad.md", BAD)
        found = {text for _page, _line, text in doc_refs.check(self.root)}
        self.assertEqual(
            found,
            {
                "server/taflor_server/gone.py: no such file or folder",
                "docs/examples/plugins/<id>/gone.js: nothing matches",
                "`api.delete_everything`: taflor_server.api has no delete_everything",
                "`taflor_server.host.TableHost.nothing`: taflor_server.host.TableHost has no nothing",
                "`taflor_server.nowhere.thing`: taflor_server has no nowhere",
                "server/taflor_server/old.py: no such file or folder",
                "@taflor/api exports no pings (its export table)",
                "taflor_server.host.NoHost: taflor_server.host has no NoHost",
                "taflor_server.api.registry.nothing: taflor_server.registry has no nothing",
                "@taflor/api exports no TableObject",
            },
        )
        lines = {text: line for _page, line, text in doc_refs.check(self.root)}
        self.assertEqual(
            lines["server/taflor_server/gone.py: no such file or folder"], 3
        )

    def test_schema_names_are_below_protocol_schemas(self):
        schema = self.root / "protocol/schemas/protocol/v3/state.json"
        schema.parent.mkdir(parents=True)
        schema.write_text("{}")
        self.page("p.md", "`protocol/v3/state.json` and `protocol/v3/gone.json`\n")
        self.assertEqual(
            [text for _page, _line, text in doc_refs.check(self.root)],
            ["protocol/v3/gone.json: no such file or folder"],
        )

    def test_the_external_links_leave_placeholders_out(self):
        self.page(
            "links.md",
            "[a](https://lorebase.eu/taflor/taflor), https://table.example.org/x, "
            "`https://<host>/x`, `https://codeberg.org/you/x` and https://lorebase.eu/taflor/taflor.\n"
            "\n```sh\ncurl https://lorebase.eu/example/x\n```\n",
        )
        self.assertEqual(
            doc_refs.external_links(self.root),
            {"https://lorebase.eu/taflor/taflor": ["docs/links.md", "docs/links.md"]},
        )
        with mock.patch.object(doc_refs, "fetch", return_value="HTTP 404"):
            self.assertEqual(
                doc_refs.check_links(self.root),
                [
                    (
                        "https://lorebase.eu/taflor/taflor",
                        ["docs/links.md"] * 2,
                        "HTTP 404",
                    )
                ],
            )

    def test_the_repository_passes(self):
        self.assertEqual(doc_refs.check(), [])


if __name__ == "__main__":
    unittest.main()
