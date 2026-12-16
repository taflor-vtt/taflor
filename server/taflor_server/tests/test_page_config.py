"""The table page's config (``#table-config``, SPEC §3.5, §5.8): the shape of
``page-config/v1.json`` for every host, what the host fills and who gets it."""

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation
from taflor_protocol import validator

from taflor_server import bundled, dice_spec, importmap, locks, views
from taflor_server.testing.fixtures import make_user
from taflor_server.tests.utils import create_table_world, make_public

PAGE_CONFIG = validator("page-config/v1.json")
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "plugins"

SHEETS = {
    "character": "/sheets/character/{id}/",
    "foe": "/sheets/foe/{id}/",
    "pet": "/sheets/pet/{id}/",
    "vehicle": "/sheets/vehicle/{id}/",
    "origins": ["https://sheets.example.org"],
}
CHARACTERS_LINK = {"url": "/games/1/characters/", "label": "Characters"}
ACTORS = [
    {
        "id": 7,
        "name": "Sir Aldric",
        "image_url": "/a.png",
        "full_image_url": "/a-full.png",
    }
]


def page_config(response):
    """The config as the page renders it, checked against the schema."""
    config = json.loads(
        response.content.decode()
        .split('<script id="table-config" type="application/json">')[1]
        .split("</script>")[0]
    )
    PAGE_CONFIG.validate(config)
    return config


class FakeHostPageConfigTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.host.pages[self.table.pk] = {
            "identity": {
                "backUrl": "/games/1/",
                "backLabel": "The game",
                "myActors": ACTORS,
                "me": {"locked": True},
            },
            "host": {"sheets": SHEETS, "theme": {"skin": "fake:plain"}},
        }

    def config(self, user):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return page_config(self.client.get(self.url))

    def test_the_gm_gets_every_provider_and_the_hosts_parts(self):
        config = self.config(self.gm)
        identity, host = config["identity"], config["host"]
        self.assertEqual(identity["me"]["locked"], True)
        self.assertEqual(identity["backUrl"], "/games/1/")
        self.assertEqual(identity["myActors"], ACTORS)
        self.assertEqual(host["sheets"], SHEETS)
        self.assertEqual(host["theme"], {"skin": "fake:plain"})
        self.assertEqual(host["i18n"], {"lang": "en"})
        self.assertEqual(
            host["tokens"],
            {
                "sourcesUrl": reverse("table:sources", kwargs={"pk": self.table.pk}),
                "portraitUrl": reverse(
                    "table:portrait",
                    kwargs={
                        "pk": self.table.pk,
                        "object_id": "00000000-0000-0000-0000-000000000000",
                    },
                ).replace("00000000-0000-0000-0000-000000000000", "{id}"),
            },
        )
        self.assertEqual(config["plugins"], bundled.page_entries())
        # No top-level keys of the old flat config.
        for key in ("me", "players", "gm_user_ids", "upload_url", "capabilities"):
            self.assertNotIn(key, config)
        # The back link stays in the page for browsers without JavaScript.
        response = self.client.get(self.url)
        self.assertContains(response, 'class="table-back-link" href="/games/1/"')

    def test_viewers_get_neither_actors_nor_sheets(self):
        make_public(self)
        for user in (self.stranger, None):
            with self.subTest(user=user):
                identity = self.config(user)["identity"]
                self.assertEqual(identity["myActors"], [])
                self.assertEqual(identity["backUrl"], "/games/1/")
                self.assertNotIn("sheets", self.config(user)["host"])
        self.assertEqual(self.config(self.player)["host"]["sheets"], SHEETS)

    def test_a_missing_provider_is_left_out(self):
        self.host.pages.clear()
        self.host.capabilities[self.table.pk] = {"players"}
        with mock.patch.object(self.host, "token_providers", return_value=[]):
            config = self.config(self.gm)
        self.assertEqual(
            sorted(config["host"]),
            # The GM's link to the management screens' game page (§11.2) too.
            ["files", "i18n", "manage", "prefs", "props", "theme"],
        )
        self.assertNotIn("backUrl", config["identity"])

    def test_a_host_part_outside_the_contract_is_refused(self):
        for fragment in (
            {"back_url": "/games/"},
            {"identity": {"loginUrl": "/login/"}},
            {"identity": {"me": {"role": "gm"}}},
            {"host": {"files": {}}},
            {"host": "fake"},
            {"host": {"docs": {"characters": "yes"}}},
            {"host": {"docs": {"creatable": []}}},
        ):
            with self.subTest(fragment=fragment):
                self.host.pages[self.table.pk] = fragment
                self.client.force_login(self.gm)
                with (
                    self.assertRaises(ImproperlyConfigured),
                    self.assertLogs("django.request", "ERROR"),
                ):
                    self.client.get(self.url)

    def test_the_gm_and_the_players_get_the_hosts_hints_by_role(self):
        hint = {"text": "Create characters first.", "links": [CHARACTERS_LINK]}
        self.host.hints[self.table.pk] = {
            "gm": {
                "tokens": hint,
                "tokenKinds": {"character": hint},
                "libraries": {"npcs": {"text": "Create NPCs first."}},
                "props": {"text": "Ask the admin."},
            },
            "player": {"tokens": {"text": "The GM adds them."}},
            "viewer": {"tokens": hint},
        }
        gm = self.config(self.gm)["host"]["hints"]
        self.assertEqual(gm["tokens"], hint)
        self.assertEqual(gm["tokenKinds"], {"character": hint})
        self.assertEqual(gm["libraries"], {"npcs": {"text": "Create NPCs first."}})
        self.assertEqual(
            self.config(self.player)["host"]["hints"],
            {"tokens": {"text": "The GM adds them."}},
        )
        # Viewers add nothing: the host isn't asked for them.
        make_public(self)
        calls = self.host.calls["empty_hints"]
        self.assertNotIn("hints", self.config(self.stranger)["host"])
        self.assertEqual(self.host.calls["empty_hints"], calls)

    def test_no_hints_no_key(self):
        self.assertNotIn("hints", self.config(self.gm)["host"])

    def test_hints_outside_the_contract_are_refused(self):
        for hints in (
            {"dice": {"text": "x"}},
            {"tokens": "x"},
            {"tokens": {}},
            {"tokens": {"text": " "}},
            {"tokens": {"text": "x" * 501}},
            {"tokens": {"text": "x", "title": "y"}},
            {"props": {"text": "x", "links": [CHARACTERS_LINK] * 5}},
            {"props": {"text": "x", "links": [{"url": "/a/"}]}},
            {"props": {"text": "x", "links": [{"url": "javascript:x", "label": "a"}]}},
            {"props": {"text": "x", "links": [{"url": "/a/", "label": ""}]}},
            {"tokenKinds": [{"text": "x"}]},
            {"tokenKinds": {"": {"text": "x"}}},
            {"libraries": {"npcs": {"links": []}}},
        ):
            with self.subTest(hints=hints):
                self.host.hints[self.table.pk] = {"gm": hints}
                self.client.force_login(self.gm)
                with (
                    self.assertRaises(ImproperlyConfigured),
                    self.assertLogs("django.request", "ERROR"),
                ):
                    self.client.get(self.url)

    def test_the_denied_page_has_no_table_details(self):
        make_public(self, False)
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)
        config = page_config(response)
        self.assertEqual(set(config), {"table_id", "identity", "labels", "debug"})
        self.assertEqual(set(config["identity"]), {"me", "loginUrl"})
        self.assertNotContains(response, "/games/1/", status_code=403)


