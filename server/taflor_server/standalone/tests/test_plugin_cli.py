"""``taflor plugin`` and ``taflor safe-mode`` (M2-8): the same services, results and audit rows
as a call of ``installs.services``."""

import io
import os
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from taflor_server.installs import services
from taflor_server.installs.policy import policy
from taflor_server.installs.services import OPERATOR
from taflor_server.installs.tests.archives import plugin, zipped
from taflor_server.models import AuditEntry, PluginRecord
from taflor_server.standalone.management.commands import plugin as plugin_command
from taflor_server.standalone.management.commands import serve
from taflor_server.standalone.models import InstanceSetting
from taflor_server.tests.test_installs_services import (
    ServiceTestCase,
    module,
    standalone,
)


class PluginCliTests(ServiceTestCase):
    def cli(self, *args, tty=False, answer=""):
        out = io.StringIO()
        stdin = io.StringIO(answer)
        stdin.isatty = lambda: tty
        with (
            mock.patch("sys.stdin", stdin),
            mock.patch("builtins.input", return_value=answer),
        ):
            call_command("plugin", *args, stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def folder(self, files, name="moss"):
        folder = self.data_dir / "src" / name
        folder.mkdir(parents=True)
        for path, content in files.items():
            (folder / path).write_bytes(content)
        return folder

    def rows(self):
        return list(
            AuditEntry.objects.order_by("pk").values_list(
                "action", "target", "actor", "actor_name", "detail", "sha256"
            )
        )

    def test_the_cli_and_the_service_give_the_same_record_and_audit_rows(self):
        archive = self.data_dir / "moss.zip"
        archive.write_bytes(zipped(plugin({"a.json": {}})))
        out = self.cli("install", str(archive), "--yes")
        self.assertIn("moss 1.0.0 (content, T0)", out)
        self.assertIn("unverified (trusted on first use)", out)
        fields = (
            "plugin_id",
            "version",
            "tier",
            "sha256",
            "verified",
            "source",
            "installed_by",
        )
        by_cli = PluginRecord.objects.values(*fields).get()
        rows_by_cli = self.rows()
        with self.captureOnCommitCallbacks(execute=True):
            services.remove("moss", actor=OPERATOR)
        AuditEntry.objects.all().delete()
        staged = services.install(
            {"type": "zip", "upload": archive.read_bytes(), "filename": "moss.zip"},
            actor=OPERATOR,
        )
        services.commit(staged, actor=OPERATOR)
        self.assertEqual(PluginRecord.objects.values(*fields).get(), by_cli)
        self.assertEqual(self.rows(), rows_by_cli)

    def test_a_systems_review_lists_its_types_sheets_and_dice(self):
        from taflor_server.installs import review

        manifest = {
            "id": "saga",
            "version": "1.0.0",
            "kind": "system",
            "types": {
                "actor": {
                    "hero": {"schema": "s.json", "schemaVersion": 1, "token": {}},
                    "pet": {"schema": "s.json", "schemaVersion": 3},
                }
            },
            "sheets": [{"kind": "actor", "url": "frames/sheet.html?ref={ref}"}],
            "dice": {
                "rolls": {"act": {"expression": "2d6"}},
                "classes": [{"name": "miss"}, {"name": "hit"}],
            },
        }
        info = review.summary(
            manifest, tier="iframe", source={"type": "zip"}, sha256="0", verified=False
        )
        lines = plugin_command.review_lines(info)
        for line in (
            "  type:        actor/hero (schema version 1, can be tokens)",
            "  type:        actor/pet (schema version 3)",
            "  sheet:       actor: frames/sheet.html?ref={ref}",
            "  dice roll:   act: 2d6",
            "  dice class:  miss, hit",
        ):
            self.assertIn(line, lines)

    def test_a_module_needs_trust_code_and_a_terminal_or_yes(self):
        folder = self.folder(module(), "lantern")
        with self.assertRaises(CommandError) as refused:
            self.cli("install", str(folder), "--yes")
        self.assertIn("--trust-code", str(refused.exception))
        with self.assertRaises(CommandError) as refused:
            self.cli("install", str(folder), "--trust-code")
        self.assertIn("--yes", str(refused.exception))
        self.assertEqual(os.listdir(self.root / ".staging"), [])
        self.assertFalse(PluginRecord.objects.exists())
        self.cli("install", str(folder), "--trust-code", tty=True, answer="y")
        self.assertEqual(PluginRecord.objects.get().tier, "module")

    def test_a_refusal_is_the_services_message(self):
        with override_settings(TABLE_PLUGINS=standalone(sources=["bundled"])):
            with self.assertRaises(CommandError) as refused:
                self.cli("install", str(self.folder(plugin())), "--yes")
        self.assertIn("doesn't install plugins from folder", str(refused.exception))
        self.assertEqual(refused.exception.returncode, 1)

    def test_list_verify_and_remove(self):
        self.cli("install", str(self.folder(plugin({"a.json": {}}))), "--yes")
        listing = self.cli("list")
        self.assertIn("moss", listing)
        self.assertIn("unverified", listing)
        self.assertIn("0 games", listing)
        self.assertIn("as it was installed", self.cli("verify"))
        with mock.patch.object(plugin_command, "call_command") as backup:
            with self.captureOnCommitCallbacks(execute=True):
                out = self.cli("remove", "moss", "--delete-data", "--yes")
        backup.assert_called_once()
        self.assertEqual(backup.call_args.args, ("backup",))
        self.assertIn("deleted its data", out)
        self.assertFalse(PluginRecord.objects.exists())

    def test_a_failed_backup_deletes_nothing(self):
        self.cli("install", str(self.folder(plugin({"a.json": {}}))), "--yes")
        with mock.patch.object(
            plugin_command, "call_command", side_effect=CommandError("pg_dump failed")
        ):
            with self.assertRaises(CommandError):
                self.cli("remove", "moss", "--delete-data", "--yes")
        self.assertTrue(PluginRecord.objects.exists())

    def test_sources_from_the_command_line(self):
        self.assertEqual(
            plugin_command.source_of("https://x.example/table-plugin.json"),
            {"type": "manifest_url", "manifest": "https://x.example/table-plugin.json"},
        )
        self.assertEqual(
            plugin_command.source_of("catalog:moss@1.2.0"),
            {"type": "catalog", "id": "moss", "version": "1.2.0"},
        )
        self.assertEqual(
            plugin_command.source_of("someone/lantern@v1.0.0"),
            {"type": "github", "repo": "someone/lantern", "tag": "v1.0.0"},
        )
        with self.assertRaises(CommandError):
            plugin_command.source_of("not a source")

    def test_enable_and_disable_by_game_key(self):
        from taflor_server.testing.fixtures import make_game

        game = make_game()
        self.cli(
            "install", str(self.folder(module(), "lantern")), "--yes", "--trust-code"
        )
        self.cli("enable", "lantern", "--game", game.key)
        self.assertEqual(self.locks.pins[game.pk], {"lantern": "1.0.0"})
        self.cli("disable", "lantern", "--game", game.key)
        self.assertEqual(self.locks.pins[game.pk], {})
        with self.assertRaises(CommandError):
            self.cli("enable", "lantern", "--game", "nope")

    def test_a_locked_plugin_is_the_operators_on_the_command_line(self):
        from taflor_server.testing.fixtures import make_game

        game = make_game()
        for version in ("1.0.0", "1.1.0"):
            archive = self.data_dir / f"moss-{version}.zip"
            archive.write_bytes(zipped(plugin({"a.json": {}}, version=version)))
            self.cli("install", str(archive), "--yes")
        self.cli("enable", "moss", "--game", game.key, "--version", "1.0.0")
        with override_settings(TABLE_PLUGINS=standalone(locked=["moss"])):
            for args in (
                ("enable", "moss", "--game", game.key),
                ("enable", "moss", "--game", game.key, "--version", "1.1.0"),
                ("disable", "moss", "--game", game.key),
                ("disable", "moss", "--everywhere"),
            ):
                with (
                    self.subTest(args=args),
                    self.assertRaises(CommandError) as refused,
                ):
                    self.cli(*args)
                self.assertIn("moss is set by the operator", str(refused.exception))
        self.assertEqual(self.locks.pins[game.pk], {"moss": "1.0.0"})


class SafeModeTests(ServiceTestCase):
    policy = "taflor_server.standalone.operator.plugin_policy"

    def test_on_and_off_with_an_audit_row(self):
        out = io.StringIO()
        call_command("safe_mode", "on", stdout=out)
        self.assertIn("Safe mode is on", out.getvalue())
        self.assertTrue(InstanceSetting.objects.get(key="security.safe_mode").value)
        self.assertTrue(policy().safe_mode)
        call_command("safe_mode", "off", stdout=io.StringIO())
        self.assertFalse(policy().safe_mode)
        self.assertEqual(
            list(AuditEntry.objects.order_by("pk").values_list("action", "detail")),
            [("setting.change", {"value": True}), ("setting.change", {"value": False})],
        )

    @mock.patch.dict(os.environ, {"TABLE_SAFE_MODE": "1"})
    def test_env_wins(self):
        with self.assertRaises(CommandError) as refused:
            call_command("safe_mode", "off", stdout=io.StringIO())
        self.assertIn("TABLE_SAFE_MODE", str(refused.exception))


@mock.patch.dict(os.environ, {"TAFLOR_WORKERS": ""})
class ServePreinstallTests(ServiceTestCase):
    def test_serve_preinstalls_and_a_failure_does_not_stop_it(self):
        with (
            mock.patch.object(serve.Command, "exec") as exec_,
            mock.patch(
                "taflor_server.management.commands.taflor_plugins_preinstall.preinstall",
                side_effect=RuntimeError("down"),
            ),
        ):
            err = io.StringIO()
            call_command("serve", stdout=io.StringIO(), stderr=err)
        exec_.assert_called_once()
        self.assertIn("Preinstalling plugins failed: down", err.getvalue())

    def test_the_core_command_reports_each_entry(self):
        with mock.patch(
            "taflor_server.management.commands.taflor_plugins_preinstall.preinstall",
            return_value=[("moss@^1", "present")],
        ):
            out = io.StringIO()
            call_command("taflor_plugins_preinstall", stdout=out)
        self.assertEqual(out.getvalue(), "moss@^1: present\n")


class UpdateCliTests(ServiceTestCase):
    policy = standalone(catalogs=["https://plugins.example.org/index.json"])

    def test_an_update_that_shows_players_secrets_names_them(self):
        from taflor_server.testing.fixtures import make_game

        game = make_game()
        entries = []
        policy = {"kind": "token", "key": "depth", "visible_to": "gm"}
        for version, fields in (("1.0.0", {"dataPolicies": [policy]}), ("1.1.0", {})):
            manifest, sha = self.network.publish(
                plugin({"a.json": {}}, version=version, **fields), version
            )
            entries.append({"version": version, "manifest": manifest, "sha256": sha})
        self.network.catalogue("moss", entries[:1])
        quiet = io.StringIO()
        call_command("plugin", "install", "catalog:moss", "--yes", stdout=quiet)
        call_command("plugin", "enable", "moss", "--game", game.key, stdout=quiet)
        self.network.catalogue("moss", entries)
        update = ("plugin", "update", "moss", "--yes", "--game", game.key)
        out = io.StringIO()
        with self.assertRaises(CommandError) as refused:
            call_command(*update, stdout=out)
        for text in (out.getvalue(), str(refused.exception)):
            self.assertIn("only the game master saw so far: token: depth", text)
        self.assertIn("--confirm-growth", str(refused.exception))
        self.assertEqual(self.locks.pins[game.pk]["moss"], "1.0.0")
        call_command(*update, "--confirm-growth", stdout=quiet)
        self.assertEqual(self.locks.pins[game.pk]["moss"], "1.1.0")

    def test_update_installs_the_newest_and_moves_a_game_when_asked(self):
        from taflor_server.testing.fixtures import make_game

        game = make_game()
        entries = []
        for version in ("1.0.0", "1.1.0"):
            manifest, sha = self.network.publish(
                plugin({"a.json": {}}, version=version), version
            )
            entries.append({"version": version, "manifest": manifest, "sha256": sha})
        self.network.catalogue("moss", entries[:1])
        call_command("plugin", "install", "catalog:moss", "--yes", stdout=io.StringIO())
        call_command(
            "plugin", "enable", "moss", "--game", game.key, stdout=io.StringIO()
        )
        out = io.StringIO()
        call_command("plugin", "update", "moss", stdout=out)
        self.assertIn("moss is up to date", out.getvalue())
        self.network.catalogue("moss", entries)
        out = io.StringIO()
        call_command(
            "plugin", "update", "moss", "--yes", "--game", game.key, stdout=out
        )
        self.assertIn("update of:   1.0.0", out.getvalue())
        self.assertIn(f"The game {game.key} uses moss 1.1.0 now.", out.getvalue())
        self.assertEqual(self.locks.pins[game.pk]["moss"], "1.1.0")
        self.assertTrue(PluginRecord.objects.get(version="1.1.0").verified)