class SheetProtocolPageConfigTests(TestCase):
    """The page config's parts of the sheet protocol (§7.14, M3-4): the
    host's ``sheets.v1`` and ``kinds``, the GM's ``docs`` access route, and
    the frames URL of an installed plugin."""

    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})

    def get(self, user):
        self.client.force_login(user)
        return self.client.get(self.url)

    def test_the_hosts_sheets_by_kind_are_in_the_page_and_its_frame_src(self):
        kinds = [
            {
                "provider": "fake",
                "kind": "actor",
                "url": "https://actors.example.org/sheet/{id}/",
                "by": "source",
            },
            {"provider": "fake", "kind": "mount", "url": "/m/{id}/", "by": "token"},
        ]
        sheets = {**SHEETS, "v1": True, "kinds": kinds}
        self.host.pages[self.table.pk] = {"host": {"sheets": sheets}}
        response = self.get(self.gm)
        self.assertEqual(page_config(response)["host"]["sheets"], sheets)
        policy = response["Content-Security-Policy"]
        frame_src = next(
            part for part in policy.split(";") if part.strip().startswith("frame-src")
        )
        self.assertIn("https://actors.example.org", frame_src)
        self.assertIn("'self'", frame_src)

    def test_the_gm_of_a_docs_table_gets_the_access_route(self):
        self.host.capabilities[self.table.pk] = {"players", "docs"}
        access = page_config(self.get(self.gm))["host"]["docs"]["accessUrl"]
        self.assertEqual(
            access.replace("{id}", "6f1c0e5a-1111-4222-8333-944455556666"),
            reverse(
                "table:doc_access",
                kwargs={
                    "pk": self.table.pk,
                    "doc": "6f1c0e5a-1111-4222-8333-944455556666",
                },
            ),
        )
        # A player gets what they may create, without the GM's access route.
        self.assertEqual(
            page_config(self.get(self.player))["host"]["docs"], {"creatable": []}
        )
        self.host.capabilities[self.table.pk] = {"players"}
        self.assertNotIn("docs", page_config(self.get(self.gm))["host"])

    def test_the_characters_drawer_only_where_the_host_switches_it_on(self):
        self.table.game.system = "pbta"
        self.table.game.save(update_fields=["system"])
        self.host.capabilities[self.table.pk] = {"players", "docs"}
        response = self.get(self.gm)
        self.assertNotIn("characters", page_config(response)["host"]["docs"])
        self.assertNotContains(response, "data-table-characters")
        self.host.pages[self.table.pk] = {"host": {"docs": {"characters": True}}}
        for user in (self.gm, self.player):
            with self.subTest(user=user):
                response = self.get(user)
                docs = page_config(response)["host"]["docs"]
                self.assertEqual((docs["characters"], docs["system"]), (True, "pbta"))
                # The button beside the way back, which the script shows.
                self.assertContains(response, "data-table-characters", count=1)
        # Without documents at the table, the switch does nothing.
        self.host.capabilities[self.table.pk] = {"players"}
        response = self.get(self.gm)
        self.assertNotIn("docs", page_config(response)["host"])
        self.assertNotContains(response, "data-table-characters")

    def test_content_packs_of_the_games_system_are_marked(self):
        """``content`` (§3.5): the installed content plugins whose ``systems``
        name the game's system, with the title in the page's language."""
        system = {"frames": "frames/"}

        def member(plugin_id, kind="content", scope=locks.SCOPE_GAME, **manifest):
            return locks.Member(
                id=plugin_id, version="1.0.0", kind=kind, manifest=manifest, scope=scope
            )

        saga = [{"id": "saga", "version": "^9.0"}]
        members = (
            member("saga", "system", locks.SCOPE_INSTANCE, **system),
            member("ours", systems=saga, title={"en": "Ours", "de": "Unseres"}),
            member("shared", scope=locks.SCOPE_INSTANCE, systems=saga),
            member("foreign", systems=[{"id": "other"}], title={"en": "Foreign"}),
            member("anyone", title={"en": "Names no system"}),
            member("empty", systems=[]),
            member("bundled", scope=None, systems=saga),
            member("code", "client", systems=saga),
            member("look", "skin", systems=saga),
        )
        lock = SimpleNamespace(
            members=members,
            page_entries=lambda: [{"id": item.id} for item in members],
        )

        def marked(system):
            entries = views.plugin_entries(lock, SimpleNamespace(system=system))
            return {e["id"]: e["content"]["title"] for e in entries if "content" in e}

        self.assertEqual(marked("saga"), {"ours": "Ours", "shared": "shared"})
        with translation.override("de"):
            self.assertEqual(marked("saga")["ours"], "Unseres")
        # Only the sheets of a system with frames read packs.
        for system in ("other", "standard", ""):
            with self.subTest(system=system):
                self.assertEqual(marked(system), {})

    def test_the_system_with_the_permission_documents_is_marked(self):
        """``documents`` (§3.5): the game's system when its manifest asks for it and it
        has frames. Without the permission nothing changes for an installed system."""
        asks = {"permissions": [{"name": "documents", "reason": "A GM board"}]}
        frames = {"frames": "frames/"}

        def marked(kind="system", scope=locks.SCOPE_INSTANCE, **manifest):
            member = locks.Member(
                id="saga", version="1.0.0", kind=kind, manifest=manifest, scope=scope
            )
            lock = SimpleNamespace(
                members=(member,), page_entries=lambda: [{"id": "saga"}]
            )
            [entry] = views.plugin_entries(lock, SimpleNamespace(system="saga"))
            return entry.get("documents")

        self.assertIs(marked(**frames, **asks), True)
        other = {"permissions": [{"name": "sound", "reason": "Gulls"}]}
        for label, found in {
            "no permission": marked(**frames),
            "another permission": marked(**frames, **other),
            "no frames": marked(**asks),
            "no system": marked("client", **frames, **asks),
            "a game's own": marked(scope=locks.SCOPE_GAME, **frames, **asks),
        }.items():
            with self.subTest(label):
                self.assertIsNone(found)

    def test_only_the_games_system_gets_a_frames_url(self):
        """A client plugin, or another system, that declares an ``actor``
        sheet gets no frames URL, so it never opens the game's actors."""
        sheets = {
            "frames": "frames/",
            "sheets": [{"kind": "actor", "url": "frames/a.html"}],
        }

        def member(plugin_id, kind, scope, manifest):
            return locks.Member(
                id=plugin_id, version="1.0.0", kind=kind, manifest=manifest, scope=scope
            )

        members = (
            member("lurker", "client", locks.SCOPE_INSTANCE, sheets),
            member("pbta", "system", locks.SCOPE_INSTANCE, sheets),
            member("other", "system", locks.SCOPE_INSTANCE, sheets),
            member("plain", "system", locks.SCOPE_INSTANCE, {}),
            member("ours", "system", locks.SCOPE_GAME, sheets),
            member("core-ish", "system", None, sheets),
        )
        lock = SimpleNamespace(
            members=members,
            page_entries=lambda: [
                {"id": item.id, "version": "1.0.0"} for item in members
            ],
        )

        def framed(system):
            entries = views.plugin_entries(lock, SimpleNamespace(system=system))
            return {
                entry["id"]: entry["frames_url"]
                for entry in entries
                if "frames_url" in entry
            }

        self.assertEqual(framed("pbta"), {"pbta": "/plugin-frames/pbta/1.0.0/"})
        # The system named must be one of kind system, of the whole instance,
        # with frames.
        for system in ("lurker", "plain", "ours", "core-ish", ""):
            with self.subTest(system=system):
                self.assertEqual(framed(system), {})
        with override_settings(TABLE_FRAMES_ORIGIN="https://frames.example.net"):
            self.assertEqual(
                framed("pbta"),
                {"pbta": "https://frames.example.net/plugin-frames/pbta/1.0.0/"},
            )


class PluginsPageConfigTests(TestCase):
    """The page config's ``plugins``: the lock with the manifest fields the
    client's loader reads (SPEC §7.4), and the page preloads their entries."""

    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})

    def test_the_bundled_plugins_are_in_the_page(self):
        self.client.force_login(self.gm)
        with bundled.using(bundled.discover(FIXTURES)):
            response = self.client.get(self.url)
            lock = bundled.lock()
        config = page_config(response)
        self.assertEqual(
            [entry["id"] for entry in config["plugins"]],
            ["fixture-base", "fixture-content", "fixture-skin"],
        )
        self.assertEqual(
            [
                {
                    k: v
                    for k, v in entry.items()
                    if k not in ("manifest", "asset_version")
                }
                for entry in config["plugins"]
            ],
            lock,
        )
        self.assertContains(
            response, f'<link rel="modulepreload" href="{lock[0]["url"]}"'
        )
        self.assertContains(response, "@plugin/fixture-base/main.js")

    def test_no_plugins_no_preloads(self):
        self.client.force_login(self.gm)
        with bundled.using(bundled.Bundle()):
            response = self.client.get(self.url)
        self.assertEqual(page_config(response)["plugins"], [])
        self.assertNotContains(response, "modulepreload")


class PageRenderAssetsTests(TestCase):
    """A table page reads the plugins' files once per change, not once per
    preload: with DEBUG (the dev server, the perf gate) too."""

    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)

    def plugins_copy(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name) / "plugins"
        shutil.copytree(
            bundled.PLUGINS_DIR, root, ignore=shutil.ignore_patterns("tests")
        )
        return root

    def render(self):
        with mock.patch.object(
            bundled.Bundle,
            "_compute_assets",
            autospec=True,
            side_effect=bundled.Bundle._compute_assets,
        ) as compute:
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode(), compute.call_count

    def count(self, owner, name):
        """Counts the calls of ``owner.name`` and still makes them."""
        method = getattr(owner, name)
        patcher = mock.patch.object(owner, name, autospec=True, side_effect=method)
        counted = patcher.start()
        self.addCleanup(patcher.stop)
        return counted

    def edit_keeping_size_and_mtime(self, file):
        """A same-size edit that keeps the modification time, as within one
        tick of a coarse file system clock."""
        before = file.stat()
        text = file.read_text()
        file.write_text(text[:-1] + ("x" if text[-1] != "x" else "y"))
        os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(file.stat().st_size, before.st_size)

    @override_settings(DEBUG=True)
    @mock.patch.object(bundled, "RACY_NS", 0)
    def test_with_debug_one_computation_per_change_and_none_stale(self):
        with bundled.using(bundled.discover(self.plugins_copy())) as bundle:
            html, computed = self.render()
            self.assertEqual(computed, 1)
            # Nothing changed: nothing is read and hashed again.
            again, computed = self.render()
            self.assertEqual(computed, 0)
            links = re.compile(r'<link rel="(?:module)?preload" href="([^"]+)"')
            self.assertEqual(links.findall(again), links.findall(html))
            # An edit counts at once: new URLs for the plugin, one computation.
            measure = next(p for p in bundle.plugins if p.id == "measure")
            ruler = measure.folder / "ruler.js"
            ruler.write_text(ruler.read_text() + "\n// edited\n")
            edited, computed = self.render()
            self.assertEqual(computed, 1)
        old = re.search(r'href="([^"]*/measure/ruler\.js\?v=[0-9a-f]+)"', html).group(1)
        new = re.search(r'href="([^"]*/measure/ruler\.js\?v=[0-9a-f]+)"', edited).group(
            1
        )
        self.assertNotEqual(old, new)

    @override_settings(DEBUG=True)
    @mock.patch.object(bundled, "RACY_NS", 0)
    def test_with_debug_a_same_size_edit_with_the_old_mtime_counts(self):
        with bundled.using(bundled.discover(self.plugins_copy())) as bundle:
            html, _ = self.render()
            ruler = bundle.by_id["measure"].folder / "ruler.js"
            self.edit_keeping_size_and_mtime(ruler)
            edited, computed = self.render()
        self.assertEqual(computed, 1)
        url = re.compile(r'href="([^"]*/measure/ruler\.js\?v=[0-9a-f]+)"')
        self.assertNotEqual(url.search(html).group(1), url.search(edited).group(1))

    @override_settings(DEBUG=True)
    def test_with_debug_files_changed_just_now_are_looked_at_again(self):
        # Within RACY_NS of the computation an edit could keep every stamp:
        # such assets serve their render, but the next one computes again.
        with bundled.using(bundled.discover(self.plugins_copy())):
            with mock.patch.object(bundled, "RACY_NS", 10**18):
                self.assertEqual(self.render()[1], 1)
                self.assertEqual(self.render()[1], 1)
            with mock.patch.object(bundled, "RACY_NS", 0):
                self.assertEqual(self.render()[1], 1)
                self.assertEqual(self.render()[1], 0)

    @override_settings(DEBUG=True)
    def test_with_debug_a_file_from_the_future_is_racy_once(self):
        # Its modification time lies an hour ahead, as after extracting an
        # archive made where the clock runs ahead. It is racy right after it
        # is first seen, not until the server's clock reaches it.
        real = time.time_ns()
        clock = [real + 10 * 10**9]  # the copied files are settled
        with (
            bundled.using(bundled.discover(self.plugins_copy())) as bundle,
            mock.patch.object(
                bundled, "time", SimpleNamespace(time_ns=lambda: clock[0])
            ),
        ):
            ruler = bundle.by_id["measure"].folder / "ruler.js"
            ahead = real + 3600 * 10**9
            os.utime(ruler, ns=(ahead, ahead))
            self.assertEqual(self.render()[1], 1)
            self.assertEqual(self.render()[1], 1)
            clock[0] += bundled.RACY_NS
            self.assertEqual(self.render()[1], 1)
            self.assertEqual(self.render()[1], 0)
            # An edit still counts, and is settled at once (its time is now).
            ruler.write_text(ruler.read_text() + "\n// edited\n")
            self.assertEqual(self.render()[1], 1)
            self.assertEqual(self.render()[1], 0)

    @override_settings(DEBUG=True)
    def test_with_debug_a_racy_core_module_is_hashed_again(self):
        stamps = mock.patch.object(importmap.MODULES, "_hashes", {})
        with stamps as hashes, mock.patch.object(bundled, "RACY_NS", 10**18):
            importmap.MODULES.versions()
            self.assertEqual(hashes, {})
        with stamps as hashes, mock.patch.object(bundled, "RACY_NS", 0):
            versions = importmap.MODULES.versions()
            self.assertEqual(sorted(hashes.values()), sorted(versions.values()))

    @override_settings(DEBUG=True)
    @mock.patch.object(bundled, "RACY_NS", 0)
    def test_with_debug_assets_and_their_stamp_stay_a_pair(self):
        # A render (B) that computes after an edit finishes while an earlier
        # one (A) still computes from the files before it. A ends last: its
        # assets must not look current for the edited files.
        with bundled.using(bundled.discover(self.plugins_copy())) as bundle:
            ruler = bundle.by_id["measure"].folder / "ruler.js"
            compute = bundled.Bundle._compute_assets
            seen = {}

            def first_with_a_render_in_between(self_, *args):
                assets = compute(self_, *args)
                if "a" not in seen:
                    seen["a"] = assets
                    ruler.write_text(ruler.read_text() + "\n// edited\n")
                    seen["b"] = bundle._assets()
                return assets

            with mock.patch.object(
                bundled.Bundle,
                "_compute_assets",
                autospec=True,
                side_effect=first_with_a_render_in_between,
            ):
                self.assertIs(bundle._assets(), seen["a"])
            stamp, _on, assets = bundle._state
            self.assertIs(assets, seen["a"])
            self.assertNotEqual(stamp, bundle._files_stamp()[0])
            _, computed = self.render()
            self.assertEqual(computed, 1)
            self.assertNotEqual(bundle._assets(), seen["a"])
            self.assertEqual(bundle._assets()["versions"], seen["b"]["versions"])

    @override_settings(DEBUG=True)
    def test_with_debug_a_render_looks_at_the_files_once(self):
        with bundled.using(bundled.discover(self.plugins_copy())):
            stamps = self.count(bundled.Bundle, "_files_stamp")
            finds = self.count(importmap.ModuleSet, "_find")
            self.render()
            self.assertEqual((stamps.call_count, finds.call_count), (1, 1))
            # Each render looks again: an edit between two renders counts.
            self.render()
            self.assertEqual((stamps.call_count, finds.call_count), (2, 2))

    def test_without_debug_the_files_are_not_looked_at_again(self):
        stamps = self.count(bundled.Bundle, "_files_stamp")
        self.render()
        _, computed = self.render()
        self.assertEqual((stamps.call_count, computed), (0, 0))

    def test_the_preloads_are_the_module_graphs_without_duplicates(self):
        html, computed = self.render()
        self.assertLessEqual(computed, 1)
        modules = re.findall(r'<link rel="modulepreload" href="([^"]+)"', html)
        data = re.findall(r'<link rel="preload" href="([^"]+)" as="fetch"', html)
        self.assertEqual(len(modules), len(set(modules)))
        self.assertEqual(len(data), len(set(data)))
        preloads = bundled.page_preloads()
        entries = [p for p in bundled._bundle.plugins if p.entry]
        graphs = sum(len(preloads["modules"][p.id]) for p in entries)
        self.assertEqual(
            len(modules), len(entries) + graphs + len(importmap.plugin_core_preloads())
        )
        self.assertEqual(len(data), sum(map(len, preloads["data"].values())))


class DicePageConfigTests(TestCase):
    """``host.dice`` (since 0.12.0): the roll field's switch, the game's real
    dice and how the server reads a roll, for the GM and the players."""

    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})

    def dice(self, user):
        self.client.force_login(user)
        return page_config(self.client.get(self.url))["host"].get("dice")

    def test_without_the_host_the_page_is_as_before(self):
        # No host.dice and no call of the dice system for the page, whether
        # the host says nothing or switches the field off.
        for part in (None, {"host": {"dice": {"roller": False}}}):
            with self.subTest(part=part):
                if part is not None:
                    self.host.pages[self.table.pk] = part
                with mock.patch.object(self.host, "dice_system") as dice_system:
                    self.assertIsNone(self.dice(self.gm))
                dice_system.assert_not_called()

    def test_with_the_roller_on_the_core_adds_the_games_dice(self):
        self.host.pages[self.table.pk] = {"host": {"dice": {"roller": True}}}
        self.assertEqual(
            self.dice(self.gm),
            {
                "roller": True,
                "manualRolls": "none",
                "game": str(self.table.game_id),
                "notation": "standard",
            },
        )

    def test_the_host_switches_the_roller_on_for_the_gm_and_the_players(self):
        self.host.pages[self.table.pk] = {"host": {"dice": {"roller": True}}}
        self.game.settings = {"manual_rolls": "all"}
        self.game.save()
        for user in (self.gm, self.player):
            with self.subTest(user=user):
                dice = self.dice(user)
                self.assertEqual(dice["roller"], True)
                self.assertEqual(dice["manualRolls"], "all")
        # Viewers roll nothing: no dice part, not even the host's.
        make_public(self)
        self.assertIsNone(self.dice(self.stranger))

    def test_a_table_without_dice_has_no_roller(self):
        self.host.pages[self.table.pk] = {"host": {"dice": {"roller": True}}}
        self.host.capabilities[self.table.pk] = {"players"}
        self.assertIsNone(self.dice(self.gm))

    def test_a_declarative_system_sends_its_named_rolls_a_host_system_none(self):
        self.host.pages[self.table.pk] = {"host": {"dice": {"roller": True}}}
        spec = {
            "explode": True,
            "classes": [{"range": [10, None], "label": {"en": "Strong hit"}}],
            "rolls": {"act": {"expression": "2d6", "label": {"en": "Act"}}},
        }
        system = dice_spec.SpecSystem("pbta", spec)
        with mock.patch.object(self.host, "dice_system", return_value=system):
            dice = self.dice(self.gm)
        self.assertEqual(dice["notation"], "spec")
        # Only what the field reads: not the classes.
        self.assertEqual(dice["spec"], {"explode": True, "rolls": spec["rolls"]})
        with mock.patch.object(self.host, "dice_system", return_value=object()):
            dice = self.dice(self.gm)
        self.assertEqual(dice["notation"], "host")
        self.assertNotIn("spec", dice)

    def test_a_host_dice_part_other_than_the_switch_is_refused(self):
        self.client.force_login(self.gm)
        for dice in ({"roller": "yes"}, {"notation": "spec"}, "on"):
            with self.subTest(dice=dice):
                self.host.pages[self.table.pk] = {"host": {"dice": dice}}
                with (
                    self.assertRaises(ImproperlyConfigured),
                    self.assertLogs("django.request", "ERROR"),
                ):
                    self.client.get(self.url)


class DefaultHostPageConfigTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})

    @override_settings(TABLE_HOST=None)
    def test_the_default_host_offers_the_cores_providers_only(self):
        admin = make_user("admin", is_superuser=True)
        self.client.force_login(admin)
        config = page_config(self.client.get(self.url))
        self.assertEqual(config["identity"]["me"]["role"], "gm")
        self.assertEqual(
            sorted(config["host"]),
            # The GM's link to the management screens' game page (§11.2) too.
            # No roll field (host.dice, since 0.12.0): DefaultHost leaves it off.
            ["files", "i18n", "manage", "prefs", "props", "theme"],
        )
        self.assertEqual(config["identity"]["myActors"], [])
        # Nobody else gets in.
        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(self.url).status_code, 403)
